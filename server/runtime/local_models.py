"""Private desktop model engine. Luna owns the install, models and process."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import platform
import socket
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import httpx
import psutil

from server.config import DATA_DIR, MANAGED_OLLAMA_URL, settings

_log = logging.getLogger(__name__)
_host = '127.0.0.1:11437'
_version = 'v0.40.25'
_root = DATA_DIR / 'local-models'
_runtime = _root / _version
# Pin the official standalone archives, which contain no desktop app or tray watcher.
_assets = {
    ('win32', 'x64'): ('ollama-windows-amd64.zip', '200af8fb0c11526e1f35fff6302edd18908e571da77d30a228eeed49a73b0ec1', 'ollama.exe'),
    ('darwin', 'x64'): ('ollama-darwin.tgz', '156f23311c9c6fe4c103f9f8dcbb9333856993d670991ab77205cfe23eadd988', 'ollama'),
    ('darwin', 'arm64'): ('ollama-darwin.tgz', '156f23311c9c6fe4c103f9f8dcbb9333856993d670991ab77205cfe23eadd988', 'ollama'),
    ('linux', 'x64'): ('ollama-linux-amd64.tar.zst', '48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99', 'bin/ollama'),
    ('linux', 'arm64'): ('ollama-linux-arm64.tar.zst', 'cdc2e8b70f6550fc42979eafc2dc1b8d1d2ed9343f430660696bb0a81027c373', 'bin/ollama'),
}
_arch = {'amd64': 'x64', 'x86_64': 'x64', 'aarch64': 'arm64'}.get(platform.machine().lower(), platform.machine().lower())
_asset = _assets.get((sys.platform, _arch))
_process: subprocess.Popen | None = None


def enabled() -> bool:
    return bool(_asset and settings.ollama_base_url.rstrip('/') == MANAGED_OLLAMA_URL)


def running() -> bool:
    return _process is not None and _process.poll() is None


def _extract(archive: Path, destination: Path) -> None:
    if archive.suffix == '.zip':
        with zipfile.ZipFile(archive) as package:
            package.extractall(destination)
    elif archive.suffix == '.tgz':
        with tarfile.open(archive, 'r:gz') as package:
            package.extractall(destination, filter='data')
    else:
        import zstandard
        with archive.open('rb') as contents, zstandard.ZstdDecompressor().stream_reader(contents) as reader:
            with tarfile.open(fileobj=reader, mode='r|') as package:
                package.extractall(destination, filter='data')


async def _start(executable: Path) -> None:
    global _process
    if running():
        return
    # Never attach to a runtime owned by a different process.
    with socket.socket() as port:
        try:
            port.bind(('127.0.0.1', 11437))
        except OSError as error:
            raise RuntimeError('The local model engine port is already in use. Restart Luna to try again.') from error
    models = _root / 'models'
    models.mkdir(parents=True, exist_ok=True)
    with (_root / 'engine.log').open('w', encoding='utf-8') as log:
        _process = subprocess.Popen(
            [str(executable), 'serve'], cwd=executable.parent,
            env={**os.environ, 'OLLAMA_HOST': _host, 'OLLAMA_MODELS': str(models), 'OLLAMA_NO_CLOUD': '1'},
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
        )
    try:
        async with httpx.AsyncClient(timeout=1.0, trust_env=False) as client:
            for _ in range(100):
                if not running():
                    break
                try:
                    response = await client.get(f'{MANAGED_OLLAMA_URL}/api/tags')
                    if response.is_success and running():
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
        raise RuntimeError('Luna could not start the local model engine. Try again.')
    except BaseException:
        await stop()
        raise


async def prepare():
    """Install from an official archive on demand and stream progress to setup."""
    if _asset is None:
        raise RuntimeError('This device does not support the built-in local model engine.')
    filename, expected_hash, relative_executable = _asset
    executable = _runtime / relative_executable
    if not executable.is_file():
        _root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='download-', dir=_root) as temporary:
            staging = Path(temporary)
            archive = staging / filename
            url = f'https://github.com/ollama/ollama/releases/download/{_version}/{filename}'
            digest = hashlib.sha256()
            downloaded = 0
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                async with client.stream('GET', url) as response:
                    response.raise_for_status()
                    size = int(response.headers.get('content-length') or 0)
                    yield {'model': 'Local model engine', 'status': 'Downloading', 'completed': 0, 'total': size}
                    with archive.open('wb') as output:
                        async for block in response.aiter_bytes(1024 * 1024):
                            output.write(block)
                            digest.update(block)
                            downloaded += len(block)
                            yield {'model': 'Local model engine', 'status': 'Downloading', 'completed': downloaded, 'total': size}
            if digest.hexdigest() != expected_hash:
                raise RuntimeError('The local model engine download could not be verified. Try again.')
            yield {'model': 'Local model engine', 'status': 'Installing'}
            unpacked = staging / 'runtime'
            extraction = asyncio.create_task(asyncio.to_thread(_extract, archive, unpacked))
            try:
                await asyncio.shield(extraction)
            except asyncio.CancelledError:
                await extraction
                raise
            if not (unpacked / relative_executable).is_file():
                raise RuntimeError('The local model engine is missing from its archive. Try again.')
            unpacked.rename(_runtime)
    yield {'model': 'Local model engine', 'status': 'Starting'}
    await _start(executable)


async def start_if_installed() -> None:
    if enabled() and _asset and settings.llm_provider == 'ollama':
        executable = _runtime / _asset[2]
        if executable.is_file():
            try:
                await _start(executable)
            except (OSError, RuntimeError) as error:
                _log.warning('Local model engine could not start: %s', error)


def _stop_process_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
    except psutil.NoSuchProcess:
        return
    for process in [parent, *children]:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(children, timeout=2)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass


async def stop() -> None:
    global _process
    process, _process = _process, None
    if process is not None and process.poll() is None:
        await asyncio.to_thread(_stop_process_tree, process.pid)
        await asyncio.to_thread(process.wait, 5)

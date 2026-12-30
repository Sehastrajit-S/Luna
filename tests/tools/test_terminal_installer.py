"""Run the Linux terminal installer against fake release/download/app commands."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SH = shutil.which("sh") or ("C:/Program Files/Git/usr/bin/sh.exe" if os.name == "nt" else None)


def shell_path(path):
    value = Path(path).as_posix()
    return f"/{value[0].lower()}{value[2:]}" if len(value) > 1 and value[1] == ":" else value


@unittest.skipUnless(SH and Path(SH).exists(), "POSIX shell required")
class TerminalInstallerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "PowerShell on Windows required")
    def test_windows_one_liner_installs_silently_and_checks_failure(self):
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        script = r'''
function Invoke-RestMethod {
  @{ assets = @(@{ name = 'Luna-Setup-0.3.0.exe'; size = 1024; browser_download_url = 'https://example.test/setup.exe' }); tag_name = '0.3.0' }
}
function Invoke-WebRequest { param($Uri, $OutFile, [switch]$UseBasicParsing) Set-Content -LiteralPath $OutFile -Value 'fixture' }
function Get-AuthenticodeSignature { @{ Status = 'Valid' } }
function Start-Process {
  param($FilePath, $ArgumentList, $WindowStyle, [switch]$Wait, [switch]$PassThru)
  if ($WindowStyle -ne 'Hidden') { throw 'Installer window should be hidden' }
  if (($ArgumentList -join ' ') -ne '/S /currentuser --force-run') { throw 'Missing automatic install/launch flags' }
  @{ ExitCode = [int]$env:TEST_INSTALL_EXIT }
}
try { . $env:TEST_WIN_INSTALLER } catch { Write-Error $_; exit 1 }
'''
        for code in (0, 2):
            with self.subTest(exit_code=code), tempfile.TemporaryDirectory(dir=scratch) as temp:
                result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-Command", script],
                                        env={**os.environ, "TEMP": temp, "TEST_INSTALL_EXIT": str(code),
                                             "TEST_WIN_INSTALLER": str(ROOT / "docs/site/public/install.ps1")},
                                        capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0 if code == 0 else 1, result.stderr)
                if code:
                    self.assertIn("installation did not finish", result.stderr)

    def test_linux_x64_and_legacy_assets_install_and_open_without_fuse(self):
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        for architecture in ("x64", "x86_64"):
            with self.subTest(architecture=architecture), tempfile.TemporaryDirectory(dir=scratch) as temp:
                base = Path(temp)
                stubs = base / "stubs"
                stubs.mkdir()
                home = base / "home with spaces"
                home.mkdir()
                fixtures = {
                    "uname": '#!/bin/sh\ncase "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac\n',
                    "curl": '''#!/bin/sh
case "$*" in
  *api.github.com*) printf '{"assets":[{"browser_download_url":"https://example.test/Luna-0.3.0-linux-%s.AppImage"}]}' "$TEST_ARCH" ;;
  *) while [ "$1" != "-o" ]; do shift; done; shift
     cp "$TEST_PAYLOAD" "$1" ;;
esac
''',
                    "nohup": '#!/bin/sh\n"$@"\n',
                }
                for name, body in fixtures.items():
                    target = stubs / name
                    target.write_text(body, encoding="utf-8", newline="\n")
                    target.chmod(0o755)
                payload = base / "appimage"
                payload.write_text('''#!/bin/sh
[ "$1" = "--appimage-extract" ] || exit 1
mkdir -p squashfs-root
printf '#!/bin/sh\nprintf opened > "$TEST_EVENTS"\n' > squashfs-root/AppRun
chmod +x squashfs-root/AppRun
''', encoding="utf-8", newline="\n")
                env = {**os.environ, "HOME": shell_path(home), "TEST_STUBS": shell_path(stubs),
                       "TEST_PAYLOAD": shell_path(payload), "TEST_ARCH": architecture,
                       "TEST_EVENTS": shell_path(base / "events"),
                       "TEST_INSTALLER": shell_path(ROOT / "docs/site/public/install.sh")}
                result = subprocess.run([SH, "-c", 'PATH="$TEST_STUBS:/usr/bin:/bin"; export PATH; sh "$TEST_INSTALLER" --app'],
                                        env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                desktop = (home / ".local/share/applications/luna.desktop").read_text()
                self.assertIn('/squashfs-root/AppRun"', desktop)
                self.assertNotIn("sudo apt", result.stdout)
                self.assertNotIn("Run it with:", result.stdout)
                events = base / "events"
                deadline = time.monotonic() + 5
                while not events.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                log = home / ".local/share/luna/desktop.log"
                self.assertTrue(events.exists(), log.read_text() if log.exists() else result.stdout)
                self.assertEqual(events.read_text(), "opened")


if __name__ == "__main__":
    unittest.main()

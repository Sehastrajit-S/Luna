"""Settings API shared by Luna's UIs. Reads are masked; writes need the local token."""
from __future__ import annotations

import asyncio
import json

import httpx
from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import StreamingResponse

from server.config import settings
from server.runtime import local_models
from server.services.llm import targets as llm_targets
from server.services.persistence.settings_store import SettingsError, read_settings, token_ok, update_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])
_model_download = asyncio.Lock()
_LOCAL_MODEL = "qwen2.5:3b"
_EMBED_MODEL = "nomic-embed-text"


@router.get("/setup")
async def get_setup():
    """Model readiness for the first-launch UI. Never returns credentials."""
    reachable = False
    models = []
    managed = local_models.enabled()
    try:
        if managed and not local_models.running():
            raise httpx.ConnectError("The private model engine is not running.")
        async with httpx.AsyncClient(timeout=4.0) as client:
            response = await client.get(f"{llm_targets.ollama_base_url()}/api/tags")
            response.raise_for_status()
            models = [m["name"] for m in response.json().get("models", []) if m.get("name")]
            reachable = True
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    provider = settings.llm_provider
    if provider == "ollama":
        model = settings.ollama_model
        ready = model in models or (":" not in model and f"{model}:latest" in models)
    else:
        key = {"openai-compatible": "openai_api_key", "nvidia-nim": "nvidia_nim_api_key"}.get(
            provider, f"{provider}_api_key")
        ready = bool(getattr(settings, key, ""))
    return {"ready": ready, "provider": provider, "ollama_available": reachable,
            "managed_local_models": managed, "download_model": _LOCAL_MODEL}


@router.post("/setup/local-model")
async def download_local_model(x_luna_token: str | None = Header(default=None)):
    if not token_ok(x_luna_token):
        raise HTTPException(status_code=403, detail="Missing or invalid local access token.")
    if _model_download.locked():
        raise HTTPException(status_code=409, detail="A model download is already running. Please wait.")

    async def progress():
        async with _model_download:
            try:
                if local_models.enabled():
                    async for item in local_models.prepare():
                        yield json.dumps(item) + "\n"
                async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0)) as client:
                    for model in (_LOCAL_MODEL, _EMBED_MODEL):
                        async with client.stream("POST", f"{llm_targets.ollama_base_url()}/api/pull",
                                                 json={"name": model, "stream": True}) as response:
                            response.raise_for_status()
                            finished = False
                            async for line in response.aiter_lines():
                                if not line.strip():
                                    continue
                                item = json.loads(line)
                                if item.get("error"):
                                    raise ValueError(item["error"])
                                finished = finished or item.get("status") == "success"
                                yield json.dumps({"model": model, "status": item.get("status", "Downloading"),
                                                  "completed": item.get("completed"), "total": item.get("total")}) + "\n"
                            if not finished:
                                raise ValueError("The model download stopped before finishing. Please try again.")
                update_settings({"llm_provider": "ollama", "ollama_model": _LOCAL_MODEL,
                                 "ollama_embed_model": _EMBED_MODEL})
                yield json.dumps({"done": True}) + "\n"
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, SettingsError) as error:
                yield json.dumps({"error": f"Could not prepare the local model: {error}"}) + "\n"

    return StreamingResponse(progress(), media_type="application/x-ndjson")


@router.get("")
async def get_settings():
    return await read_settings()


@router.put("")
async def put_settings(changes: dict = Body(...), x_luna_token: str | None = Header(default=None)):
    # CORS alone can't protect this: sandboxed iframes on any site also send
    # Origin: null. The token lives in data/ where only local apps can read it.
    if not token_ok(x_luna_token):
        raise HTTPException(status_code=403, detail="Missing or invalid local access token.")
    try:
        return update_settings(changes)
    except SettingsError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

"""HTTP endpoints for creating, importing, and running Luna apps."""

import io
import json
import logging
import sqlite3
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from server.apps import registry as app_registry
from server.apps.builder import generate_app

router = APIRouter(prefix="/api/apps", tags=["apps"])
logger = logging.getLogger(__name__)
TEMPLATES = Path(app_registry.__file__).with_name("templates")


async def read_body(request: Request, content_type: str, limit: int):
    if request.headers.get("content-type", "").partition(";")[0].strip() != content_type:
        raise HTTPException(415, f"Expected {content_type}.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, "The request exceeds the app size limit.")
        body.extend(chunk)
    return bytes(body)


async def read_object(request: Request, limit: int):
    body = await read_body(request, "application/json", limit)
    try:
        value = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "Enter a valid app request.") from exc
    if not isinstance(value, dict):
        raise HTTPException(400, "Enter a valid app request.")
    return value


def save_app(metadata, html, *, allow_existing=False):
    try:
        return app_registry.save_app(metadata, html, allow_existing=allow_existing)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "An app with that ID is already installed.") from exc


def install_package(package: bytes):
    try:
        metadata, html = app_registry.read_package(package)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return save_app(metadata, html)


@router.get("")
def list_apps():
    return app_registry.list_apps()


@router.get("/template")
def download_template():
    return template_zip("study-timer", "study-timer.luna-app.zip")


@router.get("/template/starter")
def download_starter():
    return template_zip("starter", "luna-app-template.zip")


def template_zip(folder: str, filename: str):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("app.json", "index.html", "README.md"):
            archive.write(TEMPLATES / folder / name, name)
    return Response(output.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
    })


@router.post("/import", status_code=201)
async def import_app(request: Request):
    package = await read_body(request, "application/zip", app_registry.MAX_PACKAGE)
    return await run_in_threadpool(install_package, package)


@router.post("/draft")
async def create_draft(request: Request):
    payload = await read_object(request, 32 * 1024)
    description = payload.get("description")
    if not isinstance(description, str) or not 1 <= len(description.strip()) <= 2000:
        raise HTTPException(400, "Describe your app in 1 to 2,000 characters.")
    try:
        return await generate_app(description.strip())
    except ValueError as exc:
        raise HTTPException(502, "The model returned an incomplete app. Try generating the preview again.") from exc
    except Exception as exc:
        logger.warning("App generation failed (%s)", type(exc).__name__)
        raise HTTPException(502, "Luna could not generate the app. Check your AI model and try again.") from exc


@router.post("", status_code=201)
async def save_draft(request: Request):
    payload = await read_object(request, 8 * app_registry.MAX_PACKAGE)
    return await run_in_threadpool(
        save_app, payload.get("metadata"), payload.get("html"), allow_existing=True
    )


@router.get("/{app_id}/content")
def app_content(app_id: str):
    html = app_registry.get_app_html(app_id)
    if html is None:
        raise HTTPException(404, "This app is no longer installed.")
    # The launcher reads the page as data and displays it in a sandbox.
    return {"html": html}


@router.delete("/{app_id}", status_code=204)
def remove_app(app_id: str):
    app_registry.remove_app(app_id)
    return Response(status_code=204)

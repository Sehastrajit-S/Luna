import urllib.parse

import httpx
from fastapi import APIRouter, Body, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from pydantic import BaseModel

from server.config import settings
from server.core.access import may_change_settings
from server.plugins import manager as plugin_manager, oauth as plugin_oauth
from server.plugins.definition import PluginError
from server.services.access.audit_log import record_audit
from server.services.workspace_integrations import (
    WorkspaceIntegrationError,
    google_workspace,
    integration_status,
    microsoft_workspace,
)

router = APIRouter(prefix="/api/integrations/workspace", tags=["workspace-integrations"])

_GOOGLE_REDIRECT_URI = "http://127.0.0.1:8899/api/integrations/workspace/google/oauth/callback"
_GOOGLE_SCOPES = " ".join([
    "https://mail.google.com/",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/contacts.readonly",
])


@router.get("/google/oauth/start")
def google_oauth_start():
    if not (settings.google_workspace_client_id and settings.google_workspace_client_secret):
        return HTMLResponse("<p>Google sign-in is unavailable. A Google Workspace OAuth client must be configured for this Luna server.</p>", status_code=400)
    qs = urllib.parse.urlencode({
        "client_id":     settings.google_workspace_client_id,
        "redirect_uri":  _GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope":         _GOOGLE_SCOPES,
        "access_type":   "offline",
        "prompt":        "consent",
        "state":         plugin_oauth.begin("gmail"),
    })
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{qs}")


async def _finish_google_signin(code: str, state: str, error: str) -> tuple[bool, str]:
    """Exchange Google's one-time code for tokens and save them. Used by the redirect itself and,
    when the browser can't reach this server at 127.0.0.1 (a phone, another computer), by the
    address the user pastes back into Luna."""
    if error or not code:
        return False, "Google sign-in was not completed. Try again from Luna."
    try:
        revision = plugin_oauth.consume("gmail", state)
    except PluginError:
        return False, "This sign-in expired. Start again from Luna."
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post("https://oauth2.googleapis.com/token", data={
            "code":          code,
            "client_id":     settings.google_workspace_client_id,
            "client_secret": settings.google_workspace_client_secret,
            "redirect_uri":  _GOOGLE_REDIRECT_URI,
            "grant_type":    "authorization_code",
        })
    if resp.is_error:
        return False, "Google could not complete sign-in (the code may have expired). Try again from Luna."
    tokens = resp.json()
    refresh = tokens.get("refresh_token", "")
    access  = tokens.get("access_token", "")
    if not (access and refresh):
        return False, "Google did not return a renewable connection. Start sign-in again from Luna."
    from server.config import reload_settings, save_runtime_secret
    from server.services.workspace_integrations import base as integration_base

    def save_connection():
        save_runtime_secret("google_workspace_refresh_token", refresh)
        save_runtime_secret("google_workspace_access_token", access)
        reload_settings()
        integration_base._TOKEN_CACHE.pop("google", None)

    try:
        plugin_manager.complete_oauth("gmail", revision, save_connection)
    except PluginError:
        return False, "The connection changed. Start sign-in again from Luna."
    return True, "Google connected."


@router.get("/google/oauth/callback")
async def google_oauth_callback(code: str = "", state: str = "", error: str = ""):
    ok, message = await _finish_google_signin(code, state, error)
    if not ok:
        return HTMLResponse(f"<h2>{message}</h2>", status_code=400)
    return HTMLResponse("""
        <html><body style="font-family:sans-serif;padding:40px;background:#09090f;color:#eef2ff">
        <h2 style="color:#a78bfa">Google Workspace connected!</h2>
        <p>Tokens saved. You can close this window and return to Luna.</p>
        </body></html>
    """)


class _PastedAddress(BaseModel):
    url: str


@router.post("/google/oauth/complete")
async def google_oauth_complete(body: _PastedAddress, request: Request):
    """Finish a Google sign-in from any device: the browser lands on an unreachable
    127.0.0.1 address, and the user pastes that address into Luna."""
    if not await may_change_settings(request.scope, request.headers.get("x-luna-token")):
        raise HTTPException(403, "Luna needs its local access token to change connections.")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(body.url.strip()[:4096]).query)
    first = lambda key: (query.get(key) or [""])[0]
    ok, message = await _finish_google_signin(first("code"), first("state"), first("error"))
    if not ok:
        raise HTTPException(400, message)
    return {"ok": True, "message": message}


_MICROSOFT_REDIRECT_URI = "http://127.0.0.1:8899/api/integrations/workspace/microsoft/oauth/callback"
# Delegated permissions for what microsoft.py calls; none needs an admin's consent.
_MICROSOFT_SCOPES = " ".join([
    "offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send", "Calendars.ReadWrite",
    "Files.ReadWrite", "Tasks.ReadWrite", "Team.ReadBasic.All", "Channel.ReadBasic.All",
])
_MICROSOFT_STATES: dict[str, float] = {}


def _microsoft_authority() -> str:
    return f"https://login.microsoftonline.com/{settings.microsoft_workspace_tenant_id or 'common'}/oauth2/v2.0"


@router.get("/microsoft/oauth/start")
def microsoft_oauth_start():
    import secrets
    import time

    if not (settings.microsoft_workspace_client_id and settings.microsoft_workspace_client_secret):
        return JSONResponse({"error": "Set microsoft_workspace_client_id and microsoft_workspace_client_secret "
                                      "in .env first (an Entra ID app registration)."}, status_code=400)
    now = time.time()
    for k in [k for k, t in _MICROSOFT_STATES.items() if now - t > 900]:
        _MICROSOFT_STATES.pop(k, None)
    state = secrets.token_urlsafe(24)
    _MICROSOFT_STATES[state] = now
    qs = urllib.parse.urlencode({
        "client_id":     settings.microsoft_workspace_client_id,
        "redirect_uri":  _MICROSOFT_REDIRECT_URI,
        "response_type": "code",
        "response_mode": "query",
        "scope":         _MICROSOFT_SCOPES,
        "prompt":        "select_account",
        "state":         state,
    })
    return RedirectResponse(f"{_microsoft_authority()}/authorize?{qs}")


@router.get("/microsoft/oauth/callback")
async def microsoft_oauth_callback(code: str = "", state: str = "", error: str = "", error_description: str = ""):
    from html import escape

    if error:
        return HTMLResponse(f"<h2>Microsoft sign-in failed: {escape(error)}</h2><p>{escape(error_description)}</p>",
                            status_code=400)
    if not state or _MICROSOFT_STATES.pop(state, None) is None:
        return HTMLResponse("<h2>This sign-in link expired. Start again from Luna.</h2>", status_code=400)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(f"{_microsoft_authority()}/token", data={
            "client_id":     settings.microsoft_workspace_client_id,
            "client_secret": settings.microsoft_workspace_client_secret,
            "code":          code,
            "redirect_uri":  _MICROSOFT_REDIRECT_URI,
            "grant_type":    "authorization_code",
            "scope":         _MICROSOFT_SCOPES,
        })
    if resp.is_error:
        return HTMLResponse(f"<h2>Token exchange failed</h2><pre>{escape(resp.text[:800])}</pre>", status_code=400)
    tokens = resp.json()
    from server.config import reload_settings, save_runtime_secret
    from server.services.workspace_integrations import base as integration_base

    if tokens.get("refresh_token"):
        save_runtime_secret("microsoft_workspace_refresh_token", tokens["refresh_token"])
    if tokens.get("access_token"):
        save_runtime_secret("microsoft_workspace_access_token", tokens["access_token"])
    reload_settings()
    integration_base._TOKEN_CACHE.pop("microsoft", None)
    record_audit("integration_connect", tool="microsoft_workspace", args={"provider": "microsoft"},
                 result="connected", risk="safe", status="ok")
    return HTMLResponse("""
        <html><body style="font-family:sans-serif;padding:40px;background:#09090f;color:#eef2ff">
        <h2 style="color:#a78bfa">Microsoft 365 connected!</h2>
        <p>Tokens saved. You can close this window and return to Luna.</p>
        </body></html>
    """)


def _token_from_header(authorization: str | None) -> str:
    if not authorization:
        return ""
    prefix = "Bearer "
    if authorization.startswith(prefix):
        return authorization[len(prefix):].strip()
    return authorization.strip()


@router.get("/status")
def status():
    return integration_status()


@router.post("/google/{service}/{action}")
async def google_action(
    service: str,
    action: str,
    payload: dict = Body(default={}),
    authorization: str | None = Header(default=None),
):
    try:
        result = await google_workspace(service, action, payload, _token_from_header(authorization))
        record_audit(
            "google_workspace",
            args={"service": service, "action": action},
            result=str(result.data)[:500],
            status="ok",
        )
        return result.as_dict()
    except WorkspaceIntegrationError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)


@router.post("/microsoft/{service}/{action}")
async def microsoft_action(
    service: str,
    action: str,
    payload: dict = Body(default={}),
    authorization: str | None = Header(default=None),
):
    try:
        result = await microsoft_workspace(service, action, payload, _token_from_header(authorization))
        record_audit(
            "microsoft_workspace",
            args={"service": service, "action": action},
            result=str(result.data)[:500],
            status="ok",
        )
        return result.as_dict()
    except WorkspaceIntegrationError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)

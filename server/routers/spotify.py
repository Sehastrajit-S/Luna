from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOauthError

from server.plugins.definition import PluginError
from server.plugins.spotify.client import spotify_service

router = APIRouter(prefix="/api/spotify", tags=["spotify"])


class PlayRequest(BaseModel):
    query: str | None = None


@router.get("/status")
def get_status():
    return {
        "connected": spotify_service.is_connected,
        "current":   spotify_service.get_current(),
    }


@router.get("/auth-url")
def get_auth_url():
    return {"url": spotify_service.get_auth_url()}


@router.get("/oauth/start")
def oauth_start():
    url = spotify_service.get_auth_url()
    if not url:
        return HTMLResponse("<p>Spotify sign-in is unavailable. Check Luna's integration settings.</p>", status_code=400)
    return RedirectResponse(url)


@router.get("/callback")
def oauth_callback(code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return HTMLResponse("<p>Spotify sign-in was not completed. Try again from Luna.</p>", status_code=400)
    try:
        spotify_service.handle_callback(code, state)
    except PluginError:
        return HTMLResponse("<p>This sign-in expired or changed. Start again from Luna.</p>", status_code=400)
    except (SpotifyOauthError, SpotifyException):
        return HTMLResponse("<p>Spotify could not complete sign-in. Try again from Luna.</p>", status_code=502)
    return HTMLResponse("""
<!doctype html>
<html>
<head><style>
  body { background:#09090f; color:#a78bfa; font-family:monospace;
         display:flex; align-items:center; justify-content:center; height:100vh; margin:0; }
</style></head>
<body>
  <p>Spotify connected. You can close this tab.</p>
  <script>setTimeout(() => window.close(), 1500)</script>
</body>
</html>
""")


@router.post("/play")
def play(req: PlayRequest):
    ok = spotify_service.play(req.query)
    return {"ok": ok, "current": spotify_service.get_current()}


@router.post("/pause")
def pause():
    ok = spotify_service.pause()
    return {"ok": ok}


@router.post("/next")
def next_track():
    ok = spotify_service.next_track()
    return {"ok": ok, "current": spotify_service.get_current()}


@router.post("/prev")
def prev_track():
    ok = spotify_service.prev_track()
    return {"ok": ok, "current": spotify_service.get_current()}

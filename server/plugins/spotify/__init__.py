"""Spotify plugin registration."""

import json

from server.config import DATA_DIR
from server.plugins.definition import Plugin


TOKEN_CACHE = DATA_DIR / "spotify_token.json"


def credentials_present() -> bool:
    try:
        token = json.loads(TOKEN_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(token, dict) and bool(token.get("refresh_token") or token.get("access_token"))


PLUGIN = Plugin(
    id="spotify",
    name="Spotify",
    description="Read playback for listening activity and optionally control playback.",
    credential_label="Spotify account",
    credential_url="",
    credential_help="Sign in to Spotify on the computer running Luna.",
    oauth_start="/api/spotify/oauth/start",
    oauth_credentials_present=credentials_present,
)

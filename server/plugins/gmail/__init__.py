"""Gmail plugin registration for Luna's Google Workspace connection."""

from server.config import settings
from server.plugins.definition import Plugin


def _signin_expired() -> bool:
    from server.services.workspace_integrations.base import google_signin_expired
    return google_signin_expired()


PLUGIN = Plugin(
    id="gmail",
    name="Gmail",
    description="Read Gmail for delivery updates and optionally send mail.",
    credential_label="Google account",
    credential_url="",
    credential_help="Sign in with Google. If you end up on a page that can\u2019t be reached, copy its address and paste it below.",
    oauth_start="/api/integrations/workspace/google/oauth/start",
    oauth_complete="/api/integrations/workspace/google/oauth/complete",
    # Not "connected" once Google has rejected the saved sign-in (see google_signin_expired).
    oauth_credentials_present=lambda: bool(
        settings.google_workspace_refresh_token or settings.google_workspace_access_token
    ) and not _signin_expired(),
)

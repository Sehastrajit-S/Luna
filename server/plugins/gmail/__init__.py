"""Gmail plugin registration for Luna's Google Workspace connection."""

from server.config import settings
from server.plugins.definition import Plugin


PLUGIN = Plugin(
    id="gmail",
    name="Gmail",
    description="Read Gmail for delivery updates and optionally send mail.",
    credential_label="Google account",
    credential_url="",
    credential_help="Sign in on the computer running Luna. Gmail uses the Google Workspace connection.",
    oauth_start="/api/integrations/workspace/google/oauth/start",
    oauth_credentials_present=lambda: bool(
        settings.google_workspace_refresh_token or settings.google_workspace_access_token
    ),
)

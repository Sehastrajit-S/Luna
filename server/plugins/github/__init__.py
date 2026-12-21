"""GitHub connection metadata and account verification."""

import httpx

from server.config import settings
from server.plugins.definition import Plugin, PluginError


async def verify_github(token: str) -> str:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get("https://api.github.com/user", headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        })
    if response.status_code in (401, 403):
        raise PluginError("GitHub rejected this token. Check its permissions and expiration.")
    response.raise_for_status()
    account = response.json().get("login")
    if not isinstance(account, str) or not account:
        raise PluginError("GitHub did not return an account for this token.")
    return account


PLUGIN = Plugin(
    id="github",
    name="GitHub",
    description="Read repositories, issues, and pull requests. Optionally allow issue, comment, and pull request creation.",
    credential_label="Personal access token",
    credential_url="https://github.com/settings/personal-access-tokens",
    credential_help="Give the token access to the repositories you want Luna to use.",
    verify=verify_github,
    legacy_credential=lambda: settings.github_token,
)

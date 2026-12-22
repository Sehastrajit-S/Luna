"""Contract for a built-in integration provider."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


class PluginError(ValueError):
    """An error that can be shown in the plugin manager."""


@dataclass(frozen=True)
class Plugin:
    id: str
    name: str
    description: str
    credential_label: str
    credential_url: str
    credential_help: str
    verify: Callable[[str], Awaitable[str]] | None = None
    legacy_credential: Callable[[], str] = str
    oauth_start: str = ""
    oauth_credentials_present: Callable[[], bool] | None = None

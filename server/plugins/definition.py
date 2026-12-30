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
    # Where to send the address the browser landed on, when the sign-in redirect could not reach Luna.
    oauth_complete: str = ""
    oauth_credentials_present: Callable[[], bool] | None = None
    # More than one thing to enter: {id, label, type, placeholder} each. The credential is then a JSON object of them.
    credential_fields: tuple[dict, ...] = ()
    # A small live list for other places to show, such as a Luna display. Gets the saved credential and returns
    # {title, items: [{id, title, status: running|queued|done|failed|stopped|other, percent, minutes}]}.
    card: Callable[[str], Awaitable[dict]] | None = None

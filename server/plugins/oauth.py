"""Track short-lived sign-ins and bind each callback to a plugin revision."""

import secrets
from threading import Lock
from time import monotonic

from server.plugins import manager
from server.plugins.definition import PluginError

_states: dict[str, tuple[str, int, float]] = {}
_lock = Lock()


def begin(plugin_id: str) -> str:
    revision = manager.oauth_revision(plugin_id)
    now = monotonic()
    state = secrets.token_urlsafe(24)
    with _lock:
        for key, (_, _, expiry) in list(_states.items()):
            if expiry <= now:
                del _states[key]
        if len(_states) >= 256:
            del _states[next(iter(_states))]
        _states[state] = (plugin_id, revision, now + 900)
    return state


def consume(plugin_id: str, state: str) -> int:
    with _lock:
        pending = _states.get(state)
        if pending is None or pending[0] != plugin_id or pending[2] <= monotonic():
            raise PluginError("This sign-in link expired. Start again from Luna.")
        del _states[state]
    return pending[1]

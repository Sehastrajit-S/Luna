"""Store plugin state and enforce permissions at the provider boundary."""

import sqlite3
from contextlib import contextmanager

from server.config import DATA_DIR
from server.plugins.catalog import PLUGINS
from server.plugins.definition import Plugin, PluginError

PERMISSIONS = ("read_only", "read_write")


@contextmanager
def _registry():
    path = DATA_DIR / "plugins.sqlite3"
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS plugins ("
                "id TEXT PRIMARY KEY, installed INTEGER NOT NULL, "
                "credential TEXT NOT NULL DEFAULT '', account TEXT NOT NULL DEFAULT '', "
                "permission TEXT NOT NULL DEFAULT 'read_only', revision INTEGER NOT NULL DEFAULT 0)"
            )
            db.execute("CREATE TABLE IF NOT EXISTS plugin_oauth (id TEXT PRIMARY KEY)")
            yield db
    finally:
        db.close()


def _state(db, plugin: Plugin):
    row = db.execute("SELECT * FROM plugins WHERE id = ?", (plugin.id,)).fetchone()
    if row is not None:
        state = dict(row)
        state["connected"] = (
            bool(db.execute("SELECT 1 FROM plugin_oauth WHERE id = ?", (plugin.id,)).fetchone())
            and plugin.oauth_credentials_present()
            if plugin.oauth_credentials_present else bool(state["credential"])
        )
        return state
    credential = plugin.legacy_credential()
    connected = plugin.oauth_credentials_present() if plugin.oauth_credentials_present else bool(credential)
    return {
        "installed": connected, "connected": connected, "credential": credential, "account": "",
        "permission": "read_write" if connected else "read_only", "revision": -1,
    }


def _public(plugin: Plugin, state):
    return {
        "id": plugin.id, "name": plugin.name, "description": plugin.description,
        "credential_label": plugin.credential_label, "credential_url": plugin.credential_url,
        "credential_help": plugin.credential_help, "installed": bool(state["installed"]),
        "connected": bool(state["installed"] and state["connected"]),
        "account": state["account"], "permission": state["permission"],
        "oauth_start": plugin.oauth_start,
        "oauth_complete": plugin.oauth_complete,
        "credential_fields": list(plugin.credential_fields), "card": plugin.card is not None,
    }


def catalog():
    with _registry() as db:
        return [_public(plugin, _state(db, plugin)) for plugin in PLUGINS.values()]


def _ensure_row(db, plugin: Plugin):
    state = _state(db, plugin)
    created = db.execute(
        "INSERT OR IGNORE INTO plugins (id, installed, credential, account, permission) VALUES (?, ?, ?, ?, ?)",
        (plugin.id, state["installed"], state["credential"], state["account"], state["permission"]),
    )
    if created.rowcount and plugin.oauth_credentials_present and state["connected"]:
        db.execute("INSERT INTO plugin_oauth (id) VALUES (?)", (plugin.id,))


def install(plugin: Plugin):
    with _registry() as db:
        _ensure_row(db, plugin)
        db.execute("UPDATE plugins SET installed = 1 WHERE id = ?", (plugin.id,))
        return _public(plugin, _state(db, plugin))


def disconnect(plugin: Plugin, *, uninstall=False):
    with _registry() as db:
        _ensure_row(db, plugin)
        db.execute(
            "UPDATE plugins SET installed = CASE WHEN ? THEN 0 ELSE installed END, "
            "credential = '', account = '', permission = 'read_only', revision = revision + 1 WHERE id = ?",
            (uninstall, plugin.id),
        )
        db.execute("DELETE FROM plugin_oauth WHERE id = ?", (plugin.id,))
        return _public(plugin, _state(db, plugin))


def set_permission(plugin: Plugin, permission: str):
    if permission not in PERMISSIONS:
        raise PluginError("Choose Allow reads or Allow reads and writes.")
    with _registry() as db:
        _ensure_row(db, plugin)
        changed = db.execute("UPDATE plugins SET permission = ? WHERE id = ? AND installed = 1",
                             (permission, plugin.id))
        if not changed.rowcount:
            raise PluginError(f"Install {plugin.name} first.")
        return _public(plugin, _state(db, plugin))


async def connect(plugin: Plugin, credential: str):
    if plugin.verify is None:
        raise PluginError(f"Use the {plugin.name} sign-in button in Settings → Integrations.")
    credential = credential.strip()
    if not credential or len(credential) > 1024 or not credential.isascii() or any(c.isspace() for c in credential):
        raise PluginError(f"Enter a valid {plugin.credential_label.lower()}.")
    with _registry() as db:
        _ensure_row(db, plugin)
        state = _state(db, plugin)
        if not state["installed"]:
            raise PluginError(f"Install {plugin.name} first.")
        revision = state["revision"]

    account = await plugin.verify(credential)

    with _registry() as db:
        changed = db.execute(
            "UPDATE plugins SET credential = ?, account = ?, revision = revision + 1 "
            "WHERE id = ? AND installed = 1 AND revision = ?",
            (credential, account, plugin.id, revision),
        )
        if not changed.rowcount:
            raise PluginError("The connection changed. Check the plugin and try again.")
        return _public(plugin, _state(db, plugin))


def _authorized_state(plugin_id: str, *, write=False, supplied_credential=False):
    plugin = PLUGINS[plugin_id]
    with _registry() as db:
        state = _state(db, plugin)
    if supplied_credential and state["revision"] == -1 and not state["connected"]:
        return state
    if not state["installed"] or not state["connected"]:
        raise PluginError(f"Install and connect {plugin.name} in Settings → Integrations.")
    if write and state["permission"] != "read_write":
        raise PluginError(f"{plugin.name} is read-only. Change its permissions in Settings → Integrations.")
    return state


def credential_for(plugin_id: str, *, write=False) -> str:
    """Recheck the saved policy on every provider request, including MCP callers."""
    state = _authorized_state(plugin_id, write=write)
    return state["credential"]


def require_oauth_access(plugin_id: str, *, write=False, supplied_credential=False):
    _authorized_state(plugin_id, write=write, supplied_credential=supplied_credential)


def oauth_revision(plugin_id: str) -> int:
    with _registry() as db:
        return _state(db, PLUGINS[plugin_id])["revision"]


def complete_oauth(plugin_id: str, revision: int, save_credentials):
    plugin = PLUGINS[plugin_id]
    with _registry() as db:
        db.execute("BEGIN IMMEDIATE")
        if _state(db, plugin)["revision"] != revision:
            raise PluginError("The connection changed. Start sign-in again from Luna.")
        _ensure_row(db, plugin)
        save_credentials()
        db.execute("INSERT OR IGNORE INTO plugin_oauth (id) VALUES (?)", (plugin_id,))
        db.execute("UPDATE plugins SET installed = 1, revision = revision + 1 WHERE id = ?", (plugin_id,))

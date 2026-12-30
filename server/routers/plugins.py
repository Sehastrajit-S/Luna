"""Install, connect, and configure trusted Luna plugins."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, SecretStr

from server.plugins import manager as plugin_manager
from server.plugins.catalog import PLUGINS
from server.plugins.definition import PluginError
from server.core.access import may_change_settings

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


async def require_local_token(request: Request):
    if not await may_change_settings(request.scope, request.headers.get("x-luna-token")):
        raise HTTPException(403, "Luna needs its local access token to change plugins.")


def get_plugin(plugin_id: str):
    plugin = PLUGINS.get(plugin_id)
    if plugin is None:
        raise HTTPException(404, "That plugin is not in the catalog.")
    return plugin


class Connection(BaseModel):
    credential: SecretStr


class Permission(BaseModel):
    permission: str


@router.get("")
def list_plugins():
    return plugin_manager.catalog()


@router.get("/{plugin_id}/card")
async def card(plugin_id: str):
    """What the plugin has to show right now. See `Plugin.card`."""
    plugin = get_plugin(plugin_id)
    if plugin.card is None:
        raise HTTPException(404, f"{plugin.name} has no card.")
    try:
        return await plugin.card(plugin_manager.credential_for(plugin_id))
    except PluginError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"Luna could not reach {plugin.name}.") from exc


@router.put("/{plugin_id}/installation", dependencies=[Depends(require_local_token)])
def install(plugin_id: str):
    return plugin_manager.install(get_plugin(plugin_id))


@router.delete("/{plugin_id}/installation", dependencies=[Depends(require_local_token)])
def uninstall(plugin_id: str):
    return plugin_manager.disconnect(get_plugin(plugin_id), uninstall=True)


@router.put("/{plugin_id}/connection", dependencies=[Depends(require_local_token)])
async def connect(plugin_id: str, connection: Connection):
    plugin = get_plugin(plugin_id)
    try:
        return await plugin_manager.connect(plugin, connection.credential.get_secret_value())
    except PluginError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"Luna could not verify the connection with {plugin.name}. Try again.") from exc


@router.delete("/{plugin_id}/connection", dependencies=[Depends(require_local_token)])
def disconnect(plugin_id: str):
    return plugin_manager.disconnect(get_plugin(plugin_id))


@router.put("/{plugin_id}/permission", dependencies=[Depends(require_local_token)])
def set_permission(plugin_id: str, payload: Permission):
    plugin = get_plugin(plugin_id)
    try:
        return plugin_manager.set_permission(plugin, payload.permission)
    except PluginError as exc:
        raise HTTPException(400, str(exc)) from exc

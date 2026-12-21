"""Tool handlers for desktop."""

import asyncio
import json

from server.services.tool_runner.call import ToolCall


async def launch_app_tool(call: ToolCall) -> str | None:
    from server.services.app_launcher import launch_app

    args = call.args
    success, msg = launch_app(args.get("app", ""))
    if not success:
        return f"failed: {msg}"
    # Starting isn't proof: look for its window before saying it's open.
    from server.services.app_launcher import find_app
    from server.services.tool_runner.verification import verify_app_window
    _found, target = find_app(args.get("app", ""))
    evidence = await asyncio.to_thread(verify_app_window, args.get("app", ""), target)
    if evidence.verified:
        return f"opened successfully. Verified: a '{evidence.window['title']}' window is open."
    return ("asked Windows to open it, but no window for it appeared within 6 seconds. "
            "It may still be starting, or it failed silently. Don't say it's open; say it was started "
            "and may need a moment, or ask the user to check.")


async def close_app_tool(call: ToolCall) -> str | None:
    from server.services.app_launcher import close_app

    args = call.args
    success, msg = close_app(args.get("app", ""))
    return "closed successfully" if success else f"failed: {msg}"


async def list_open_apps_tool(_call: ToolCall) -> str | None:
    from server.services.app_launcher import list_open_apps

    apps = list_open_apps()
    if not apps:
        return "No apps have an open window right now."
    return json.dumps({"open_apps": apps[:40], "count": len(apps)})


async def list_apps(_call: ToolCall) -> str | None:
    from server.services.app_launcher import list_known_apps

    apps = list_known_apps()
    return json.dumps({"apps": apps[:200], "count": len(apps)})


async def room_query(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services.perception import room_answers
    if tool_name == "room_inventory":
        return await asyncio.to_thread(room_answers.inventory)
    if tool_name == "room_where_is":
        return await asyncio.to_thread(room_answers.where_is, str(args.get("thing", "")))
    if tool_name == "room_near":
        return await asyncio.to_thread(room_answers.whats_near, str(args.get("thing", "")))
    return await asyncio.to_thread(room_answers.what_changed, int(args.get("minutes") or 120))


async def server_screen(call: ToolCall) -> str | None:
    args = call.args
    conversation_id = call.conversation_id
    from server.services.diagnostics import engine_status
    wanted = str(args.get("screen") or "").lower().strip()
    if wanted not in engine_status.NAMES:
        return "error: screen must be 'engine' (Luna's dashboard) or 'infra' (the infra hub)"
    ok, said = await engine_status.show(wanted, conversation_id)
    return said if ok else f"error: {said}"


async def screen_action(call: ToolCall) -> str | None:
    from server.services.perception.screen_perception import execute_screen_tool

    tool_name = call.tool_name
    args = call.args
    result = execute_screen_tool(tool_name, args)
    if "error" in result:
        return f"failed: {result['error']}"
    return json.dumps(result)[:200]


async def system_control(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services import system_controls
    dispatch = {
        "get_volume":       lambda: system_controls.get_volume(),
        "set_volume":       lambda: system_controls.set_volume(int(args.get("level", 50))),
        "mute_audio":       lambda: system_controls.mute_audio(),
        "unmute_audio":     lambda: system_controls.unmute_audio(),
        "get_brightness":   lambda: system_controls.get_brightness(),
        "set_brightness":   lambda: system_controls.set_brightness(int(args.get("level", 50))),
        "lock_screen":      lambda: system_controls.lock_screen(),
        "turn_off_display": lambda: system_controls.turn_off_display(),
        "sleep_system":     lambda: system_controls.sleep_system(),
        "get_clipboard":    lambda: system_controls.get_clipboard(),
        "set_clipboard":    lambda: system_controls.set_clipboard(args.get("text", "")),
        "get_system_info":  lambda: system_controls.get_system_info(),
    }
    result = dispatch[tool_name]()
    # Controls return (ok, value): report failures as errors, successes as the value.
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], bool):
        ok, value = result
        if not ok:
            return f"Error: {value}"
        result = value if value is not None else "done"
    return json.dumps(result)[:4000] if isinstance(result, (dict, list)) else str(result)


TOOLS = {
    "launch_app": launch_app_tool,
    "close_app": close_app_tool,
    "list_open_apps": list_open_apps_tool,
    "list_apps": list_apps,
    "room_where_is": room_query,
    "room_changes": room_query,
    "room_near": room_query,
    "room_inventory": room_query,
    "server_screen": server_screen,
    "take_screenshot": screen_action,
    "get_active_window": screen_action,
    "find_text_on_screen": screen_action,
    "click_at": screen_action,
    "type_text": screen_action,
    "get_volume": system_control,
    "set_volume": system_control,
    "mute_audio": system_control,
    "unmute_audio": system_control,
    "get_brightness": system_control,
    "set_brightness": system_control,
    "lock_screen": system_control,
    "turn_off_display": system_control,
    "sleep_system": system_control,
    "get_clipboard": system_control,
    "set_clipboard": system_control,
    "get_system_info": system_control,
}

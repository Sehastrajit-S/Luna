"""Tool handlers for media."""

import asyncio
import sys

from server.services.tool_runner.call import ToolCall


async def daily_news(call: ToolCall) -> str | None:
    args = call.args
    from server.services.dashboard.news import daily_news
    return await daily_news(str(args.get("topic") or ""), args.get("limit") or 8)


async def compare_store_prices(call: ToolCall) -> str | None:
    args = call.args
    from server.services.shopping import ShoppingError, compare_store_prices, format_for_chat
    try:
        result = await compare_store_prices(str(args.get("product", "")), args.get("stores") or None)
    except ShoppingError as e:
        return f"Error: {e.message}"
    return format_for_chat(result)


async def spotify_play(call: ToolCall) -> str | None:
    from server.plugins.spotify.client import spotify_service

    args = call.args
    db = call.db
    from server.services.media import music_taste
    pick = music_taste.resolve(args.get("query"), db)
    if pick and not pick.query:
        return f"Nothing played. {music_taste.unknown_reply(pick)}"
    ok = spotify_service.play((pick.query if pick else args.get("query")) or None)
    if ok:
        on = spotify_service.started
        return f'playing "{on["title"]}" by {on["artist"]}' if on and args.get("query") else "playing"
    if spotify_service.needs_auth:
        auth_url = spotify_service.get_auth_url()
        if auth_url:
            import webbrowser
            webbrowser.open(auth_url)
        return "Spotify needs authorization. The auth page was opened in the browser. Tell the user to log in, allow access, then try again."
    if not spotify_service._ready:
        return "Spotify is not configured. Tell the user to add spotify_client_id and spotify_client_secret to .env."
    return "Spotify playback is not available. Tell the user to open Spotify on this computer or another active device, then try again."


async def spotify_pause(_call: ToolCall) -> str | None:
    from server.plugins.spotify.client import spotify_service

    ok = spotify_service.pause()
    return "paused" if ok else "couldn't pause"


async def spotify_next(_call: ToolCall) -> str | None:
    from server.plugins.spotify.client import spotify_service

    ok = spotify_service.next_track()
    return "skipped" if ok else "couldn't skip"


async def spotify_prev(_call: ToolCall) -> str | None:
    from server.plugins.spotify.client import spotify_service

    ok = spotify_service.prev_track()
    return "went back" if ok else "couldn't go back"


async def spotify_queue(call: ToolCall) -> str | None:
    from server.plugins.spotify.client import spotify_service

    args = call.args
    db = call.db
    from server.services.media import music_taste
    pick = music_taste.resolve(args.get("query"), db)
    if pick and not pick.query:
        return f"Nothing queued. {music_taste.unknown_reply(pick)}"
    ok = spotify_service.queue(pick.query if pick else args.get("query", ""))
    return "queued" if ok else "couldn't queue"


async def switch_audio(call: ToolCall) -> str | None:
    args = call.args
    wanted = (args.get("device_name") or "").lower().strip()
    from server.config import settings
    bathroom = (settings.bathroom_speaker or "").strip().lower()
    if bathroom and wanted in ("bathroom", "sink", "bathroom speaker"):
        wanted = bathroom      # the user's own bathroom speaker (BATHROOM_SPEAKER in .env)
    if sys.platform != "win32":
        # Luna's server has no speakers of its own: the PC switches its output and says what happened.
        from server.services.system_controls import pc_control
        return await asyncio.to_thread(pc_control.switch_output, wanted, args.get("device_name") or wanted)
    from server.services.system_controls.audio_switcher import list_output_devices, set_default_device
    devices = list_output_devices()
    def _score(dev_name: str) -> int:
        low = dev_name.lower()
        return sum(1 for w in wanted.split() if w in low)
    best = max(devices, key=lambda d: _score(d["name"]), default=None)
    if best and _score(best["name"]) > 0:
        ok = set_default_device(best["id"])
        return f"switched to {best['name']}" if ok else f"failed to switch to {best['name']}"
    return f"no device matching '{args.get('device_name')}' found"


async def start_recipe(call: ToolCall) -> str | None:
    args = call.args
    from server.services.hud import recipes
    return await recipes.tool_start(args)


async def recipe_control(call: ToolCall) -> str | None:
    args = call.args
    from server.services.hud import recipes
    return recipes.tool_control(args)


TOOLS = {
    "daily_news": daily_news,
    "compare_store_prices": compare_store_prices,
    "spotify_play": spotify_play,
    "spotify_pause": spotify_pause,
    "spotify_next": spotify_next,
    "spotify_prev": spotify_prev,
    "spotify_queue": spotify_queue,
    "switch_audio": switch_audio,
    "start_recipe": start_recipe,
    "recipe_control": recipe_control,
}

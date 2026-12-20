"""Tool call execution dispatcher."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from sqlalchemy.orm import Session


def _read_project_file(args: dict) -> str:
    """A project file for the model, or a clear reason it couldn't be read."""
    from server.services.projects import ProjectError, read_project_file
    try:
        found = read_project_file(args.get("file") or args.get("path") or "", args.get("project") or None)
    except ProjectError as e:
        return f"failed: {e.message}"
    except OSError as e:
        return f"failed: couldn't read it ({e.strerror or e})."
    note = " (first 20,000 characters)" if found["truncated"] else ""
    return f"File {found['path']} in project {found['project']}{note}:\n\n{found['content'][:6000]}"


async def execute_tool_call(tc: dict, db: Session, conversation_id: int) -> str:
    """Execute a structured tool call. Returns a short result string. Recorded as a telemetry span."""
    from server.services.telemetry import tracer

    from server.services import read_only_turn
    if read_only_turn.refuses(str(tc.get("tool", ""))):
        return "Not available right now: this is a read-only turn (Luna's self-test). Answer from memory."
    span = tracer.start("tool_call", conversation_id=conversation_id, tool=str(tc.get("tool", "")))
    error: BaseException | None = None
    try:
        result = await _execute_tool_call(tc, db, conversation_id)
        if isinstance(result, str) and result.lower().startswith(("failed", "error")):
            span.status = "error"
        return result
    except BaseException as exc:
        error = exc if not isinstance(exc, asyncio.CancelledError) else None
        raise
    finally:
        tracer.end(span, error)


async def _execute_tool_call(tc: dict, db: Session, conversation_id: int) -> str:
    tool_name = tc.get("tool", "")
    args = tc.get("args", {})

    from server.services.app_launcher import launch_app, close_app, list_known_apps, list_open_apps
    from server.services.spotify import spotify_service
    from server.services.screen_perception import execute_screen_tool
    from server.models.database import Task, CalendarEvent

    try:
        if tool_name == "launch_app":
            success, msg = launch_app(args.get("app", ""))
            if not success:
                return f"failed: {msg}"
            # Starting isn't proof: look for its window before saying it's open.
            from server.services.app_launcher import find_app
            from server.services.verification import verify_app_window
            _found, target = find_app(args.get("app", ""))
            evidence = await asyncio.to_thread(verify_app_window, args.get("app", ""), target)
            if evidence.verified:
                return f"opened successfully. Verified: a '{evidence.window['title']}' window is open."
            return ("asked Windows to open it, but no window for it appeared within 6 seconds. "
                    "It may still be starting, or it failed silently. Don't say it's open; say it was started "
                    "and may need a moment, or ask the user to check.")

        elif tool_name == "close_app":
            success, msg = close_app(args.get("app", ""))
            return "closed successfully" if success else f"failed: {msg}"

        elif tool_name == "open_website":
            from server.services.audit_log import record_audit
            from server.services.browser_open import describe, open_website, remember_question, request_for
            request = request_for(args.get("site", ""), args.get("browser", ""), args.get("profile", ""))
            if request is None:
                return "failed: say which site or URL to open."
            result = await asyncio.to_thread(open_website, request)
            record_audit("tool_call", tool=tool_name, args=args, result=describe(result)[:300],
                         status="error" if result["error"] else "ok", conversation_id=conversation_id)
            if result.get("question"):
                remember_question(conversation_id, request, result)
                return ("Nothing opened yet: ask the user this, word for word, and wait for their answer "
                        "(their reply opens it):\n" + describe(result))
            return ("failed: " if result["error"] else "") + describe(result)

        elif tool_name == "message_contact":
            from server.services.audit_log import record_audit
            from server.services.messaging import MessageError, describe as describe_send, send_whatsapp
            app = (args.get("app") or "whatsapp").lower().replace(" ", "")
            if app != "whatsapp":
                return f"failed: I can only send WhatsApp messages from this computer so far, not {app}."
            audit_args = {"to": args.get("to", ""), "text": str(args.get("text", ""))[:200], "app": "whatsapp"}
            try:
                sent = await asyncio.to_thread(send_whatsapp, args.get("to", ""), args.get("text", ""))
            except MessageError as e:
                record_audit("message_contact", tool=tool_name, args=audit_args, result=e.message, risk="risky",
                             status=f"stopped:{e.kind}", conversation_id=conversation_id)
                shot = f" Screenshot: {e.screenshot}" if e.screenshot else ""
                return f"failed: {e.message}{shot} Tell the user exactly this; don't say it was sent."
            record_audit("message_contact", tool=tool_name, args=audit_args, result=describe_send(sent)[:300],
                         risk="risky", conversation_id=conversation_id)
            from server.services.messaging import remember_contact
            remember_contact(conversation_id, args.get("to", ""))   # "send him …" next means this person
            return describe_send(sent)

        elif tool_name == "open_chat":
            from server.services.audit_log import record_audit
            from server.services.messaging import MessageError, describe_open, open_whatsapp_chat
            audit_args = {"to": args.get("to", ""), "app": "whatsapp"}
            try:
                opened = await asyncio.to_thread(open_whatsapp_chat, args.get("to", ""))
            except MessageError as e:
                record_audit("open_chat", tool=tool_name, args=audit_args, result=e.message,
                             status=f"stopped:{e.kind}", conversation_id=conversation_id)
                return f"failed: {e.message} Tell the user exactly this; don't say it opened."
            record_audit("open_chat", tool=tool_name, args=audit_args, result=describe_open(opened)[:300],
                         conversation_id=conversation_id)
            return describe_open(opened)

        elif tool_name.startswith("luna_browser_"):
            from server.services.audit_log import record_audit
            from server.services.luna_browser import BrowserError, run_tool
            risk = "risky" if tool_name in ("luna_browser_click", "luna_browser_type") else None
            audit_args = {k: (str(v)[:200] if k != "text" else f"<{len(str(v))} chars>") for k, v in args.items()}
            try:
                page = await run_tool(tool_name, args)
            except BrowserError as e:
                record_audit("luna_browser", tool=tool_name, args=audit_args, result=e.message[:300], risk=risk,
                             status=f"error:{e.kind}", conversation_id=conversation_id)
                return f"failed: {e.message}"
            record_audit("luna_browser", tool=tool_name, args=audit_args, result=page.splitlines()[0][:300],
                         risk=risk, conversation_id=conversation_id)
            return page

        elif tool_name == "read_website":
            from server.services.audit_log import record_audit
            from server.services.site_reader import plan_read, read_site
            plan = plan_read(args)
            if "error" in plan:
                return f"failed: {plan['error']}"
            read = await asyncio.to_thread(read_site, **plan["read"])
            data = read.as_tool_result(plan.get("limit"), plan.get("max_age"))
            record_audit("tool_call", tool=tool_name, args=args,
                         result=f"{len(read.posts)} posts, {read.screens} screens, {read.stopped_because or read.error}"[:300],
                         status="error" if read.error else "ok", conversation_id=conversation_id)
            return json.dumps(data, ensure_ascii=False)[:9000]

        elif tool_name == "brief_messages":
            from server.services.audit_log import record_audit
            from server.services import messages_brief
            wanted = [s for s in (args.get("sources") or []) if s in ("whatsapp", "gmail", "outlook")]
            briefs = await messages_brief.brief(wanted or ["whatsapp", "gmail", "outlook"])
            text = messages_brief.describe(briefs)
            record_audit("tool_call", tool=tool_name, args=args,
                         result="; ".join(f"{b.source}: {'ok' if b.ok else b.note[:60]} ({len(b.items)})" for b in briefs),
                         conversation_id=conversation_id)
            return text

        elif tool_name == "list_open_apps":
            apps = list_open_apps()
            if not apps:
                return "No apps have an open window right now."
            return json.dumps({"open_apps": apps[:40], "count": len(apps)})

        elif tool_name == "list_apps":
            apps = list_known_apps()
            return json.dumps({"apps": apps[:200], "count": len(apps)})

        elif tool_name == "save_memory":
            # Read back from the database: the reply says what is stored, not what was meant.
            from server.models.database import Fact
            from server.services.memory_manager import MemoryManager
            fact = " ".join(str(args.get("fact", "")).split())
            if len(fact) < 4:
                return "Error: nothing to remember — give the fact as a sentence."
            fact_id = await MemoryManager(db).store_fact(
                fact, str(args.get("category") or "personal"), conversation_id=conversation_id,
                confidence=1.0, importance=0.8, source="explicit")
            if not fact_id:
                return ("Not saved: the current date or time isn't something to remember, "
                        "since it changes. Luna reads the clock instead.")
            stored = db.query(Fact).filter_by(id=fact_id, is_active=True).first()
            return f"Saved to memory: {stored.content}" if stored else "Error: the memory didn't save."

        elif tool_name == "forget_memory":
            from server.services.memory_manager import MemoryManager
            about = str(args.get("about", "")).strip()
            forgotten = MemoryManager(db).forget(about)
            if not forgotten:
                return f"Nothing in memory matched “{about}”, so there was nothing to forget."
            return f"Forgot {len(forgotten)} memor{'y' if len(forgotten) == 1 else 'ies'}: " + "; ".join(forgotten)

        elif tool_name == "daily_news":
            from server.services.dashboard.news import daily_news
            return await daily_news(str(args.get("topic") or ""), args.get("limit") or 8)

        elif tool_name in ("room_where_is", "room_changes", "room_near", "room_inventory"):
            from server.services import room_answers
            if tool_name == "room_inventory":
                return await asyncio.to_thread(room_answers.inventory)
            if tool_name == "room_where_is":
                return await asyncio.to_thread(room_answers.where_is, str(args.get("thing", "")))
            if tool_name == "room_near":
                return await asyncio.to_thread(room_answers.whats_near, str(args.get("thing", "")))
            return await asyncio.to_thread(room_answers.what_changed, int(args.get("minutes") or 120))

        elif tool_name in ("expenses_record", "ledger_income", "ledger_transfer", "ledger_undo",
                           "ledger_add_account", "ledger_opening_balance", "budget_set", "budget_status",
                           "ledger_report", "ledger_balances", "ledger_entries"):
            from server.services import ledger_tools
            return await asyncio.to_thread(ledger_tools.run, tool_name, args, db)

        elif tool_name == "calculate":
            from server.services.calculator import calculate
            return calculate(str(args.get("expression", "")))

        elif tool_name == "compare_store_prices":
            from server.services.shopping import ShoppingError, compare_store_prices, format_for_chat
            try:
                result = await compare_store_prices(str(args.get("product", "")), args.get("stores") or None)
            except ShoppingError as e:
                return f"Error: {e.message}"
            return format_for_chat(result)

        elif tool_name == "spotify_play":
            from server.services import music_taste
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

        elif tool_name == "spotify_pause":
            ok = spotify_service.pause()
            return "paused" if ok else "couldn't pause"

        elif tool_name == "spotify_next":
            ok = spotify_service.next_track()
            return "skipped" if ok else "couldn't skip"

        elif tool_name == "spotify_prev":
            ok = spotify_service.prev_track()
            return "went back" if ok else "couldn't go back"

        elif tool_name == "spotify_queue":
            from server.services import music_taste
            pick = music_taste.resolve(args.get("query"), db)
            if pick and not pick.query:
                return f"Nothing queued. {music_taste.unknown_reply(pick)}"
            ok = spotify_service.queue(pick.query if pick else args.get("query", ""))
            return "queued" if ok else "couldn't queue"

        elif tool_name == "server_screen":
            from server.services import engine_status
            wanted = str(args.get("screen") or "").lower().strip()
            if wanted not in engine_status.NAMES:
                return "error: screen must be 'engine' (Luna's dashboard) or 'infra' (the infra hub)"
            ok, said = await engine_status.show(wanted, conversation_id)
            return said if ok else f"error: {said}"

        elif tool_name == "switch_audio":
            wanted = (args.get("device_name") or "").lower().strip()
            from server.config import settings
            bathroom = (settings.bathroom_speaker or "").strip().lower()
            if bathroom and wanted in ("bathroom", "sink", "bathroom speaker"):
                wanted = bathroom      # the user's own bathroom speaker (BATHROOM_SPEAKER in .env)
            if sys.platform != "win32":
                # Luna's server has no speakers of its own: the PC switches its output and says what happened.
                from server.services import pc_control
                return await asyncio.to_thread(pc_control.switch_output, wanted, args.get("device_name") or wanted)
            from server.services.audio_switcher import list_output_devices, set_default_device
            devices = list_output_devices()
            def _score(dev_name: str) -> int:
                low = dev_name.lower()
                return sum(1 for w in wanted.split() if w in low)
            best = max(devices, key=lambda d: _score(d["name"]), default=None)
            if best and _score(best["name"]) > 0:
                ok = set_default_device(best["id"])
                return f"switched to {best['name']}" if ok else f"failed to switch to {best['name']}"
            return f"no device matching '{args.get('device_name')}' found"

        elif tool_name == "browse_url":
            url = args.get("url", "")
            if url.startswith("http"):
                os.startfile(url)
            return f"opened {url}"

        elif tool_name in ("create_task", "create_event"):
            # Same save path as [TASK:…]/[EVENT:…]: local time → UTC, same title
            # updates, and the confirmation is read back from the database.
            from server.services.command_parser.commands import save_and_verify
            if tool_name == "create_task":
                cmd = {"type": "task", "title": str(args.get("title") or "task"),
                       "due": args.get("due"), "priority": args.get("priority")}
            else:
                cmd = {"type": "event", "title": str(args.get("title") or "event"),
                       "datetime": args.get("datetime"), "duration": args.get("duration", 60)}
            return save_and_verify(db, cmd)

        elif tool_name in ("take_screenshot", "get_active_window", "find_text_on_screen", "click_at", "type_text"):
            result = execute_screen_tool(tool_name, args)
            if "error" in result:
                return f"failed: {result['error']}"
            return json.dumps(result)[:200]

        elif tool_name == "web_search":
            from server.services.web_tools import web_search
            return await web_search(args.get("query", ""))

        elif tool_name == "use_skill":
            # Generic: runs whichever server/skills/<id> is named (or best matches).
            from server.services.skill_runtime import get_search_skill, pick_search_skill, run_search_skill, run_web_search
            request = str(args.get("request") or args.get("query") or "")
            skill = get_search_skill(str(args.get("skill", ""))) or pick_search_skill(request)
            run = await (run_search_skill(skill, request) if skill else run_web_search(request))
            return run.answer

        elif tool_name == "web_research":
            from server.services.web_tools import web_research
            return await web_research(args.get("query", ""))

        elif tool_name == "deep_research":
            from server.services.deep_research import deep_research
            rounds = max(1, min(3, int(args.get("rounds") or 2)))
            return await deep_research(str(args.get("question") or args.get("query") or ""), rounds=rounds)

        elif tool_name == "start_recipe":
            from server.services.hud import recipes
            return await recipes.tool_start(args)

        elif tool_name == "search_library":
            from server.services.knowledge import search as library
            return await library.tool_search(args)

        elif tool_name == "reference_search":
            from server.services.knowledge import reference
            return await reference.tool_search(args)

        elif tool_name == "save_to_library":
            from server.services.knowledge import search as library
            return await library.tool_save(args, db, conversation_id)

        elif tool_name == "recipe_control":
            from server.services.hud import recipes
            return recipes.tool_control(args)

        elif tool_name == "work_briefing":
            from server.services.work_briefing import work_briefing
            sources = args.get("sources") or None
            if isinstance(sources, str):
                sources = [s.strip() for s in sources.split(",") if s.strip()]
            # People name one or two tools ("anything on GitHub?"). A longer list is the model guessing
            # which tools exist, and it leaves out connected ones, so give the whole briefing instead.
            if sources and len(sources) >= 3:
                sources = None
            return await work_briefing(db, sources, int(args.get("hours") or 24))

        elif tool_name == "analyze_data":
            from server.services.data_analysis import analyze_data
            return await analyze_data(db, conversation_id, args)

        elif tool_name == "dataset_search":
            from server.services.web_tools import dataset_search
            return await dataset_search(args.get("query", ""))

        elif tool_name == "web_fetch":
            from server.services.web_tools import web_fetch
            return await web_fetch(args.get("url", ""))

        elif tool_name == "web_download_file":
            from server.services.web_tools import web_download_file
            result = await web_download_file(args.get("url", ""), args.get("path", ""))
            return json.dumps(result)[:4000]

        elif tool_name == "browser_open":
            from server.services.audit_log import record_audit
            from server.services.browser_automation import browser_open
            result = browser_open(args.get("url", ""))
            record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result)[:500], conversation_id=conversation_id)
            return f"opened {result.get('url')}"

        elif tool_name == "browser_read":
            from server.services.audit_log import record_audit
            from server.services.browser_automation import browser_read
            result = await browser_read(args.get("url", ""))
            record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result)[:500], conversation_id=conversation_id)
            return json.dumps(result)[:4000]

        elif tool_name == "workspace_read":
            from server.services.audit_log import record_audit
            from server.services.workspace import read_workspace_file
            path = args.get("path", "")
            try:
                content = read_workspace_file(path)
            except FileNotFoundError:
                # Not in Luna's own workspace: it may be a file in one of the user's projects.
                result = _read_project_file({"file": path})
                record_audit("tool_call", tool=tool_name, args=args, result=result[:200], conversation_id=conversation_id)
                return result
            record_audit("tool_call", tool=tool_name, args=args, result=f"{len(content)} chars", conversation_id=conversation_id)
            return content[:4000]

        elif tool_name == "project_read_file":
            from server.services.audit_log import record_audit
            result = _read_project_file(args)
            record_audit("tool_call", tool=tool_name, args=args, result=result[:200], conversation_id=conversation_id)
            return result

        elif tool_name == "claude_code":
            from server.services.audit_log import record_audit
            from server.services.projects import ProjectError, open_claude_code
            try:
                opened = await asyncio.to_thread(open_claude_code, args.get("task", ""), args.get("project") or None)
            except ProjectError as e:
                record_audit("claude_code", tool=tool_name, args=args, result=e.message, risk="risky", status="error",
                             conversation_id=conversation_id)
                return f"failed: {e.message}"
            evidence = opened["evidence"]
            record_audit("claude_code", tool=tool_name, args={**args, "project": opened["project"]},
                         result=f"{opened['path']} | {evidence.summary()[:300]}", risk="risky",
                         status="ok" if evidence.verified else "unverified", conversation_id=conversation_id)
            if not evidence.verified:
                return (f"Asked to open Claude Code in {opened['project']} ({opened['path']}), but couldn't confirm it "
                        f"started. Checks: {evidence.summary()} Tell the user it may not have opened.")
            return (f"Opened Claude Code in a new terminal window in {opened['project']} ({opened['path']}) with the task. "
                    f"Verified — {evidence.summary()}\n"
                    "It will ask the user in that window before changing files. Report only what the checks show; "
                    "for later progress use check_claude_code.")

        elif tool_name == "check_claude_code":
            from server.services.audit_log import record_audit
            from server.services.projects import ProjectError, check_claude_code
            try:
                status = await asyncio.to_thread(check_claude_code, args.get("project") or None)
            except ProjectError as e:
                return f"failed: {e.message}"
            evidence = status["evidence"]
            record_audit("tool_call", tool=tool_name, args=args, result=evidence.summary()[:300], conversation_id=conversation_id)
            if not status["running"]:
                return f"No Claude Code session is running in {status['project']} ({status['path']}). It finished or was closed."
            return f"Claude Code is running in {status['project']}. {evidence.summary()}"

        elif tool_name == "workspace_read_base64":
            from server.services.audit_log import record_audit
            from server.services.workspace import read_workspace_file_base64
            result = read_workspace_file_base64(args.get("path", ""))
            record_audit("tool_call", tool=tool_name, args=args, result=f"{result['size']} bytes", conversation_id=conversation_id)
            return json.dumps(result)[:4000]

        elif tool_name == "workspace_write":
            from server.services.audit_log import record_audit
            from server.services.workspace import write_workspace_file
            result = write_workspace_file(args.get("path", ""), args.get("content", ""))
            record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result), conversation_id=conversation_id)
            return f"workspace file written: {result['path']}"

        elif tool_name == "workspace_write_base64":
            from server.services.audit_log import record_audit
            from server.services.workspace import write_workspace_file_base64
            result = write_workspace_file_base64(args.get("path", ""), args.get("content_base64", ""))
            record_audit("tool_call", tool=tool_name, args={"path": args.get("path", "")}, result=json.dumps(result), conversation_id=conversation_id)
            return f"workspace binary file written: {result['path']}"

        elif tool_name == "search_conversation":
            from server.services.session_state import search_conversation
            return search_conversation(db, conversation_id, str(args.get("query", "")))

        elif tool_name == "save_skill":
            from server.services.audit_log import record_audit
            from server.services.learned_skills import SkillWriteError, save_learned_skill
            try:
                saved = save_learned_skill(
                    str(args.get("name", "")), str(args.get("description", "")), args.get("steps") or [],
                    when_to_use=str(args.get("when_to_use", "") or ""),
                    keywords=[str(k) for k in (args.get("keywords") or []) if isinstance(k, (str, int))],
                    tools=[str(t) for t in (args.get("tools") or []) if isinstance(t, str)],
                )
            except SkillWriteError as e:
                return f"failed: {e}"
            record_audit("tool_call", tool=tool_name, args={"name": args.get("name", "")},
                         result=json.dumps(saved), conversation_id=conversation_id)
            verb = "updated" if saved["updated"] else "saved"
            return (f"Skill '{saved['id']}' {verb} (version {saved['version']}). "
                    "It will be used automatically when a matching request comes in.")

        elif tool_name == "search_past_conversations":
            # One search over memories, the journal and earlier conversations, each with where it came from.
            from server.services.memory_manager.recall import recall
            try:
                days = int(args.get("days") or 0) or None
            except (TypeError, ValueError):
                days = None
            return recall(db, str(args.get("query", "")), exclude_conversation_id=conversation_id, days=days)

        elif tool_name == "list_skills":
            from server.services.skill_manager import list_skills
            return json.dumps(list_skills())[:4000]

        elif tool_name == "create_agent_task":
            from server.services.agent_tasks import create_agent_task
            from server.services.audit_log import record_audit
            task = create_agent_task(args.get("description", ""))
            record_audit("tool_call", tool=tool_name, args=args, result=task["id"], conversation_id=conversation_id)
            return f"agent task created: {task['id']}"

        elif tool_name in (
            "get_volume", "set_volume", "mute_audio", "unmute_audio",
            "get_brightness", "set_brightness", "lock_screen",
            "turn_off_display", "sleep_system", "get_clipboard",
            "set_clipboard", "get_system_info",
        ):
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

        elif tool_name.startswith("github_"):
            from server.services import github
            try:
                if tool_name == "github_list_repos":
                    return json.dumps(await github.list_repos())[:4000]
                if tool_name == "github_list_issues":
                    return json.dumps(await github.list_issues(args.get("repo", "")))[:4000]
                if tool_name == "github_create_issue":
                    return json.dumps(await github.create_issue(
                        args.get("repo", ""), args.get("title", ""), args.get("body", ""), args.get("labels"),
                    ))[:4000]
                if tool_name == "github_comment":
                    return json.dumps(await github.comment_on_issue(
                        args.get("repo", ""), int(args.get("number", 0)), args.get("body", ""),
                    ))[:4000]
                if tool_name == "github_list_prs":
                    return json.dumps(await github.list_prs(args.get("repo", "")))[:4000]
                if tool_name == "github_get_pr":
                    return json.dumps(await github.get_pr(args.get("repo", ""), int(args.get("number", 0))))[:4000]
                if tool_name == "github_summarize_user_pr":
                    return json.dumps(await github.summarize_user_pr_update(
                        args.get("repo", ""),
                        args.get("user", ""),
                        args.get("state", "all"),
                    ))[:8000]
                if tool_name == "github_create_pr":
                    return json.dumps(await github.create_pull_request(
                        args.get("repo", ""),
                        args.get("title", ""),
                        args.get("head", ""),
                        args.get("base", "main"),
                        args.get("body", ""),
                        bool(args.get("draft", True)),
                    ))[:4000]
            except Exception as exc:
                return f"GitHub error: {exc}"

        elif tool_name.startswith("slack_"):
            from server.services import slack
            if tool_name == "slack_search_messages":
                return json.dumps(await slack.search_messages(
                    args.get("query", ""),
                    int(args.get("count", 10)),
                ))[:4000]
            if tool_name == "slack_channel_history":
                return json.dumps(await slack.channel_history(
                    args.get("channel_id", ""),
                    float(args.get("oldest", 0) or 0),
                    int(args.get("limit", 20)),
                ))[:4000]

        elif tool_name.startswith("jira_"):
            from server.services import jira
            if tool_name == "jira_search_issues":
                return json.dumps(await jira.search_issues(
                    args.get("jql", ""),
                    int(args.get("max_results", 5)),
                ))[:4000]
            if tool_name == "jira_get_issue":
                return json.dumps(await jira.get_issue(args.get("issue_key", "")))[:4000]

        elif tool_name.startswith("taiga_"):
            from server.services import taiga
            project = str(args.get("project") or "")
            try:
                if tool_name == "taiga_search":
                    out = await taiga.search_items(str(args.get("text", "")), project, int(args.get("max_results", 5) or 5))
                elif tool_name == "taiga_get_item":
                    out = await taiga.get_item(str(args.get("ref", "")), project)
                elif tool_name == "taiga_comment":
                    out = await taiga.add_comment(str(args.get("ref", "")), str(args.get("text", "")), project)
                elif tool_name == "taiga_set_status":
                    out = await taiga.set_status(str(args.get("ref", "")), str(args.get("status", "")), project)
                elif tool_name == "taiga_create_issue":
                    out = await taiga.create_issue(str(args.get("subject", "")), str(args.get("description", "")), project)
                else:
                    out = {"error": "unknown_tool", "message": tool_name}
            except taiga.TaigaError as e:
                out = taiga.error_payload(e)
            return json.dumps(out)[:4000]

        elif tool_name == "enterprise_bugfix_workflow":
            from server.services.enterprise_workflow import run_enterprise_bugfix_workflow
            result = await run_enterprise_bugfix_workflow(args)
            return json.dumps(result.as_dict())[:8000]

        elif tool_name in (
            "code_read_file", "code_write_file", "code_list_files", "code_search", "code_run_shell",
            "code_edit_file", "code_delete_file", "code_rename_file", "code_web_search", "code_web_fetch",
        ):
            from server.services.coding_agent import execute_coding_tool
            from server.services.audit_log import record_audit
            result, needs_confirm = await execute_coding_tool(tool_name, args)
            if needs_confirm:
                record_audit("tool_call", tool=tool_name, args=args, result="confirmation_required", conversation_id=conversation_id)
                return "Needs user confirmation before running shell command."
            record_audit("tool_call", tool=tool_name, args=args, result=result[:200], conversation_id=conversation_id)
            return result[:4000]

        elif tool_name in ("google_workspace", "microsoft_workspace"):
            from server.services.workspace_integrations import google_workspace, microsoft_workspace
            provider_call = google_workspace if tool_name == "google_workspace" else microsoft_workspace
            result = await provider_call(args.get("service", ""), args.get("action", ""), args.get("args", {}))
            return json.dumps(result.as_dict())[:4000]

        else:
            return f"unknown tool {tool_name}"

    except Exception as e:
        from server.services import self_health
        self_health.capture_exception(e, kind="tool", source=tool_name,
                                      context={"tool": tool_name, "arg_names": ", ".join(sorted(map(str, args or {})))})
        return f"error: {e}"

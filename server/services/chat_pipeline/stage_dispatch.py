"""
dispatch stage — Fast-path regex-based command detection.

If a direct command is detected (Spotify, app launch, Gmail, research,
dataset), it is executed immediately and ctx.dispatched is set to True, skipping
the LLM generation stage.
"""
import asyncio
import json
import logging
import re
import sys

from server.config import settings
from server.services.chat_pipeline.app_context import again, own_words, plain_request
from server.services.command_parser import (
    parse_user_launch_request,
    parse_user_spotify_request,
    extract_direct_research_query,
    extract_direct_dataset_query,
)
from server.services.command_parser.clock import answer_clock_question, parse_clock_question
from server.services.command_parser.research import (
    extract_explicit_web_search_query,
    is_factual_lookup,
    is_search_request,
    refers_to_own_content,
)
from server.services.files import build_attachment_context
from server.services.skill_runtime import (
    all_ask_replies,
    choose_skill_with_model,
    pick_search_skill,
    run_search_skill,
    run_web_search,
)
from server.services.tool_runner import execute_tool_call, verify_tool_result
from server.services.chat_pipeline.context import ChatContext

logger = logging.getLogger(__name__)

_GMAIL_INTENT_RE = re.compile(
    r"\bany\s+mail\b"
    r"|\b(check|show|get|list|read|do i have|what('s| are| is))\b.{0,40}\b(email[s]?|mail[s]?|inbox|gmail)\b"
    r"|\b(email[s]?|mail[s]?|inbox|gmail)\b.{0,20}\b(today|unread|new|recent|latest)\b",
    re.IGNORECASE,
)
_GITHUB_INTENT_RE = re.compile(
    r"\b(github|repo|repository|pr|prs|pull request|pull requests|issue|issues|commit|commits|branch|changed files|updated|changed)\b",
    re.IGNORECASE,
)
_OWNER_REPO_RE = re.compile(r"\b([\w.-]+/[\w.-]+)\b")
_PR_NUMBER_RE = re.compile(r"(?:\bpr\b|\bpull request\b|#)\s*#?(\d+)", re.IGNORECASE)
_SPOTIFY_NOW_PLAYING_RE = re.compile(
    r"\b(?:what|which)\b.{0,15}\b(?:song|track|music)\b.{0,15}\bplay\w*\b"
    r"|\bany\s+song\s+play\w*\b"
    r"|\bwhat'?s\s+play\w*\b"
    r"|\bsong\s+play\w*\s+(?:right\s+now|now|currently)\b",
    re.IGNORECASE,
)


async def dispatch_direct_commands(ctx: ChatContext) -> None:
    """
    Detect and handle direct commands that bypass LLM generation.
    Sets ctx.dispatched = True if handled.
    """
    from server.services.conversation import read_only_turn
    if read_only_turn.active.get():
        return                                   # a read-only turn (self-test) never runs a direct command

    # Keyword shortcuts look only at the user's own words, never at context an app appended (camera notes).
    msg = again(plain_request(own_words(ctx.user_message)), getattr(ctx, "history", None) or [])
    # "Actually make it 6" → "Remind me to buy groceries tomorrow at 6 PM": everything below gets the full request.
    if not ctx.attachment_ids and not getattr(ctx, "skill", ""):
        from server.services.chat_pipeline.followups import change_time, set_reminder, write_out
        if not getattr(ctx, "is_business", False) and set_reminder(ctx, msg):
            return
        full = await write_out(msg, getattr(ctx, "history", None) or [])
        if full and change_time(ctx, full, msg):
            return
        if full:
            ctx.user_message = full + ctx.user_message[len(own_words(ctx.user_message)):]
            if getattr(ctx, "messages", None):
                ctx.messages[-1] = {**ctx.messages[-1], "content": ctx.user_message}
            msg = full

    # ── "Pull up the Luna dashboard on the server", "show me the infra hub" → the server's own screen ──
    from server.services.diagnostics import engine_status
    wanted = None if getattr(ctx, "is_business", False) else engine_status.parse(msg)
    if wanted:
        ctx.dispatched = True
        ctx.direct_command_type = f"server_screen:{wanted}"
        ctx.had_tool_call = True
        ctx.tool_succeeded, ctx.full_response = await engine_status.show(wanted, getattr(ctx.conv, "id", None))
        ctx.full_response_parts = [ctx.full_response]
        return

    # ── Research (explicit /research command only) ────────────────────────────
    # Checked first so an explicit command is never captured by a keyword fast
    # path below (e.g. "/research github copilot" → GitHub handler).
    direct_research_query = extract_direct_research_query(msg)
    if direct_research_query:
        ctx.dispatched = True
        ctx.direct_command_type = "research"
        ctx.had_tool_call = True
        # Deep research plans, reads and writes its own cited report, so it isn't re-summarised:
        # another pass would only cost time and risk dropping citations.
        tc = {"tool": "deep_research", "args": {"question": direct_research_query}, "speak": ""}
        result = await execute_tool_call(tc, ctx.db, ctx.conv.id)
        ctx.tool_succeeded = not result.lower().startswith(("error", "failed", "i couldn't find usable sources"))
        ctx.full_response = result
        ctx.full_response_parts = [ctx.full_response]
        return

    history = getattr(ctx, "history", None) or []
    has_files = bool(ctx.attachment_ids)

    # ── "Scan this and …" with a photo (voice-only mode) / "submit it" after a fill ──
    # Before the multi-step check: "scan this then fill the form" is one scan task.
    from server.services.perception import scan_tasks
    conv_id = getattr(ctx.conv, "id", None)
    submit_title = scan_tasks.wants_submit(conv_id, msg)
    if submit_title:
        ctx.dispatched = True
        ctx.direct_command_type = "submit_form"
        ctx.had_tool_call = True
        from server.services.browser import form_filler
        from server.services.access.audit_log import record_audit
        try:
            ctx.full_response = await asyncio.to_thread(form_filler.submit_form, submit_title)
            ctx.tool_succeeded = True
        except form_filler.FormError as e:
            ctx.full_response, ctx.tool_succeeded = e.message, False
        record_audit("submit_form", tool="submit_form", args={"form": submit_title}, result=ctx.full_response[:300],
                     risk="risky", status="ok" if ctx.tool_succeeded else "error", conversation_id=conv_id)
        ctx.full_response_parts = [ctx.full_response]
        return
    if has_files and scan_tasks.is_scan_request(msg):
        data = scan_tasks.image_bytes(ctx.db, ctx.attachment_ids)
        if data:
            outcome = await scan_tasks.handle(ctx.db, conv_id, msg, data)
            if outcome.reply:
                ctx.dispatched = True
                ctx.direct_command_type = "scan"
                ctx.had_tool_call = True
                ctx.full_response = outcome.reply
                ctx.tool_succeeded = True
                ctx.full_response_parts = [ctx.full_response]
                return
            if outcome.rewrite:
                # The photo has done its job (it named the product); carry on as a typed request.
                msg = outcome.rewrite
                ctx.user_message = msg
                if getattr(ctx, "messages", None):
                    ctx.messages[-1] = {**ctx.messages[-1], "content": msg}
                ctx.attachment_ids = []
                has_files = False

    # ── "I'll upload it, then …" — the file isn't here yet ────────────────────
    # Answering now would mean answering about a file that doesn't exist.
    if _UPLOAD_LATER_RE.search(msg) and not has_files:
        ctx.dispatched = True
        ctx.direct_command_type = "await_upload"
        ctx.full_response = wait_for_upload_reply(msg)
        ctx.full_response_parts = [ctx.full_response]
        return

    # ── A pending request completed by this message ───────────────────────────
    # The promised file arriving ("find me" + PDF) or the answer to a skill's
    # clarifying question: the earlier request is what's being asked now.
    request = _carried_request(msg, history, has_files)
    carried = request != msg
    if carried:
        ctx.user_message = request
        if getattr(ctx, "messages", None):
            ctx.messages[-1] = {**ctx.messages[-1], "content": request}

    # ── A skill the user picked from the composer's + menu ────────────────────
    # Their choice beats any guess below. Store prices are answered straight
    # from the listings (the message is the product), so no model can misquote one.
    forced = None
    picked = str(getattr(ctx, "skill", "") or "")
    if picked == "store-prices":
        from server.services.shopping import ShoppingError, compare_store_prices, render_markdown
        ctx.dispatched = True
        ctx.direct_command_type = "skill:store-prices"
        ctx.had_tool_call = True
        from server.services.shopping.barcode import BarcodeError, product_for_query, recent_image
        try:
            # A bare UPC/EAN ("049000028911") is looked up and compared by name.
            product, scanned = await product_for_query(request)
            image = scanned.image if scanned else recent_image(product)   # the scanned product's photo
            ctx.full_response = render_markdown(await compare_store_prices(product), image)
            if scanned:
                ctx.full_response = f"Barcode {scanned.code}: **{scanned.name}**\n\n{ctx.full_response}"
            ctx.tool_succeeded = True
        except (ShoppingError, BarcodeError) as e:
            ctx.full_response = e.message
            ctx.tool_succeeded = False
        ctx.full_response_parts = [ctx.full_response]
        return
    if picked:
        from server.services.skill_runtime.registry import get_search_skill
        forced = get_search_skill(picked)
        if forced is None:
            logger.info("Ignoring unknown skill from the + menu: %r", picked[:64])

    # ── "Open Slack on my PC", "pull up live news on the computer" → done on the PC ──
    # Before the news shortcut: "the latest news on my PC" is for the PC's screen, not this chat.
    if not ctx.is_business and forced is None and not has_files:
        from server.services.system_controls import pc_control

        pc_cmd = pc_control.parse_open(msg)
        if pc_cmd:
            ctx.dispatched = True
            ctx.direct_command_type = f"pc:{pc_cmd['action']}"
            ctx.had_tool_call = True
            ctx.full_response = await asyncio.to_thread(pc_control.run, pc_cmd)
            ctx.tool_succeeded = not ctx.full_response.startswith(("I can't", "I couldn't"))
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── "What's the news?" / "tech news" → headlines straight from the feeds ──
    # Left to the model, this turned into vague summaries of news-site homepages.
    # News *about* something ("news about Tesla", "AI news") is the same widget, searched for that topic.
    # A question about a linked page goes to the agent loop, which reads it
    # (grounding.linked_page) — never to a headlines shortcut or search skill.
    from server.services.agent_loop.grounding import linked_page
    asks_about_page = forced is None and not has_files and linked_page(request) is not None
    if forced is None and not has_files and not asks_about_page:
        from server.apps.news import feed as news_feed
        channel = news_feed.live_request(request)
        if channel:                                 # "live news" → the stream itself, playing in the reply
            from server.apps.deskspace.channels import CHANNELS
            from server.services.hud import widgets
            ctx.dispatched = True
            ctx.direct_command_type = f"live_news:{channel}"
            ctx.had_tool_call = True
            ctx.tool_succeeded = True
            name = CHANNELS[channel][0]
            ctx.full_response = (f"Live news: {name}"
                                 + widgets.marker("live", channel=channel, channels=[{"key": k, "name": v[0]} for k, v in CHANNELS.items()])
                                 + widgets.speak(f"Here's {name}."))
            ctx.full_response_parts = [ctx.full_response]
            return
        topic = news_feed.topic_request(request)
        if topic:                                   # "latest AI news" → the same widget, about that
            ctx.dispatched = True
            ctx.direct_command_type = "news:topic"
            ctx.had_tool_call = True
            stories = await news_feed.get_topic(topic, limit=12)
            ctx.tool_succeeded = bool(stories)
            ctx.full_response = news_feed.render_answer("", stories, category=news_feed.topic_category(topic))
            ctx.full_response_parts = [ctx.full_response]
            return
        news_category = news_feed.news_category_request(request)
        if news_category:
            ctx.dispatched = True
            ctx.direct_command_type = f"news:{news_category}"
            ctx.had_tool_call = True
            stories = await news_feed.get_category(news_category, limit=12)
            ctx.tool_succeeded = bool(stories)
            ctx.full_response = news_feed.render_answer(news_category, stories)
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── A page to read and talk about, beside the chat ("pull up the Wikipedia page on black holes", a link) ──
    if not ctx.is_business and forced is None and not has_files and not ctx.cli and not getattr(ctx, "voice", False):
        from server.services.browser import page_reader
        asked = page_reader.request(request)
        if asked and asked.get("site") == "":            # "I want their official website": of the page on screen
            from server.services.conversation.session_state import page_title
            asked = {"site": name} if (name := page_title(ctx.db, ctx.conv.id)) else None
        if asked:
            from server.services.access.audit_log import record_audit
            ctx.dispatched = True
            ctx.direct_command_type = "open_page"
            ctx.had_tool_call = True
            url = asked.get("url") or ""
            try:
                url = await page_reader.find(asked)
                page = await (page_reader.open_site(url, ctx.conv.id) if page_reader.is_site(asked, url) else page_reader.open_page(url))
                await asyncio.to_thread(page_reader.remember, ctx.db, ctx.conv.id, page)
                ctx.full_response = page_reader.answer(page)
                ctx.tool_succeeded = True
            except page_reader.PageError as e:
                ctx.full_response = f"{e} [Open it yourself]({url})" if url else str(e)
            record_audit("web.open_page", tool="web", args={"url": url}, result=ctx.full_response[:120], risk="low",
                         status="ok" if ctx.tool_succeeded else "error", conversation_id=ctx.conv.id)
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Website in a browser ("open my gmail in chrome", "search OpenAI in it") ──
    # Before app launch: plain chrome.exe stops at Chrome's profile picker. Before
    # web search: "search X on LinkedIn" means LinkedIn's own search, not the web's.
    if not ctx.is_business and forced is None:
        from server.services.browser import browser_open
        from server.apps.news.feed import embed_suggestions
        conv_id = getattr(ctx.conv, "id", None)
        # "any new messages?", "who emailed me?": who wrote, per platform, without opening anything.
        from server.services.channels import messages_brief
        sources = messages_brief.parse_brief_request(msg)
        if sources:
            ctx.dispatched = True
            ctx.direct_command_type = "brief_messages"
            ctx.had_tool_call = True
            briefs = await messages_brief.brief(sources)
            ctx.full_response = messages_brief.describe(briefs)
            ctx.tool_succeeded = any(b.ok for b in briefs)
            ctx.full_response_parts = [ctx.full_response]
            return
        from server.services.channels import messaging
        # "send Arjun hi on WhatsApp": ask for approval straight away (the model sometimes
        # didn't call the tool, or took half a minute to), then send with the on-screen checks.
        wanted = messaging.parse_send_request(msg) or messaging.parse_follow_up_send(conv_id, msg)
        if wanted:
            ctx.dispatched = True
            ctx.direct_command_type = "message_contact"
            ctx.had_tool_call = True
            ctx.full_response = await _send_with_approval(ctx, *wanted)
            ctx.tool_succeeded = ctx.full_response.startswith("Sent")
            ctx.full_response_parts = [ctx.full_response]
            return
        # "open Meera's chat": open that WhatsApp chat (typing nothing into it).
        contact = messaging.parse_open_chat(msg)
        if contact:
            ctx.dispatched = True
            ctx.direct_command_type = "open_chat"
            ctx.had_tool_call = True
            try:
                opened = await asyncio.to_thread(messaging.open_whatsapp_chat, contact)
                ctx.full_response = messaging.describe_open(opened)
                ctx.tool_succeeded = True
            except messaging.MessageError as e:
                ctx.full_response = e.message
                ctx.tool_succeeded = False
            ctx.full_response_parts = [ctx.full_response]
            return
        # "find 10 internship posts on linkedin from the last 20 mins": read the site in the user's browser.
        from server.services.browser import site_reader
        ask = site_reader.parse_read_request(msg)
        if ask and not browser_open.answer_pending(conv_id, msg):
            ctx.dispatched = True
            ctx.direct_command_type = "read_website"
            ctx.had_tool_call = True
            plan = site_reader.plan_read(ask)
            if "error" in plan:
                ctx.full_response = plan["error"]
            else:
                read = await asyncio.to_thread(site_reader.read_site, **plan["read"])
                ctx.full_response = site_reader.describe_read(read, ask)
                ctx.tool_succeeded = not read.error
                key = browser_open.resolve_site(ask["site"])
                if key and not read.error:
                    browser_open.remember_site(conv_id, browser_open.WebRequest(
                        url=read.url, site=ask["site"], title_hint=key, browser="", profile="", key=key, query=ask["query"]))
            ctx.full_response_parts = [ctx.full_response]
            return
        # An answer to "which profile?" ("2", "the games one", a button) reopens the waiting request.
        web = (browser_open.answer_pending(conv_id, msg) or browser_open.parse_site_search(msg, conv_id)
               or browser_open.parse_web_open(msg))
        if web:
            ctx.dispatched = True
            ctx.direct_command_type = "open_website"
            ctx.had_tool_call = True
            result = await asyncio.to_thread(browser_open.open_website, web)
            ctx.full_response = browser_open.describe(result)
            if result.get("question"):
                browser_open.remember_question(conv_id, web, result)
                ctx.full_response = embed_suggestions(ctx.full_response, browser_open.choice_buttons(result))
            elif not result["error"]:
                browser_open.remember_site(conv_id, web, result.get("profile_key"))
            ctx.tool_succeeded = not result["error"]
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Several steps in one request → the agent loop, not a shortcut ─────────
    # A shortcut would answer the first step and silently drop the rest.
    from server.services.agent_loop.routing import is_multi_step
    from server.services.llm.tool_calling import native_tools_supported
    if asks_about_page and native_tools_supported():
        return
    if forced is None and native_tools_supported() and is_multi_step(request):
        return

    # ── Store price comparison → the agent loop's compare_store_prices tool ──
    # The product-search skill would match "cheapest … at Walmart" first, but it
    # recommends products rather than pricing one item store by store.
    from server.services.agent_loop.tool_selection import is_store_price_request
    if forced is None and native_tools_supported() and is_store_price_request(request) and not has_files:
        return

    # ── Calendar, reminders, meetings: instant answers with a widget ──────────
    # "what's on my calendar today", "do I have anything tomorrow", "what are my reminders",
    # "start a meeting", "notes from my last meeting". Google Calendar is read-only here.
    if not ctx.is_business and not has_files:
        from server.services.hud import widgets as _widgets

        widget_reply, widget_kind = None, ""
        try:
            widget_reply = _widgets.meeting_answer(msg)
            widget_kind = "meeting"
            if not widget_reply:
                widget_reply, widget_kind = _widgets.reminders_answer(ctx.db, msg), "reminders"
            if not widget_reply:
                widget_reply, widget_kind = await _widgets.agenda_answer(ctx.db, msg), "agenda"
        except Exception as e:          # noqa: BLE001 — the model can still answer
            logger.warning("Widget fast path failed: %s", e)
            widget_reply = None
        if widget_reply:
            ctx.dispatched = True
            ctx.direct_command_type = widget_kind
            ctx.tool_succeeded = True
            ctx.full_response = widget_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Travel: "where am I", "how long to the airport by bike", "coffee near me", "when should I leave" ──
    # Before the lookup skills: "coffee near me" is a map question (real places, real distances), not a web search.
    if not ctx.is_business:
        from server.services.location import geo
        from server.services.hud import widgets as _widgets

        try:
            geo_out = await asyncio.to_thread(geo.ask, msg)
        except Exception as e:          # noqa: BLE001 — httpx errors from the map services
            logger.warning("Map lookup failed: %s", e)
            geo_out = {"say": "The map service isn't answering right now — try again in a moment."}
        geo_reply = None
        if geo_out:
            geo_reply = geo_out.get("say") or ""
            if geo_out.get("map"):
                m = dict(geo_out["map"])
                route = m.get("route") or []
                if len(route) > 160:                       # keep the widget payload small
                    step = len(route) / 160
                    m["route"] = [route[int(i * step)] for i in range(160)] + [route[-1]]
                m.pop("summary", None)
                geo_reply += _widgets.marker("map", say=geo_out.get("say") or "", map=m, links=geo_out.get("links"))
        if geo_reply:
            ctx.dispatched = True
            ctx.direct_command_type = "travel"
            ctx.tool_succeeded = True
            ctx.full_response = geo_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Lookups: a matching skill (server/skills/*) or a grounded web search ─────────
    # Answering these from the model alone produced invented results and URLs.
    # Explicit search phrasing may use any skill; otherwise only "strong"
    # skills (whose intent alone implies a lookup) route here, and not when the
    # message is about the user's own file or data.
    explicit = forced is not None or (is_search_request(request) and not _GMAIL_INTENT_RE.search(request))
    about_own_content = refers_to_own_content(request) or (has_files and not carried)
    skill = forced or (pick_search_skill(request, strong_only=not explicit) if (explicit or not about_own_content) else None)
    # "Who won the 2015 Maine pumpkin weigh-off?" is searched even unasked: from
    # memory alone the model invents names and dates, or offers to look it up.
    lookup = forced is None and not explicit and not about_own_content and is_factual_lookup(request)
    # "What's the news today?" has no topic to search for: today's headlines
    # come from the news feeds (daily_news in the agent loop). News *about*
    # something still goes to the news-search skill.
    from server.services.agent_loop.grounding import is_general_news
    if forced is None and skill is not None and skill.id == "news-search" and is_general_news(request) and native_tools_supported():
        return
    # "Remind me to buy groceries at 5" is a reminder, not shopping. Searched, it came back as "I've set a reminder"
    # with nothing saved.
    from server.services.command_parser.schedule import ADD_REQUEST_RE
    if forced is None and len(request) <= 300 and ADD_REQUEST_RE.search(request):
        explicit, skill, lookup = False, None, False
    if explicit and skill is None:
        # No skill's patterns matched ("find me good ramen"): let the model pick
        # from the skills' descriptions before falling back to a plain search.
        skill = await choose_skill_with_model(request, history)
    if explicit or skill or lookup:
        ctx.dispatched = True
        context, documents = await _search_answer_context(ctx, history, request)
        if skill:
            run = await run_search_skill(skill, request, history, documents=documents, context=context)
        else:
            run = await run_web_search(request, history, context=context,
                                       candidate=extract_explicit_web_search_query(request))
        ctx.direct_command_type = f"skill:{run.skill_id}"
        ctx.had_tool_call = not run.asked
        ctx.tool_succeeded = bool(run.results_text) and not run.results_text.startswith("No ")
        ctx.full_response = run.answer
        ctx.full_response_parts = [ctx.full_response]
        return

    # A message with files is about the files: "what's the date?" on a contract
    # means the contract's date, not today's. Only the explicit commands above
    # (/research, "web search …") still apply.
    if ctx.attachment_ids:
        return

    # ── Date / time ───────────────────────────────────────────────────────────
    # Answered from the local clock: the model otherwise tends to web-search
    # "what day is it" and trust whatever a random page says.
    clock_query = parse_clock_question(msg)
    if clock_query:
        ctx.dispatched = True
        ctx.direct_command_type = "clock"
        ctx.full_response = answer_clock_question(clock_query)
        ctx.full_response_parts = [ctx.full_response]
        return

    # ── Sleep timer for music ("turn it off in an hour if I'm sleeping") ───────
    if not ctx.is_business:
        from server.services.media import media_timers

        timer_cmd = media_timers.parse_command(msg)
        if timer_cmd:
            ctx.dispatched = True
            ctx.direct_command_type = "media_timer"
            ctx.tool_succeeded = True
            if timer_cmd["action"] == "cancel":
                n = media_timers.timers.cancel_all()
                ctx.full_response = "Sleep timer cancelled." if n else "There's no sleep timer running."
            else:
                timer = media_timers.timers.add(timer_cmd["mode"], timer_cmd["delay"], timer_cmd["require_sleep"])
                media_timers.ensure_running()
                ctx.full_response = f"Okay. {timer.describe()}"
                if timer.require_sleep:
                    _, _, watching = media_timers._body()
                    if not watching:
                        ctx.full_response += " Keep the camera on in Visual intelligence so I can tell when you're asleep."
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── "What did I do today?": from the day's record (the model alone invented appointments) ──
    if not ctx.is_business:
        from server.services.activity import day_log

        day_reply = await asyncio.to_thread(day_log.fast_answer, msg)
        if day_reply:
            ctx.dispatched = True
            ctx.direct_command_type = "my_day"
            ctx.tool_succeeded = True
            ctx.full_response = day_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Room questions the camera's memory answers exactly ("where are my keys?") ──
    if not ctx.is_business:
        from server.services.perception import room_answers

        room_reply = await asyncio.to_thread(room_answers.fast_answer, msg)
        if room_reply:
            ctx.dispatched = True
            ctx.direct_command_type = "room_memory"
            ctx.tool_succeeded = True
            ctx.full_response = room_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Screens: "put Chrome on the left monitor", "live news on the TV", "turn off the screens" ──
    if not ctx.is_business:
        from server.services.system_controls import pc_control

        screen_cmd = pc_control.parse(msg)
        if screen_cmd:
            ctx.dispatched = True
            ctx.direct_command_type = "pc_screens"
            ctx.full_response = await asyncio.to_thread(pc_control.run, screen_cmd)
            ctx.tool_succeeded = not ctx.full_response.startswith(("I couldn't", "I can't"))
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Stepping away inside the home ("I'm going to take a bath") and the music offer's "yes" ──
    if not ctx.is_business:
        from server.services.away import plans as away_plans

        away_reply = await asyncio.to_thread(away_plans.fast_answer, msg)
        if away_reply:
            ctx.dispatched = True
            ctx.direct_command_type = "away_plan"
            ctx.tool_succeeded = True
            ctx.full_response = away_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Weather right now: live, no model ("what's the weather", "is it cold outside") ──
    if not ctx.is_business:
        from server.services.dashboard import weather as _weather

        try:
            weather_reply = await _weather.fast_answer(msg)
        except Exception as e:          # noqa: BLE001 — the model can still answer (or say it can't)
            logger.warning("Weather fast path failed: %s", e)
            weather_reply = None
        if weather_reply:
            ctx.dispatched = True
            ctx.direct_command_type = "weather"
            ctx.tool_succeeded = True
            ctx.full_response = weather_reply
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Spotify ───────────────────────────────────────────────────────────────
    if not ctx.is_business:
        from server.plugins.spotify.client import spotify_service
        spotify_track = None if ctx.cli else spotify_service.get_current()
        direct_spotify_cmd = parse_user_spotify_request(msg, spotify_track)
        if not direct_spotify_cmd:
            # "The song is called Jujubi", right after the wrong one started, is a request to play it.
            from server.services.media.music_names import name_given
            given = name_given(msg)
            direct_spotify_cmd = {"action": "play", "query": given} if given else None
        if direct_spotify_cmd and direct_spotify_cmd.get("query"):
            # "my favourite song" and "that" are not titles: find out which song is meant first.
            from server.services.media import music_taste
            pick = music_taste.resolve(direct_spotify_cmd["query"], ctx.db, history)
            if pick and pick.query:
                direct_spotify_cmd = {**direct_spotify_cmd, "query": pick.query, "named": pick.query}
            elif pick and pick.why == "context":
                direct_spotify_cmd = None           # not a song anyone just named: the model reads the conversation
            elif pick:
                ctx.dispatched = True
                ctx.direct_command_type = "spotify"
                ctx.full_response = music_taste.unknown_reply(pick)
                ctx.full_response_parts = [ctx.full_response]
                return

        if direct_spotify_cmd:
            ctx.dispatched = True
            ctx.direct_command_type = "spotify"
            ctx.full_response = await _handle_spotify(direct_spotify_cmd, ctx)
            if spotify_service.is_connected and direct_spotify_cmd.get("action") != "queue":
                from server.services.hud.widgets import marker as _marker
                ctx.full_response += _marker("music")
            ctx.full_response_parts = [ctx.full_response]
            return

        if bool(_SPOTIFY_NOW_PLAYING_RE.search(msg)):
            ctx.dispatched = True
            ctx.direct_command_type = "spotify"
            # spotify_track above is skipped in CLI mode — fetch for real here
            # since the user is directly asking, not just implicitly checking.
            now_playing = spotify_track if spotify_track is not None else spotify_service.get_current()
            if now_playing:
                state = "Playing" if now_playing.get("is_playing") else "Paused"
                ctx.full_response = f'{state}: "{now_playing["title"]}" by {now_playing["artist"]}.'
            elif spotify_service.is_connected:
                ctx.full_response = "Nothing's playing on Spotify right now."
            else:
                ctx.full_response = "Spotify isn't connected yet."
            if spotify_service.is_connected:
                from server.services.hud.widgets import marker as _marker
                ctx.full_response += _marker("music")
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── App Launch ────────────────────────────────────────────────────────────
    if not ctx.is_business:
        direct_launch_app = parse_user_launch_request(msg)
        if direct_launch_app and sys.platform != "win32":
            # Luna's server runs in Docker: it has no apps of its own to open. "Open Slack" means the PC.
            from server.services.system_controls import pc_control

            pc_cmd = pc_control.parse_open(msg, pc_only=True)
            if pc_cmd:
                ctx.dispatched = True
                ctx.direct_command_type = f"pc:{pc_cmd['action']}"
                ctx.had_tool_call = True
                ctx.full_response = await asyncio.to_thread(pc_control.run, pc_cmd)
                ctx.tool_succeeded = not ctx.full_response.startswith(("I can't", "I couldn't"))
                ctx.full_response_parts = [ctx.full_response]
                return
        if direct_launch_app:
            ctx.dispatched = True
            ctx.direct_command_type = "launch"
            from server.services.app_launcher import find_app, launch_app
            from server.services.tool_runner.verification import verify_app_window
            success, launch_message = launch_app(direct_launch_app)
            if success:
                # Say it's open only once its window shows up.
                _found, target = find_app(direct_launch_app)
                evidence = await asyncio.to_thread(verify_app_window, direct_launch_app, target)
                ctx.full_response = (f"Opened {direct_launch_app}. Checked: “{evidence.window['title']}” is open."
                                     if evidence.verified else
                                     f"Started {direct_launch_app}, but no window has appeared yet. It may still be loading.")
            else:
                ctx.full_response = launch_message
            ctx.tool_succeeded = success
            ctx.full_response_parts = [ctx.full_response]
            return

    # ── Gmail ─────────────────────────────────────────────────────────────────
    if bool(_GMAIL_INTENT_RE.search(msg)):
        ctx.dispatched = True
        ctx.direct_command_type = "gmail"
        ctx.had_tool_call = True
        await _handle_gmail(ctx)
        return

    # ── GitHub ────────────────────────────────────────────────────────────────
    if bool(_GITHUB_INTENT_RE.search(msg)) and _looks_like_github_question(msg):
        ctx.dispatched = True
        ctx.direct_command_type = "github"
        ctx.had_tool_call = True
        await _handle_github(ctx)
        return

    # ── Dataset ───────────────────────────────────────────────────────────────
    direct_dataset_query = extract_direct_dataset_query(msg)
    if direct_dataset_query:
        ctx.dispatched = True
        ctx.direct_command_type = "dataset"
        ctx.had_tool_call = True
        tc = {"tool": "dataset_search", "args": {"query": direct_dataset_query}, "speak": ""}
        result = await execute_tool_call(tc, ctx.db, ctx.conv.id)
        ctx.tool_succeeded = "fail" not in result and "error" not in result
        ctx.full_response = await verify_tool_result("dataset_search", {"query": direct_dataset_query}, result, msg)
        ctx.full_response_parts = [ctx.full_response]
        return


WAIT_PREFIX = "Sounds good — attach"
_UPLOAD_LATER_RE = re.compile(
    r"\b(?:i'?ll|i\s+will|let\s+me|gonna|going\s+to|about\s+to|i'?m\s+going\s+to)\s+"
    r"(?:upload|attach|send|share|drop|add)\b|\buploading\b",
    re.IGNORECASE,
)
_FILE_NOUN_RE = re.compile(
    r"\b(resume|cv|cover\s+letter|contract|document|doc|file|pdf|paper|report|screenshot|image|photo|picture|"
    r"spreadsheet|sheet|slides?|deck|code|logs?|notes|essay|invoice|statement)\b",
    re.IGNORECASE,
)
# A new instruction of its own ("summarize this" with the file) is not the
# completion of an earlier request.
_OWN_REQUEST_RE = re.compile(
    r"\b(?:summari[sz]e|summary|review|rate|score|explain|translate|proofread|rewrite|improve|fix|"
    r"what\s+(?:is|does|are)|how\s+(?:do|does|can))\b",
    re.IGNORECASE,
)


async def _send_with_approval(ctx: ChatContext, to: str, text: str) -> str:
    """Ask the user to approve the exact WhatsApp message, then send it (message_contact)."""
    from server.services.chat_pipeline.stage_tools import _wait_for_confirmation
    from server.services.access.permission_manager import permission_manager

    args = {"to": to, "text": text, "app": "whatsapp"}
    decision, message, confirm_id = permission_manager.check("message_contact", args)
    if decision == "block":
        return message or "Sending messages is turned off."
    if decision == "confirm":
        ctx.emit_sse({"type": "confirmation_required", "confirm_id": confirm_id, "message": message,
                      "tool": "message_contact", "args": args})
        approved = await _wait_for_confirmation(confirm_id, timeout_seconds=settings.agent_confirm_timeout_s)
        ctx.emit_sse({"type": "confirmation_resolved", "confirm_id": confirm_id, "approved": approved})
        if not approved:
            return f"Okay, I didn't send anything to {to}."
    result = await execute_tool_call({"tool": "message_contact", "args": args}, ctx.db, ctx.conv.id)
    if result.startswith("failed: "):
        return result[len("failed: "):].split(" Tell the user exactly this")[0]
    return result


def wait_for_upload_reply(msg: str) -> str:
    noun = _FILE_NOUN_RE.search(msg)
    what = f"your {noun.group(1).lower()}" if noun else "it"
    return f"{WAIT_PREFIX} {what} (📎 or drag it into the chat) and I'll take it from there."


def _carried_request(msg: str, history: list[dict], has_files: bool) -> str:
    """Merge the user's pending request into the message that completes it:
    the promised file arriving, or the answer to a skill's clarifying
    question. Anything else stands on its own."""
    previous_user = next((m["content"] for m in reversed(history) if m.get("role") == "user"), "")
    previous_reply = next((m["content"] for m in reversed(history) if m.get("role") == "assistant"), "")
    if not previous_user or _OWN_REQUEST_RE.search(msg):
        return msg
    waiting = previous_reply.startswith(WAIT_PREFIX) or previous_reply in all_ask_replies()
    promised_file = has_files and bool(_UPLOAD_LATER_RE.search(previous_user))
    if (waiting or promised_file) and len(msg.split()) <= 12:
        return f"{previous_user} {msg}"
    return msg


async def _search_answer_context(ctx: ChatContext, history: list[dict] | None, query: str) -> tuple[str, str]:
    """(context, documents): recent turns + attached documents, so "rate each
    for my chances" or "links for these" uses what the user actually shared."""
    parts = []
    turns = [m for m in (history or []) if m.get("content")][-6:]
    if turns:
        lines = []
        for m in turns:
            text = re.sub(r"\n\s*References:[\s\S]*$", "", m["content"], flags=re.IGNORECASE)
            text = " ".join(text.split())
            lines.append(f"{'User' if m['role'] == 'user' else 'Luna'}: {text[:600]}")
        parts.append("Recent conversation:\n" + "\n".join(lines))
    try:
        documents = await build_attachment_context(ctx.db, ctx.conv.id, query)
    except Exception as e:
        logger.warning("Attachment context for search answer failed: %s", e)
        documents = ""
    documents = documents.split("</documents>")[0] + "</documents>" if documents else ""
    if documents:
        parts.append(documents)
    return "\n\n".join(parts), documents


async def _handle_spotify(cmd: dict, ctx: ChatContext) -> str:
    """Execute a Spotify command and return the response text."""
    from server.plugins.spotify.client import spotify_service

    action = cmd["action"]
    if action == "play":
        where = cmd.get("device")
        ok = spotify_service.play(cmd.get("query"), on=where) if where else spotify_service.play(cmd.get("query"))
        if ok:
            ctx.tool_succeeded = True
            on = spotify_service.started if cmd.get("query") else None
            there = f" on {spotify_service.played_on}" if where and spotify_service.played_on else ""
            return f'Playing "{on["title"]}" by {on["artist"]}{there}.' if on else f"Playing{there}."
        elif spotify_service.needs_auth:
            import webbrowser
            auth_url = spotify_service.get_auth_url()
            if auth_url:
                webbrowser.open(auth_url)
            return "Spotify needs to be connected first. I opened the authorization page in your browser."
        elif not spotify_service._ready:
            return "Spotify isn't configured. Add spotify_client_id and spotify_client_secret to your .env file."
        elif where:
            return f"I couldn't play that on your {where}. Open Spotify on it, then ask again."
        else:
            return "Spotify is configured, but playback is not available. Open Spotify on a device, then try again."
    elif action == "album":
        album = await asyncio.to_thread(spotify_service.play_album, cmd["query"])
        ctx.tool_succeeded = bool(album)
        if album:
            return f'Playing the album "{album["title"]}" by {album["artist"]}.'
        return "I couldn't play that album. Open Spotify on a device, or tell me its name again."
    elif action == "queue":
        ok = spotify_service.queue(cmd.get("query") or "")
        ctx.tool_succeeded = ok
        if ok:
            return f"Queued {cmd['named']}." if cmd.get("named") else "Queued."
        return "I couldn't queue that."
    elif action == "pause":
        ok = spotify_service.pause()
        ctx.tool_succeeded = ok
        return "Paused." if ok else "I couldn't pause Spotify."
    elif action == "next":
        ok = spotify_service.next_track()
        ctx.tool_succeeded = ok
        return "Skipping." if ok else "I couldn't skip tracks."
    elif action == "prev":
        ok = spotify_service.prev_track()
        ctx.tool_succeeded = ok
        return "Going back." if ok else "I couldn't go back."
    elif action == "transfer":
        from server.services.access.audit_log import record_audit

        result = await asyncio.to_thread(spotify_service.transfer, cmd.get("device") or "")
        ctx.tool_succeeded = result["ok"]
        record_audit("spotify.transfer_playback", tool="spotify", args={"to": cmd.get("device")},
                     result=result.get("device") or result.get("error"), risk="low",
                     status="ok" if result["ok"] else "error", conversation_id=ctx.conv.id)
        if result["ok"]:
            return f"It's already on {result['device']}." if result.get("already") else f"Moved to {result['device']}."
        if result["error"] == "no_device":
            return (f"I can't see your {cmd.get('device')} in Spotify. Open Spotify on it, then ask again.")
        if result["error"] == "not_connected":
            return "Spotify isn't connected."
        if result["error"] == "not_confirmed":
            return f"I asked Spotify to move it to {result['device']}, but it hasn't switched yet."
        return "Spotify didn't take the switch. Try again in a moment."
    return "I couldn't handle that Spotify command."


async def _handle_gmail(ctx: ChatContext) -> None:
    """Fetch Gmail and build a widget command."""
    _q = "is:unread" if re.search(r"\bunread\b", ctx.user_message, re.IGNORECASE) else ""
    tc = {
        "tool": "google_workspace",
        "args": {"service": "gmail", "action": "search_messages", "args": {"q": _q, "maxResults": 5}},
        "speak": "",
    }
    result = await execute_tool_call(tc, ctx.db, ctx.conv.id)
    ctx.tool_succeeded = "fail" not in result and "error" not in result

    try:
        _res = json.loads(result)
        _msgs = _res.get("data", {}).get("messages", [])
        if _msgs:
            ctx.gmail_widget_cmd = {
                "type": "widget",
                "kind": "emails",
                "title": "Your Emails",
                "body": json.dumps([{
                    "from": m.get("from", ""),
                    "subject": m.get("subject", "(no subject)"),
                    "date": m.get("date", ""),
                    "snippet": m.get("snippet", ""),
                } for m in _msgs]),
            }
            ctx.full_response = (
                f"Here {'are' if len(_msgs) != 1 else 'is'} "
                f"{len(_msgs)} email{'s' if len(_msgs) != 1 else ''} — opening in the panel."
            )
        else:
            ctx.full_response = "No emails found in your inbox."
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        logger.warning("Gmail response parsing failed: %s", e)
        ctx.full_response = "Couldn't fetch your emails right now."
    ctx.full_response_parts = [ctx.full_response]


def _looks_like_github_question(msg: str) -> bool:
    low = msg.lower()
    return (
        "github" in low
        or "repo" in low
        or "repository" in low
        or "pull request" in low
        or re.search(r"\bprs?\b", low) is not None
        or (("issue" in low or "commit" in low or "changed files" in low) and ("my" in low or _OWNER_REPO_RE.search(msg)))
        or (("updated" in low or "changed" in low) and re.search(r"\b(his|her|their|user|author|by)\b", low))
    )


def _extract_repo(msg: str) -> str:
    match = _OWNER_REPO_RE.search(msg)
    return match.group(1) if match else ""


def _extract_pr_author(msg: str) -> str:
    patterns = [
        r"\buser\s+@?([\w.-]+)\b",
        r"\bauthor\s+@?([\w.-]+)\b",
        r"\bby\s+@?([\w.-]+)\b",
        r"\bwhat\s+did\s+@?([\w.-]+)\s+(?:update|change)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, msg, re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


async def _handle_github(ctx: ChatContext) -> None:
    msg = own_words(ctx.user_message)
    low = msg.lower()
    repo = _extract_repo(msg)
    author = _extract_pr_author(msg)
    pr_number_match = _PR_NUMBER_RE.search(msg)

    if author and ("pr" in low or "pull request" in low or "updated" in low or "changed" in low):
        tc = {"tool": "github_summarize_user_pr", "args": {"repo": repo, "user": author, "state": "all"}, "speak": ""}
    elif pr_number_match:
        tc = {"tool": "github_get_pr", "args": {"repo": repo, "number": int(pr_number_match.group(1))}, "speak": ""}
    elif "issue" in low:
        tc = {"tool": "github_list_issues", "args": {"repo": repo}, "speak": ""}
    elif "repo" in low and not ("pr" in low or "pull request" in low):
        tc = {"tool": "github_list_repos", "args": {}, "speak": ""}
    else:
        tc = {"tool": "github_list_prs", "args": {"repo": repo}, "speak": ""}

    result = await execute_tool_call(tc, ctx.db, ctx.conv.id)
    ctx.tool_succeeded = "fail" not in result and "error" not in result
    ctx.full_response = await verify_tool_result(tc["tool"], tc["args"], result, msg)
    ctx.full_response_parts = [ctx.full_response]

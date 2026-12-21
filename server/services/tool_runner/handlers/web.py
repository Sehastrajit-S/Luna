"""Tool handlers for web."""

import asyncio
import json
import os

from server.services.tool_runner.call import ToolCall


async def open_website(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.browser.browser_open import describe, open_website, remember_question, request_for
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


async def luna_browser(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.browser.luna_browser import BrowserError, run_tool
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


async def read_website(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.browser.site_reader import plan_read, read_site
    plan = plan_read(args)
    if "error" in plan:
        return f"failed: {plan['error']}"
    read = await asyncio.to_thread(read_site, **plan["read"])
    data = read.as_tool_result(plan.get("limit"), plan.get("max_age"))
    record_audit("tool_call", tool=tool_name, args=args,
                 result=f"{len(read.posts)} posts, {read.screens} screens, {read.stopped_because or read.error}"[:300],
                 status="error" if read.error else "ok", conversation_id=conversation_id)
    return json.dumps(data, ensure_ascii=False)[:9000]


async def browse_url(call: ToolCall) -> str | None:
    args = call.args
    url = args.get("url", "")
    if url.startswith("http"):
        os.startfile(url)
    return f"opened {url}"


async def web_search(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.web_tools import web_search
    return await web_search(args.get("query", ""))


async def web_research(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.web_tools import web_research
    return await web_research(args.get("query", ""))


async def deep_research(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.deep_research import deep_research
    rounds = max(1, min(3, int(args.get("rounds") or 2)))
    return await deep_research(str(args.get("question") or args.get("query") or ""), rounds=rounds)


async def dataset_search(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.web_tools import dataset_search
    return await dataset_search(args.get("query", ""))


async def web_fetch(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.web_tools import web_fetch
    return await web_fetch(args.get("url", ""))


async def web_download_file(call: ToolCall) -> str | None:
    args = call.args
    from server.services.research.web_tools import web_download_file
    result = await web_download_file(args.get("url", ""), args.get("path", ""))
    return json.dumps(result)[:4000]


async def browser_open(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.browser.browser_automation import browser_open
    result = browser_open(args.get("url", ""))
    record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result)[:500], conversation_id=conversation_id)
    return f"opened {result.get('url')}"


async def browser_read(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.browser.browser_automation import browser_read
    result = await browser_read(args.get("url", ""))
    record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result)[:500], conversation_id=conversation_id)
    return json.dumps(result)[:4000]


TOOLS = {
    "open_website": open_website,
    "read_website": read_website,
    "browse_url": browse_url,
    "web_search": web_search,
    "web_research": web_research,
    "deep_research": deep_research,
    "dataset_search": dataset_search,
    "web_fetch": web_fetch,
    "web_download_file": web_download_file,
    "browser_open": browser_open,
    "browser_read": browser_read,
}


PREFIXES = {
    "luna_browser_": luna_browser,
}

"""Tool handlers for productivity."""

import asyncio
import json

from server.services import ledger_tools

from server.services.tool_runner.call import ToolCall


async def calculate(call: ToolCall) -> str | None:
    args = call.args
    from server.services.tool_runner.calculator import calculate
    return calculate(str(args.get("expression", "")))


async def schedule_item(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    db = call.db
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


async def use_skill(call: ToolCall) -> str | None:
    args = call.args
    # Generic: runs whichever server/skills/<id> is named (or best matches).
    from server.services.skill_runtime import get_search_skill, pick_search_skill, run_search_skill, run_web_search
    request = str(args.get("request") or args.get("query") or "")
    skill = get_search_skill(str(args.get("skill", ""))) or pick_search_skill(request)
    run = await (run_search_skill(skill, request) if skill else run_web_search(request))
    return run.answer


async def work_briefing(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    from server.services.work_integrations.work_briefing import work_briefing
    sources = args.get("sources") or None
    if isinstance(sources, str):
        sources = [s.strip() for s in sources.split(",") if s.strip()]
    # People name one or two tools ("anything on GitHub?"). A longer list is the model guessing
    # which tools exist, and it leaves out connected ones, so give the whole briefing instead.
    if sources and len(sources) >= 3:
        sources = None
    return await work_briefing(db, sources, int(args.get("hours") or 24))


async def analyze_data(call: ToolCall) -> str | None:
    args = call.args
    db = call.db
    conversation_id = call.conversation_id
    from server.services.research.data_analysis import analyze_data
    return await analyze_data(db, conversation_id, args)


async def save_skill(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.skill_runtime.learned_skills import SkillWriteError, save_learned_skill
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


async def list_skills(_call: ToolCall) -> str | None:
    from server.services.skill_runtime.skill_manager import list_skills
    return json.dumps(list_skills())[:4000]


async def create_agent_task(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.agents.agent_tasks import create_agent_task
    from server.services.access.audit_log import record_audit
    task = create_agent_task(args.get("description", ""))
    record_audit("tool_call", tool=tool_name, args=args, result=task["id"], conversation_id=conversation_id)
    return f"agent task created: {task['id']}"


async def run_ledger_tool(call: ToolCall) -> str:
    return await asyncio.to_thread(ledger_tools.run, call.tool_name, call.args, call.db)


TOOLS = {
    **dict.fromkeys((*ledger_tools.WRITE_TOOLS, *ledger_tools.READ_TOOLS), run_ledger_tool),
    "calculate": calculate,
    "create_task": schedule_item,
    "create_event": schedule_item,
    "use_skill": use_skill,
    "work_briefing": work_briefing,
    "analyze_data": analyze_data,
    "save_skill": save_skill,
    "list_skills": list_skills,
    "create_agent_task": create_agent_task,
}

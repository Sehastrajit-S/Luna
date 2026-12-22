"""Tool handlers for workspace."""

import asyncio
import json

from server.services.tool_runner.call import ToolCall


def _read_project_file(args: dict) -> str:
    """A project file for the model, or a clear reason it couldn't be read."""
    from server.services.workspaces.projects import ProjectError, read_project_file
    try:
        found = read_project_file(args.get("file") or args.get("path") or "", args.get("project") or None)
    except ProjectError as e:
        return f"failed: {e.message}"
    except OSError as e:
        return f"failed: couldn't read it ({e.strerror or e})."
    note = " (first 20,000 characters)" if found["truncated"] else ""
    return f"File {found['path']} in project {found['project']}{note}:\n\n{found['content'][:6000]}"


async def workspace_read(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.workspace import read_workspace_file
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


async def project_read_file(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    result = _read_project_file(args)
    record_audit("tool_call", tool=tool_name, args=args, result=result[:200], conversation_id=conversation_id)
    return result


async def claude_code(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.projects import ProjectError, open_claude_code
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


async def check_claude_code(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.projects import ProjectError, check_claude_code
    try:
        status = await asyncio.to_thread(check_claude_code, args.get("project") or None)
    except ProjectError as e:
        return f"failed: {e.message}"
    evidence = status["evidence"]
    record_audit("tool_call", tool=tool_name, args=args, result=evidence.summary()[:300], conversation_id=conversation_id)
    if not status["running"]:
        return f"No Claude Code session is running in {status['project']} ({status['path']}). It finished or was closed."
    return f"Claude Code is running in {status['project']}. {evidence.summary()}"


async def workspace_read_base64(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.workspace import read_workspace_file_base64
    result = read_workspace_file_base64(args.get("path", ""))
    record_audit("tool_call", tool=tool_name, args=args, result=f"{result['size']} bytes", conversation_id=conversation_id)
    return json.dumps(result)[:4000]


async def workspace_write(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.workspace import write_workspace_file
    result = write_workspace_file(args.get("path", ""), args.get("content", ""))
    record_audit("tool_call", tool=tool_name, args=args, result=json.dumps(result), conversation_id=conversation_id)
    return f"workspace file written: {result['path']}"


async def workspace_write_base64(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.workspaces.workspace import write_workspace_file_base64
    result = write_workspace_file_base64(args.get("path", ""), args.get("content_base64", ""))
    record_audit("tool_call", tool=tool_name, args={"path": args.get("path", "")}, result=json.dumps(result), conversation_id=conversation_id)
    return f"workspace binary file written: {result['path']}"


async def coding_action(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.coding.coding_agent import execute_coding_tool
    from server.services.access.audit_log import record_audit
    result, needs_confirm = await execute_coding_tool(tool_name, args)
    if needs_confirm:
        record_audit("tool_call", tool=tool_name, args=args, result="confirmation_required", conversation_id=conversation_id)
        return "Needs user confirmation before running shell command."
    record_audit("tool_call", tool=tool_name, args=args, result=result[:200], conversation_id=conversation_id)
    return result[:4000]


TOOLS = {
    "workspace_read": workspace_read,
    "project_read_file": project_read_file,
    "claude_code": claude_code,
    "check_claude_code": check_claude_code,
    "workspace_read_base64": workspace_read_base64,
    "workspace_write": workspace_write,
    "workspace_write_base64": workspace_write_base64,
    "code_read_file": coding_action,
    "code_write_file": coding_action,
    "code_list_files": coding_action,
    "code_search": coding_action,
    "code_run_shell": coding_action,
    "code_edit_file": coding_action,
    "code_delete_file": coding_action,
    "code_rename_file": coding_action,
    "code_web_search": coding_action,
    "code_web_fetch": coding_action,
}

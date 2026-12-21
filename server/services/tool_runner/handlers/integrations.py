"""Tool handlers for integrations."""

import asyncio
import json

from server.services.tool_runner.call import ToolCall


async def message_contact(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.channels.messaging import MessageError, describe as describe_send, send_whatsapp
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
    from server.services.channels.messaging import remember_contact
    remember_contact(conversation_id, args.get("to", ""))   # "send him …" next means this person
    return describe_send(sent)


async def open_chat(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.channels.messaging import MessageError, describe_open, open_whatsapp_chat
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


async def brief_messages(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    conversation_id = call.conversation_id
    from server.services.access.audit_log import record_audit
    from server.services.channels import messages_brief
    wanted = [s for s in (args.get("sources") or []) if s in ("whatsapp", "gmail", "outlook")]
    briefs = await messages_brief.brief(wanted or ["whatsapp", "gmail", "outlook"])
    text = messages_brief.describe(briefs)
    record_audit("tool_call", tool=tool_name, args=args,
                 result="; ".join(f"{b.source}: {'ok' if b.ok else b.note[:60]} ({len(b.items)})" for b in briefs),
                 conversation_id=conversation_id)
    return text


async def github(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.plugins.github import client as github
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


async def slack(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services.work_integrations import slack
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


async def jira(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services.work_integrations import jira
    if tool_name == "jira_search_issues":
        return json.dumps(await jira.search_issues(
            args.get("jql", ""),
            int(args.get("max_results", 5)),
        ))[:4000]
    if tool_name == "jira_get_issue":
        return json.dumps(await jira.get_issue(args.get("issue_key", "")))[:4000]


async def taiga(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services.work_integrations import taiga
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


async def enterprise_bugfix_workflow(call: ToolCall) -> str | None:
    args = call.args
    from server.services.work_integrations.enterprise_workflow import run_enterprise_bugfix_workflow
    result = await run_enterprise_bugfix_workflow(args)
    return json.dumps(result.as_dict())[:8000]


async def workspace_integration(call: ToolCall) -> str | None:
    tool_name = call.tool_name
    args = call.args
    from server.services.workspace_integrations import google_workspace, microsoft_workspace
    provider_call = google_workspace if tool_name == "google_workspace" else microsoft_workspace
    result = await provider_call(args.get("service", ""), args.get("action", ""), args.get("args", {}))
    return json.dumps(result.as_dict())[:4000]


TOOLS = {
    "message_contact": message_contact,
    "open_chat": open_chat,
    "brief_messages": brief_messages,
    "enterprise_bugfix_workflow": enterprise_bugfix_workflow,
    "google_workspace": workspace_integration,
    "microsoft_workspace": workspace_integration,
}


PREFIXES = {
    "github_": github,
    "slack_": slack,
    "jira_": jira,
    "taiga_": taiga,
}

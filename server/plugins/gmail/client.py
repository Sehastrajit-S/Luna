"""Gmail operations over the shared Google Workspace connection."""

import asyncio

from server.plugins.definition import PluginError
from server.plugins.manager import require_oauth_access
from server.services.workspace_integrations.base import (
    GOOGLE_BASES, WorkspaceIntegrationError, WorkspaceResponse, _clean_path, _gmail_raw_message, _request,
)


async def gmail_request(action: str, args: dict, token: str = "") -> WorkspaceResponse:
    method = str(args.get("method", "GET")).strip().upper() if action == "raw_request" else "GET"
    try:
        require_oauth_access("gmail", write=action == "send_message" or method not in {"GET", "HEAD"},
                             supplied_credential=bool(token.strip()))
    except PluginError as exc:
        raise WorkspaceIntegrationError(str(exc)) from exc
    base = GOOGLE_BASES["gmail"]
    if action == "raw_request":
        path = _clean_path(str(args.get("path", "")))
        data = await _request(method, f"{base}{path}", "google", token,
                              params=args.get("params"), json_body=args.get("body"))
        return WorkspaceResponse("google", "gmail", action, data)

    user = args.get("user_id", "me")
    if action == "search_messages":
        q = args.get("q") or args.get("query", "")
        max_results = int(args.get("maxResults") or args.get("limit") or 10)
        list_data = await _request("GET", f"{base}/users/{user}/messages", "google", token, {
            "q": q,
            "maxResults": max_results,
        })
        messages = list_data.get("messages", [])
        if messages:
            async def _fetch_meta(msg_id: str) -> dict:
                try:
                    md = await _request(
                        "GET", f"{base}/users/{user}/messages/{msg_id}", "google", token,
                        {"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]},
                    )
                    hdrs = {h["name"]: h["value"] for h in md.get("payload", {}).get("headers", [])}
                    return {
                        "id": msg_id,
                        "snippet": md.get("snippet", ""),
                        "subject": hdrs.get("Subject", "(no subject)"),
                        "from": hdrs.get("From", ""),
                        "date": hdrs.get("Date", ""),
                        "labels": md.get("labelIds", []),
                    }
                except Exception:
                    return {"id": msg_id}
            enriched = await asyncio.gather(*[_fetch_meta(m["id"]) for m in messages[:5]])
            data = {**list_data, "messages": list(enriched)}
        else:
            data = list_data
    elif action == "get_message":
        data = await _request("GET", f"{base}/users/{user}/messages/{args['message_id']}", "google", token, {
            "format": args.get("format", "metadata"),
        })
    elif action == "send_message":
        raw = _gmail_raw_message(args["to"], args.get("subject", ""), args.get("body", ""), args.get("from", ""))
        data = await _request("POST", f"{base}/users/{user}/messages/send", "google", token, json_body={"raw": raw})
    else:
        raise WorkspaceIntegrationError(f"unsupported Gmail action: {action}")

    return WorkspaceResponse("google", "gmail", action, data)

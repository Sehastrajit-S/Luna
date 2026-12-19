"""Jira Cloud REST API client for Luna enterprise workflows."""
from __future__ import annotations

import base64
from typing import Any

import httpx

from server.config import reload_settings, settings


class JiraNotConfiguredError(RuntimeError):
    """Raised when Jira credentials are missing."""


class JiraError(RuntimeError):
    """A Jira request failed. kind: auth | forbidden | not_found | rate_limited | upstream"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _check(response: httpx.Response, what: str = "") -> None:
    """Turn an HTTP failure into a message that says what to fix."""
    code = response.status_code
    if code < 400:
        return
    try:
        detail = "; ".join(response.json().get("errorMessages") or [])[:200]
    except ValueError:
        detail = ""
    if code == 401:
        raise JiraError("auth", "Jira rejected the login: check jira_email and jira_api_token "
                                "(create a token at id.atlassian.com › Security › API tokens).")
    if code == 403:
        raise JiraError("forbidden", f"This Jira account can't see {what or 'that'}{f' ({detail})' if detail else ''}.")
    if code == 404:
        raise JiraError("not_found", f"{what or 'That'} wasn't found in Jira{f' ({detail})' if detail else ''}. "
                                     "Check the key, or that jira_base_url is your site (https://<site>.atlassian.net).")
    if code == 429:
        raise JiraError("rate_limited", "Jira's rate limit was hit; try again in a minute.")
    if code == 400 and detail:
        raise JiraError("upstream", f"Jira couldn't run that: {detail}")
    raise JiraError("upstream", f"Jira returned {code}{f': {detail}' if detail else ''}.")


def _base_url() -> str:
    reload_settings()
    return settings.jira_base_url.rstrip("/")


def _headers() -> dict[str, str]:
    if not (_base_url() and settings.jira_email and settings.jira_api_token):
        raise JiraNotConfiguredError(
            "Jira is not configured. Set jira_base_url, jira_email, and jira_api_token."
        )
    raw = f"{settings.jira_email}:{settings.jira_api_token}".encode("utf-8")
    return {
        "Accept": "application/json",
        "Authorization": f"Basic {base64.b64encode(raw).decode('ascii')}",
    }


def is_configured() -> bool:
    return bool(_base_url() and settings.jira_email and settings.jira_api_token)


async def search_issues(jql: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Search Jira issues using JQL (the /search/jql endpoint; the old /search was retired by Atlassian)."""
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{_base_url()}/rest/api/3/search/jql",
            headers=_headers(),
            params={
                "jql": jql,
                "maxResults": max(1, min(max_results, 25)),
                "fields": "summary,status,assignee,updated,description,priority",
            },
        )
        _check(response, "those issues")
        data = response.json()
    return [_issue_summary(issue) for issue in data.get("issues", [])]


async def get_issue(issue_key: str) -> dict[str, Any]:
    """Return a Jira issue summary by key."""
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{_base_url()}/rest/api/3/issue/{issue_key}",
            headers=_headers(),
            params={"fields": "summary,status,assignee,updated,description,comment,priority"},
        )
        _check(response, issue_key)
        return _issue_summary(response.json(), include_comments=True)


def _issue_summary(issue: dict[str, Any], *, include_comments: bool = False) -> dict[str, Any]:
    fields = issue.get("fields", {}) or {}
    status = fields.get("status") or {}
    assignee = fields.get("assignee") or {}
    result = {
        "key": issue.get("key", ""),
        "summary": fields.get("summary", ""),
        "status": status.get("name", ""),
        "assignee": assignee.get("displayName", "") if assignee else "",
        "priority": (fields.get("priority") or {}).get("name", ""),
        "updated": fields.get("updated", ""),
        "url": f"{_base_url()}/browse/{issue.get('key', '')}" if _base_url() else "",
    }
    if include_comments:
        comments = ((fields.get("comment") or {}).get("comments") or [])[-5:]
        result["comments"] = [
            {
                "author": ((c.get("author") or {}).get("displayName") or ""),
                "created": c.get("created", ""),
                "body": _plain_text(c.get("body")),
            }
            for c in comments
        ]
    return result


def _plain_text(node: Any) -> str:
    """Extract readable text from Atlassian document-format content."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return " ".join(_plain_text(item) for item in node).strip()
    if isinstance(node, dict):
        parts = []
        if node.get("text"):
            parts.append(str(node["text"]))
        if node.get("content"):
            parts.append(_plain_text(node["content"]))
        return " ".join(p for p in parts if p).strip()
    return ""

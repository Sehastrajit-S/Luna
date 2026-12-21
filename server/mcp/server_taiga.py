"""Luna MCP server: Taiga, the local open-source issue tracker.

Exposes: search, get_item, list_statuses, add_comment, set_status, create_issue

Requires: taiga_base_url, taiga_username, taiga_password (and optionally
taiga_project) in .env. Setup: docs/taiga.md.

Run:
    python -m server.mcp.server_taiga
"""
import json

from mcp.server.fastmcp import FastMCP

from server.services.work_integrations import taiga

mcp = FastMCP("luna-taiga")


async def _run(call) -> str:
    try:
        return json.dumps(await call, indent=2)
    except taiga.TaigaError as e:
        return json.dumps(taiga.error_payload(e))


@mcp.tool()
async def search(text: str, project: str = "", max_results: int = 5) -> str:
    """Search Taiga issues, user stories and tasks.

    Args:
        text: Words to search for
        project: Project slug; empty uses taiga_project from .env
        max_results: 1-25
    """
    return await _run(taiga.search_items(text, project, max_results))


@mcp.tool()
async def get_item(ref: str, project: str = "") -> str:
    """Read one Taiga issue, story or task with its last five comments.

    Args:
        ref: Reference like '#12' or 'project-slug#12'
        project: Project slug when ref has none
    """
    return await _run(taiga.get_item(ref, project))


@mcp.tool()
async def list_statuses(project: str = "", kind: str = "issue") -> str:
    """List the statuses an item can move to.

    Args:
        project: Project slug
        kind: 'issue', 'story' or 'task'
    """
    return await _run(taiga.list_statuses(project, kind))


@mcp.tool()
async def add_comment(ref: str, text: str, project: str = "") -> str:
    """Post a comment on a Taiga issue, story or task.

    Args:
        ref: Reference like '#12'
        text: Comment in Markdown
        project: Project slug
    """
    return await _run(taiga.add_comment(ref, text, project))


@mcp.tool()
async def set_status(ref: str, status: str, project: str = "") -> str:
    """Move a Taiga item to another status, e.g. 'In progress' or 'Closed'.

    Args:
        ref: Reference like '#12'
        status: Status name (see list_statuses)
        project: Project slug
    """
    return await _run(taiga.set_status(ref, status, project))


@mcp.tool()
async def create_issue(subject: str, description: str = "", project: str = "") -> str:
    """Create a Taiga issue.

    Args:
        subject: Title
        description: Details in Markdown
        project: Project slug
    """
    return await _run(taiga.create_issue(subject, description, project))


if __name__ == "__main__":
    mcp.run()

"""Luna MCP server — web tools.

Exposes: web_search, web_fetch, web_research, deep_research, dataset_search

Run:
    python -m server.mcp.server_web

Claude Desktop config:
    "luna-web": {
        "command": "python",
        "args": ["-m", "server.mcp.server_web"],
        "cwd": "/path/to/Luna"
    }
"""
from mcp.server.fastmcp import FastMCP
from server.services.research.web_tools import (
    web_search as _web_search,
    web_fetch as _web_fetch,
    web_research as _web_research,
    dataset_search as _dataset_search,
)
from server.services.research.deep_research import deep_research as _deep_research

mcp = FastMCP("luna-web")


@mcp.tool()
async def web_search(query: str) -> str:
    """Search the web via DuckDuckGo and return numbered results with snippets."""
    return await _web_search(query)


@mcp.tool()
async def web_fetch(url: str) -> str:
    """Fetch a URL and return its readable text content."""
    return await _web_fetch(url)


@mcp.tool()
async def web_research(query: str) -> str:
    """Search the web, fetch top readable sources, and return cited research context."""
    return await _web_research(query)


@mcp.tool()
async def deep_research(question: str, rounds: int = 2) -> str:
    """Research a question in depth: several searches, read the sources, search again for gaps,
    and return a report that cites every claim [n] with a reference list. Takes about a minute."""
    return await _deep_research(question, rounds=max(1, min(3, rounds)))


@mcp.tool()
async def dataset_search(query: str) -> str:
    """Search dataset portals (Kaggle, UCI, Hugging Face, data.gov, NOAA, World Bank) and return citations."""
    return await _dataset_search(query)


if __name__ == "__main__":
    mcp.run()

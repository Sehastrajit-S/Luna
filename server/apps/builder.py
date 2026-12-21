"""Generate a Luna app draft using the configured chat model."""

import asyncio
import re
from contextlib import aclosing
from html import unescape
from uuid import uuid4

from server.apps.registry import validate_app
from server.services.llm import ollama

SYSTEM = """Build a complete, useful mini-app matching the user's description.
Return just one complete HTML document starting with <!doctype html> and ending with </html>.
Include a short descriptive <title>. Put all CSS and JavaScript inline in this one file.
Keep it concise, responsive, keyboard accessible, and readable on phones and desktop.
This runs in a sandboxed iframe with no network, storage, popups, or form submission.
Use in-memory state. Use no CDN, external assets, APIs, or navigation. Use button type="button"
for actions. Implement the requested interactions with plain JavaScript. Return HTML only."""


async def _generate_html(description: str) -> str:
    # The chat interface lets us reserve enough output for an interactive page.
    async with aclosing(ollama.stream_chat(
        [{"role": "user", "content": description}],
        SYSTEM,
        num_predict=4096,
        temperature=0.2,
    )) as reply:
        return "".join([chunk async for chunk in reply])


async def generate_app(description: str):
    output = await asyncio.wait_for(_generate_html(description), timeout=180)
    # Some models wrap the document in Markdown. Keep just the HTML document.
    match = re.search(r"(?:<!doctype\s+html\s*>\s*)?<html(?:\s[^>]*)?>.*?</html\s*>", output,
                      re.IGNORECASE | re.DOTALL)
    if not match:
        raise ValueError("The model did not return a complete document.")
    html = match.group()
    title = re.search(r"<title\s*>([^<]+)</title\s*>", html, re.IGNORECASE)
    name = " ".join(unescape(title.group(1)).split())[:80] if title else ""
    name = name or "My new app"
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower())[:48].strip("-") or "app"
    metadata, html = validate_app({
        "id": f"{slug}-{uuid4().hex[:12]}",
        "name": name,
        "description": " ".join(description.split())[:200],
        "version": "1.0.0",
    }, html)
    return {"metadata": metadata, "html": html}

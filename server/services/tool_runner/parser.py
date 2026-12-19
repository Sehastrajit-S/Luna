"""Tool calls a model wrote into its reply text: finding them, and removing them from what is shown or spoken.

The one place that knows every text format small models use:
  - legacy:  {"tool_call": {"tool": "x", "args": {...}}}  and  [TOOL_CALL: {"tool": "x", ...}]
  - tagged:  <tool_call>{"name": "x", "arguments": {...}}</tool_call>   (Qwen/Hermes chat templates)
  - bracket: [message_contact app="whatsapp" text="Hi"]                (needs the known tool names)
  - bare:    a reply that is only {"name": "x", "arguments": {...}}     (needs the known tool names)
Native tool calling (server/services/llm/tool_calling.py) uses this as its fallback.
"""
import json
import logging
import re

logger = logging.getLogger(__name__)

_TAGGED_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
_BRACKET_RE = re.compile(r"\[([a-z][a-z0-9_]{2,40})((?:\s+[a-z_]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))+)\s*\]")
_BRACKET_ARG_RE = re.compile(r"([a-z_]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def parse_arguments(raw) -> dict:
    """Tool arguments as a dict, whether the model gave a dict or a JSON string."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except ValueError:
            return {}
    return {}


def _tagged_calls(text: str) -> list[tuple[str, dict]]:
    calls = []
    for match in _TAGGED_RE.finditer(text or ""):
        try:
            data = json.loads(match.group(1))
        except ValueError:
            continue
        name = str(data.get("name") or "") if isinstance(data, dict) else ""
        if name:
            calls.append((name, parse_arguments(data.get("arguments"))))
    return calls


def find_text_tool_calls(text: str, known_tools: set[str]) -> tuple[str, list[tuple[str, dict]]]:
    """(text with the calls removed, [(tool name, args)]) for calls to known tools written as text."""
    text = text or ""
    tagged = [(n, a) for n, a in _tagged_calls(text) if n in known_tools]
    if tagged:
        return _TAGGED_RE.sub("", text).strip(), tagged

    legacy = parse_tool_call_json(text)
    if legacy and legacy.get("tool") in known_tools:
        return strip_tool_call_json(text).strip(), [(legacy["tool"], parse_arguments(legacy.get("args")))]

    # [message_contact app="whatsapp" text="Hi" to="Arjun"]: seen live from the local model.
    bracket = []
    for match in _BRACKET_RE.finditer(text):
        name = match.group(1)
        args = {k: v1 or v2 for k, v1, v2 in _BRACKET_ARG_RE.findall(match.group(2))}
        if name in known_tools and args:
            bracket.append((name, args))
    if bracket:
        return _BRACKET_RE.sub("", text).strip(), bracket

    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, dict) and data.get("name") in known_tools:
            return "", [(data["name"], parse_arguments(data.get("arguments") or data.get("parameters")))]
    return text, []


def _scan_json_object(text: str, start: int) -> int | None:
    """Return index of the closing '}' matching text[start], or None."""
    depth = 0
    in_string = False
    escape = False
    i = start
    while i < len(text):
        c = text[i]
        if escape:
            escape = False
        elif c == '\\' and in_string:
            escape = True
        elif c == '"':
            in_string = not in_string
        elif not in_string:
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return None


def parse_tool_call_json(response: str) -> dict | None:
    """Extract the first tool_call JSON block from an LLM response."""
    i = 0
    while i < len(response):
        if response[i] != '{':
            i += 1
            continue
        end = _scan_json_object(response, i)
        if end is None:
            break
        candidate = response[i:end + 1]
        if '"tool_call"' in candidate:
            try:
                obj = json.loads(candidate)
                tc = obj.get("tool_call")
                if tc and "tool" in tc:
                    return tc
            except (json.JSONDecodeError, ValueError):
                pass
        i += 1

    bracket_marker = '[TOOL_CALL:'
    idx = response.find(bracket_marker)
    while idx != -1:
        brace_start = response.find('{', idx + len(bracket_marker))
        if brace_start == -1:
            break
        end = _scan_json_object(response, brace_start)
        if end is not None:
            try:
                tc = json.loads(response[brace_start:end + 1])
                if "tool" in tc:
                    return tc
            except (json.JSONDecodeError, ValueError):
                pass
        idx = response.find(bracket_marker, idx + 1)

    tagged = _tagged_calls(response)
    if tagged:
        name, args = tagged[0]
        return {"tool": name, "args": args}
    return None


def strip_tool_call_json(response: str) -> str:
    """Remove tool calls written as text (legacy JSON and <tool_call> tags) from visible or spoken text."""
    result = _TAGGED_RE.sub(" ", response or "")
    bracket_marker = '[TOOL_CALL:'
    idx = result.find(bracket_marker)
    while idx != -1:
        brace_start = result.find('{', idx + len(bracket_marker))
        if brace_start == -1:
            break
        end = _scan_json_object(result, brace_start)
        if end is not None:
            close_bracket = result.find(']', end)
            if close_bracket != -1:
                result = result[:idx] + ' ' + result[close_bracket + 1:]
                idx = result.find(bracket_marker)
                continue
        idx = result.find(bracket_marker, idx + 1)

    out: list[str] = []
    i = 0
    while i < len(result):
        if result[i] != '{':
            out.append(result[i])
            i += 1
            continue
        end = _scan_json_object(result, i)
        if end is None:
            out.append(result[i])
            i += 1
            continue
        candidate = result[i:end + 1]
        if '"tool_call"' in candidate:
            try:
                obj = json.loads(candidate)
                if obj.get("tool_call") and "tool" in obj["tool_call"]:
                    out.append(' ')
                    i = end + 1
                    continue
            except (json.JSONDecodeError, ValueError):
                pass
        out.append(result[i])
        i += 1
    return ''.join(out).strip()

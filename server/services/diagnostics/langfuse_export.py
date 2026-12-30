"""Sends Luna's telemetry spans to Langfuse (opt-in: langfuse_url + both keys in Settings → Monitoring).

Spans go to Langfuse's OpenTelemetry endpoint (POST /api/public/otel/v1/traces, OTLP as JSON,
basic auth with the project's public and secret key; Langfuse v4 takes traces only this way),
built by hand so it needs no extra package. Spans are queued and sent in the
background in small batches; a slow or missing Langfuse never delays a reply, and failures are
logged at most once a minute.

What is sent: span names, timings, status, model, provider and token counts, tool names and
the other attributes Luna's tracer records. Never message text.

Mapping: spans of one conversation share one trace (named "Luna conversation <id>", session
luna-<id>); other spans get a trace of their own. llm_call spans become generations, the rest spans.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import time
from collections import deque
from typing import TYPE_CHECKING

import httpx

from server.config import settings

if TYPE_CHECKING:
    from server.services.diagnostics.telemetry import Span

logger = logging.getLogger("luna.langfuse")

_MAX_QUEUE = 2000
_BATCH = 100
_DELAY_S = 2.0
_queue: deque[dict] = deque(maxlen=_MAX_QUEUE)
_task: asyncio.Task | None = None
_last_warning = 0.0


def enabled() -> bool:
    return bool(settings.langfuse_url and settings.langfuse_public_key and settings.langfuse_secret_key)


def _hex(text: str, size: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:size]


def _nanos(ts: float | None) -> str:
    return str(int((ts or time.time()) * 1_000_000_000))


def _value(value) -> dict:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, (list, tuple)):
        return {"arrayValue": {"values": [_value(v) for v in value]}}
    return {"stringValue": str(value)}


def otel_span(span: "Span") -> dict:
    """One finished span as an OTLP span with Langfuse's attribute names."""
    attrs = dict(span._attrs)
    if span.conversation_id is not None:
        trace_key = f"luna-conversation-{span.conversation_id}"
        trace_name = f"Luna conversation {span.conversation_id}"
    else:
        trace_key, trace_name = f"luna-{span.span_id}", span.name
    name = span.name if span.name != "tool_call" else f"tool_call: {attrs.get('tool', 'unknown')}"
    out: dict = {
        "langfuse.trace.name": trace_name,
        "langfuse.trace.tags": ["luna"],
        "langfuse.observation.type": "generation" if span.name == "llm_call" else "span",
        "langfuse.observation.metadata.latency_ms": round(span.latency_ms, 1),
    }
    if span.conversation_id is not None:
        out["langfuse.session.id"] = f"luna-{span.conversation_id}"
    for key, value in attrs.items():
        if value is not None and key not in ("tokens_in", "tokens_out"):
            out[f"langfuse.observation.metadata.{key}"] = value if isinstance(value, (bool, int, float, str)) else json.dumps(value)
    status = {"code": 1}
    if span.status == "error":
        message = str(attrs.get("error") or attrs.get("failure") or "error")[:500]
        out["langfuse.observation.level"] = "ERROR"
        out["langfuse.observation.status_message"] = message
        status = {"code": 2, "message": message}
    if span.name == "llm_call":
        if attrs.get("model"):
            out["gen_ai.request.model"] = attrs["model"]
            out["langfuse.observation.model.name"] = attrs["model"]
        if attrs.get("provider"):
            out["gen_ai.system"] = attrs["provider"]
        tokens_in, tokens_out = int(attrs.get("tokens_in") or 0), int(attrs.get("tokens_out") or 0)
        if tokens_in or tokens_out:
            out["gen_ai.usage.input_tokens"] = tokens_in
            out["gen_ai.usage.output_tokens"] = tokens_out
        cost = span.cost_usd()
        if cost:
            out["langfuse.observation.cost_details"] = json.dumps({"total": round(cost, 6)})
    result = {
        "traceId": _hex(trace_key, 32),
        "spanId": _hex(span.span_id, 16),
        "name": name,
        "kind": 1,
        "startTimeUnixNano": _nanos(span.start_time),
        "endTimeUnixNano": _nanos(span.end_time or span.start_time),
        "attributes": [{"key": k, "value": _value(v)} for k, v in out.items()],
        "status": status,
    }
    if span.parent_id:
        result["parentSpanId"] = _hex(span.parent_id, 16)
    return result


def payload(spans: list[dict]) -> dict:
    return {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "luna"}}]},
        "scopeSpans": [{"scope": {"name": "luna"}, "spans": spans}],
    }]}


def export(span: "Span") -> None:
    """Queue a finished span. Never raises, never blocks."""
    global _task
    if not enabled():
        return
    try:
        _queue.append(otel_span(span))
        if _task is None or _task.done():
            _task = asyncio.get_running_loop().create_task(_send_soon())
    except RuntimeError:
        pass  # no running loop (scripts, tests): stays queued for the next span in a loop
    except Exception:  # noqa: BLE001 — telemetry must never break the app
        pass


def _auth() -> str:
    raw = f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
    return "Basic " + base64.b64encode(raw).decode()


async def flush() -> int:
    """Send everything queued now. Returns how many spans Langfuse accepted."""
    global _last_warning
    accepted = 0
    if not enabled():
        return 0
    url = settings.langfuse_url.rstrip("/") + "/api/public/otel/v1/traces"
    async with httpx.AsyncClient(timeout=10.0) as client:
        while _queue:
            batch = [_queue.popleft() for _ in range(min(_BATCH, len(_queue)))]
            try:
                response = await client.post(url, json=payload(batch), headers={"Authorization": _auth()})
                if response.status_code in (200, 202):
                    accepted += len(batch)
                    continue
                raise httpx.HTTPStatusError(f"HTTP {response.status_code}: {response.text[:200]}",
                                            request=response.request, response=response)
            except Exception as e:  # noqa: BLE001
                if time.monotonic() - _last_warning > 60:
                    _last_warning = time.monotonic()
                    logger.warning("Couldn't send traces to Langfuse at %s: %s", settings.langfuse_url, e)
                if isinstance(e, httpx.HTTPStatusError) and e.response is not None and e.response.status_code in (401, 403):
                    _queue.clear()          # wrong keys: don't keep retrying the same batch
                break                       # Langfuse down: the rest waits for the next span
    return accepted


async def _send_soon() -> None:
    await asyncio.sleep(_DELAY_S)       # gather a few spans into one request
    await flush()

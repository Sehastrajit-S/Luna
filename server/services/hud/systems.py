"""Systems: a heads-up display of everything Luna runs on.

- Server: CPU, memory, disk, temperature, containers, network, diagnostics, security,
  read from LUNA Infra's web dashboard on the same host (127.0.0.1:8090/api/snapshot).
- The RTX PC: whether its on-demand Ollama proxy answers (PC on), whether Ollama is
  awake and which model is loaded (`/_luna/status`, never wakes it); "Wake" starts it.
- Luna herself: version, self-health problems in the last 24 h, missions running.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from server.config import settings

INFRA_URL = "http://127.0.0.1:8090/api/snapshot"
_started = time.time()


def _ollama_base() -> str:
    return (settings.ollama_base_url or "http://127.0.0.1:11434").rstrip("/")


def _active_model() -> str:
    """The chat model in use (the selector's pick), not just the configured default."""
    from server.services.llm.targets import ollama_model
    return ollama_model()


async def _infra(client: httpx.AsyncClient) -> dict[str, Any] | None:
    try:
        r = await client.get(INFRA_URL, timeout=6)
        r.raise_for_status()
        return r.json().get("providers") or {}
    except Exception:  # noqa: BLE001
        return None


async def _pc(client: httpx.AsyncClient) -> dict[str, Any]:
    try:
        r = await client.get(f"{_ollama_base()}/_luna/status", timeout=6)
        if r.status_code == 200:
            d = r.json()
            return {"state": "online", "ollama": d.get("ollama", "unknown"), "loaded": d.get("loaded", [])}
        if r.status_code in (502, 504):
            return {"state": "offline", "ollama": "unreachable", "loaded": [],
                    "note": "The server's gateway can't reach the PC: it's off, asleep or off Tailscale."}
        return {"state": "online", "ollama": "unknown", "loaded": [],
                "note": f"The PC's proxy answered {r.status_code}; it may be an older version without /_luna/status."}
    except Exception as exc:  # noqa: BLE001
        return {"state": "unknown", "ollama": "unknown", "loaded": [], "note": f"No answer from the gateway: {exc}"}


def _server(p: dict[str, Any]) -> dict[str, Any]:
    def data(name: str) -> dict[str, Any]:
        return (p.get(name) or {}).get("data") or {}

    hw, net, ct, diag, sec, apps = (data(n) for n in ("hardware", "network", "containers", "diagnostics",
                                                      "security", "apps"))
    ts = net.get("tailscale") or {}
    containers = [{"name": c.get("name"), "state": c.get("state"), "health": c.get("health"),
                   "level": c.get("level"), "status": c.get("status"), "cpu": c.get("cpu_percent"),
                   "mem_mb": round((c.get("mem_bytes") or 0) / 1e6)} for c in ct.get("containers") or []]
    containers.sort(key=lambda c: (c["level"] == "ok", c["name"] or ""))
    return {
        "cpu": hw.get("cpu_percent"), "mem": hw.get("mem_percent"), "disk": hw.get("disk_percent"),
        "temp_c": hw.get("temp_c"), "load": (hw.get("load_avg") or [None])[0],
        "internet": (net.get("internet") or {}).get("state"),
        "tailscale": {"state": ts.get("state"), "online": ts.get("online_peers"), "total": ts.get("total_peers")},
        "containers": {"counts": ct.get("counts") or {}, "items": containers},
        "apps": {"online": apps.get("online"), "total": apps.get("total")},
        "diagnostics": {"overall": diag.get("overall"),
                        "issues": [{"problem": i.get("problem"), "severity": i.get("severity"),
                                    "resolution": i.get("resolution")} for i in (diag.get("issues") or [])[:6]]},
        "security": {"overall": sec.get("overall"), "headline": sec.get("headline")},
    }


def _luna() -> dict[str, Any]:
    from server.services.diagnostics import self_health
    from server.services.hud import missions

    now = time.time()
    recent = []
    for p in self_health.problems():
        n = len([t for t in json.loads(p["recent"] or "[]") if now - t < 86400])
        if n:
            recent.append({"title": p["title"], "count": n, "category": p["category"], "ticket": p["taiga_ref"]})
    return {
        "revision": self_health.revision()[:10],
        "uptime_s": round(now - _started),
        "problems_24h": sorted(recent, key=lambda r: -r["count"])[:5],
        "missions_running": sum(1 for m in missions.list_missions() if m["status"] in ("running", "waiting")),
        "model": _active_model(),
    }


async def systems() -> dict[str, Any]:
    async with httpx.AsyncClient() as client:
        infra, pc = await asyncio.gather(_infra(client), _pc(client))
    return {
        "server": _server(infra) if infra is not None else None,
        "server_note": "" if infra is not None else "LUNA Infra's dashboard (luna-web, port 8090) didn't answer.",
        "pc": pc,
        "luna": _luna(),
        "checked": time.time(),
    }


async def wake_ollama() -> dict[str, Any]:
    async with httpx.AsyncClient() as client:
        try:
            r = await client.post(f"{_ollama_base()}/_luna/wake", timeout=120)
            return {"ok": r.status_code == 200, "ollama": (r.json() if r.content else {}).get("ollama", "unknown")}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "ollama": "unreachable", "error": str(exc)[:200]}

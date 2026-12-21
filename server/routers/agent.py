from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse, StreamingResponse

import json

from server.services.agents.agent_tasks import create_agent_task, list_agent_tasks, update_agent_task
from server.services.agents import (
    AgentRole,
    ROLE_DEFINITIONS,
    is_crew_request,
    run_crew,
)
from server.services.access.audit_log import list_audit, record_audit
from server.services.browser.browser_automation import browser_open, browser_read, playwright_status
from server.services.access.permission_manager import permission_manager
from server.services.skill_runtime.skill_manager import list_skills
from server.services.agents.task_planner import generate_plan
from server.services.work_integrations.enterprise_workflow import run_enterprise_bugfix_workflow
from server.services.workspaces.workspace import (
    list_workspace,
    read_workspace_file,
    read_workspace_file_base64,
    write_workspace_file,
    write_workspace_file_base64,
)
from server.runtime.processes.registry import list_processes

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.get("/skills")
def skills():
    return list_skills()


@router.get("/processes")
def processes():
    return list_processes()


@router.get("/audit")
def audit(limit: int = 100):
    return list_audit(limit)


@router.get("/permissions")
def permissions():
    return permission_manager.list_policy()


@router.post("/permissions/{tool_name}")
def set_permission(tool_name: str, payload: dict = Body(default={})):
    mode = payload.get("mode")
    if mode not in ("allow", "confirm", "block"):
        return JSONResponse({"detail": "mode must be allow, confirm, or block"}, status_code=400)
    permission_manager.set_policy(tool_name, mode)
    return permission_manager.list_policy()


@router.get("/workspace")
def workspace_list(path: str = ""):
    return list_workspace(path)


@router.get("/workspace/read")
def workspace_read(path: str):
    return {"path": path, "content": read_workspace_file(path)}


@router.get("/workspace/read-base64")
def workspace_read_base64(path: str):
    return read_workspace_file_base64(path)


@router.post("/workspace/write")
def workspace_write(payload: dict = Body(default={})):
    result = write_workspace_file(payload.get("path", ""), payload.get("content", ""))
    record_audit("workspace_write", args=result, status="ok")
    return result


@router.post("/workspace/write-base64")
def workspace_write_base64(payload: dict = Body(default={})):
    result = write_workspace_file_base64(payload.get("path", ""), payload.get("content_base64", ""))
    record_audit("workspace_write_base64", args=result, status="ok")
    return result


@router.get("/browser/status")
async def browser_status():
    return await playwright_status()


# ── Luna's view: what Luna's own browser shows and what Luna reads from it ──

@router.get("/luna-browser/state")
async def luna_browser_state():
    from server.services.browser import luna_browser
    return luna_browser.view_state()


@router.get("/luna-browser/screenshot.png")
async def luna_browser_screenshot():
    from fastapi import HTTPException
    from fastapi.responses import FileResponse
    from server.services.browser import luna_browser
    try:
        path = await luna_browser.screenshot()
    except luna_browser.BrowserError as e:
        raise HTTPException(status_code=502, detail=e.message)
    if path is None:
        raise HTTPException(status_code=404, detail="Luna's browser isn't running. It starts the next time Luna opens a page.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/luna-browser/view")
async def luna_browser_view():
    from fastapi.responses import HTMLResponse
    return HTMLResponse(_LUNA_VIEW_HTML, headers={"Cache-Control": "no-store"})


_LUNA_VIEW_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Luna's view</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { color-scheme: dark; --bg:#0e0f12; --panel:#17191e; --line:#2a2d35; --text:#e6e6e6; --dim:#8b8f99; --accent:#8ab4ff; }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.45 system-ui, sans-serif; background:var(--bg); color:var(--text); }
  header { display:flex; align-items:center; gap:16px; padding:12px 20px; border-bottom:1px solid var(--line); }
  h1 { font-size:16px; margin:0; font-weight:600; }
  #status { color:var(--dim); }
  .dot { display:inline-block; width:8px; height:8px; border-radius:50%; background:#666; margin-right:6px; }
  .on .dot { background:#4ade80; }
  label { color:var(--dim); margin-left:auto; }
  main { display:grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap:16px; padding:16px 20px; }
  section { background:var(--panel); border:1px solid var(--line); border-radius:8px; overflow:hidden; display:flex; flex-direction:column; min-height:0; }
  section h2 { font-size:13px; font-weight:600; margin:0; padding:10px 14px; border-bottom:1px solid var(--line); color:var(--dim); }
  section h2 small { font-weight:400; }
  .shot { padding:10px; text-align:center; }
  .shot img { max-width:100%; border-radius:4px; border:1px solid var(--line); }
  pre { margin:0; padding:12px 14px; overflow:auto; max-height:72vh; font:12px/1.5 ui-monospace, Consolas, monospace; white-space:pre-wrap; word-break:break-word; }
  .ref { color:var(--accent); }
  .wide { grid-column: 1 / -1; }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  td { padding:6px 14px; border-top:1px solid var(--line); vertical-align:top; }
  td.t { color:var(--dim); white-space:nowrap; width:70px; }
  td.n { white-space:nowrap; width:150px; color:var(--accent); }
  details summary { cursor:pointer; padding:10px 14px; color:var(--dim); }
  .empty { color:var(--dim); padding:14px; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
</style></head>
<body>
<header><h1>Luna's view</h1><span id="status"><span class="dot"></span>checking</span>
  <label><input type="checkbox" id="auto" checked> refresh every 5 s</label></header>
<main>
  <section><h2>What the page looks like <small>(screenshot for you only; Luna never sees it)</small></h2>
    <div class="shot" id="shot"><div class="empty">No screenshot yet.</div></div></section>
  <section><h2>What Luna reads <small>(the only thing the model gets)</small> <small id="readat"></small></h2><pre id="page" class="empty">Nothing read yet.</pre></section>
  <section class="wide"><h2>What Luna did</h2><table id="hist"></table></section>
  <section class="wide"><details><summary>Raw MCP snapshot (before Luna trims it)</summary><pre id="raw"></pre></details></section>
</main>
<script>
const esc = s => String(s ?? "").replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const refs = s => esc(s).replace(/\\[ref=([a-z0-9]+)\\]/g, '<span class="ref">[ref=$1]</span>');
async function tick() {
  const st = await fetch("state").then(r => r.json()).catch(() => null);
  if (!st) return;
  const s = document.getElementById("status");
  s.className = st.running ? "on" : "";
  s.innerHTML = '<span class="dot"></span>' + (st.running ? (st.headed ? "running, visible window" : "running, hidden") : "not running (starts when Luna opens a page)");
  if (st.last.page) {
    document.getElementById("page").className = "";
    document.getElementById("page").innerHTML = refs(st.last.page);
    document.getElementById("readat").textContent = "(read at " + st.last.at + ", " + st.last.page.length + " characters)";
    document.getElementById("raw").textContent = st.last.raw + "\\n\\n(" + st.last.raw.length + " characters)";
  }
  document.getElementById("hist").innerHTML = st.history.length ? st.history.map(h =>
    `<tr><td class="t">${esc(h.at)}</td><td class="n">${esc(h.tool.replace("luna_browser_",""))}</td>` +
    `<td>${esc(JSON.stringify(h.args))}<br><span style="color:var(--dim)">${esc(h.result || "running")}</span></td></tr>`).join("")
    : '<tr><td class="empty">No browser actions since Luna started.</td></tr>';
  if (st.running) {
    const img = new Image();
    img.onload = () => { const box = document.getElementById("shot"); box.innerHTML = ""; box.appendChild(img); };
    img.src = "screenshot.png?t=" + Date.now();
  }
}
tick();
setInterval(() => { if (document.getElementById("auto").checked) tick(); }, 5000);
</script>
</body></html>
"""


@router.post("/browser/open")
def open_browser(payload: dict = Body(default={})):
    result = browser_open(payload.get("url", ""))
    record_audit("browser_open", args=result, status="ok")
    return result


@router.post("/browser/read")
async def read_browser(payload: dict = Body(default={})):
    result = await browser_read(payload.get("url", ""))
    record_audit("browser_read", args={"url": payload.get("url", "")}, result=str(result)[:500], status="ok")
    return result


@router.get("/tasks")
def tasks(limit: int = 50):
    return list_agent_tasks(limit)


@router.post("/tasks")
async def create_task(payload: dict = Body(default={})):
    description = payload.get("description", "").strip()
    if not description:
        return JSONResponse({"detail": "description is required"}, status_code=400)
    steps = payload.get("steps")
    if steps is None:
        steps = await generate_plan(description)
    task = create_agent_task(description, steps)
    record_audit("agent_task_created", args={"description": description, "steps": steps}, result=task["id"], status="ok")
    return task


@router.patch("/tasks/{task_id}")
def patch_task(task_id: str, payload: dict = Body(default={})):
    task = update_agent_task(task_id, **payload)
    if not task:
        return JSONResponse({"detail": "task not found"}, status_code=404)
    return task


@router.post("/enterprise/bugfix")
async def enterprise_bugfix(payload: dict = Body(default={})):
    """
    Run the enterprise bugfix workflow:
    Jira/GitHub/Slack context -> coding agent -> tests -> commit/push -> draft PR.
    """
    result = await run_enterprise_bugfix_workflow(payload)
    status_code = 200 if result.ok else 400
    return JSONResponse(result.as_dict(), status_code=status_code)


# ── Crew Mode (multi-agent orchestration) ────────────────────────────────────


@router.get("/crew/roles")
def crew_roles():
    """Return the catalog of available agent roles."""
    return {"roles": [d.to_dict() for d in ROLE_DEFINITIONS.values()]}


@router.post("/crew/preview")
def crew_preview(payload: dict = Body(default={})):
    """Tell the user whether a request would trigger Crew Mode."""
    message = str(payload.get("message", "")).strip()
    if not message:
        return JSONResponse({"detail": "message is required"}, status_code=400)
    return {
        "message": message,
        "would_run_crew": is_crew_request(message),
    }


@router.post("/crew/run")
async def crew_run(payload: dict = Body(default={})):
    """
    Run a multi-agent crew against a task and stream the events as SSE.

    Body:
        task            (str, required)  — the user's high-level goal
        enable_critic   (bool, optional) — default True
        max_revisions   (int, optional)  — default 1
    """
    task = str(payload.get("task", "")).strip()
    if not task:
        return JSONResponse({"detail": "task is required"}, status_code=400)
    enable_critic = bool(payload.get("enable_critic", True))
    max_revisions = int(payload.get("max_revisions", 1))

    record_audit("crew_run", args={"task": task[:200]}, status="started")

    async def stream():
        try:
            async for event in run_crew(
                task,
                enable_critic=enable_critic,
                max_revisions=max_revisions,
            ):
                yield f"data: {json.dumps(event.to_dict())}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )

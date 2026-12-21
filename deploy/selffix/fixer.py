#!/usr/bin/env python3
"""Luna's self-fix worker. Runs on my-server as the systemd user service `luna-selffix`.

It watches the Taiga project Luna files her own problems in (see server/services/diagnostics/self_health.py):

  Ready for fix  ->  Fixing    : a git worktree of luna-live; Claude Code finds the cause, fixes it and
                                 adds a regression test; the suite runs offline in the luna-local image.
                 ->  Fix ready : root cause, change, test results and the diff are on the issue.
                                 (Not a code bug after all -> Needs you. No usable fix -> Fix failed.)
  Approved       ->  Deploying : merged into luna-live, server/ exported into the build folder, image
                                 rebuilt, health-checked. Unhealthy -> rolled back -> Fix failed.
                 ->  Watching  : Luna closes it after 24 h without the problem coming back.

Nothing is deployed without you moving the issue to Approved (in Taiga, or by telling Luna).
Only stdlib: it runs on the host's python3.

  fixer.py loop                 the service
  fixer.py once                 one pass, then exit
  fixer.py deploy [REV]         build + health-check + roll back on failure (default: luna-live);
                                what a deploy from the PC should run after pushing luna-live
  fixer.py check                is the running code the same as luna-live?
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

APP = Path(os.environ.get("LUNA_APP_DIR", "/srv/luna"))
HOME = APP / "selffix"
REPO = HOME / "luna.git"
WORK = HOME / "work"
BACKUPS = HOME / "backups"
STATE = HOME / "state.json"
LOG = HOME / "fixer.log"
SRC = APP / "src"
TOOLS = HOME / "bin"                         # run-tests.sh lives here (outside every worktree)
BRANCH = "luna-live"
TAIGA = os.environ.get("TAIGA_API", "http://127.0.0.1:9000/api/v1")
CLAUDE = os.environ.get("CLAUDE_BIN", str(Path.home() / ".local/bin/claude"))
POLL = 60
MAX_FIXES_PER_DAY = int(os.environ.get("SELFFIX_MAX_PER_DAY", "6"))
CLAUDE_TIMEOUT = 40 * 60
CLAUDE_MAX_TURNS = 80
ALLOWED_PATHS = ("server/", "tests/")
# What a deploy exports from luna-live into the build folder: what the Dockerfile copies.
EXPORT = ("server", "interfaces/desktop/src/renderer", "interfaces/desktop/resources")
EXPORT_FILES = ("Dockerfile",)      # single files next to them; without it a new build step never reached the server
HEALTH_URL = "http://127.0.0.1:8899/api/system/health"
KEEP_BACKUPS = 5


def log(msg: str) -> None:
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def sh(*cmd: str, cwd: Path | None = None, timeout: int = 600, check: bool = True, env=None) -> str:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])} failed ({p.returncode}): {(p.stderr or p.stdout)[-1500:]}")
    return p.stdout


def git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    if cwd is None:
        return sh("git", f"--git-dir={REPO}", *args, check=check).strip()
    return sh("git", *args, cwd=cwd, check=check).strip()


def env_file() -> dict[str, str]:
    out = {}
    for line in (APP / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if m and not line.lstrip().startswith("#"):
            out[m.group(1).lower()] = m.group(2).strip().strip("'\"")
    return out


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE)


# ── Taiga ────────────────────────────────────────────────────────────────────

class Taiga:
    def __init__(self) -> None:
        env = env_file()
        self.user, self.password = env.get("taiga_username", ""), env.get("taiga_password", "")
        self.slug = env.get("self_health_project", "luna-self-health")
        self.public = (env.get("taiga_public_url") or "").rstrip("/")
        self.token = ""
        self.project: dict = {}

    def call(self, method: str, path: str, body=None, *, raw: bytes | None = None, ctype: str = "application/json"):
        for attempt in (1, 2):
            if not self.token:
                self.login()
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            req = urllib.request.Request(TAIGA + path, data=data, method=method, headers={
                "Authorization": f"Bearer {self.token}", "Content-Type": ctype, "x-disable-pagination": "True"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    text = r.read()
                    return json.loads(text) if text else None
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 1:
                    self.token = ""
                    continue
                raise RuntimeError(f"Taiga {method} {path}: {e.code} {e.read()[:300]!r}") from None

    def login(self) -> None:
        req = urllib.request.Request(TAIGA + "/auth", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "normal", "username": self.user,
                                                      "password": self.password}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            self.token = json.loads(r.read())["auth_token"]

    def load(self) -> None:
        self.project = self.call("GET", f"/projects/by_slug?slug={self.slug}")
        self.status_id = {s["name"].lower(): s["id"] for s in self.project["issue_statuses"]}

    def issues(self, status: str) -> list[dict]:
        sid = self.status_id[status.lower()]
        return sorted(self.call("GET", f"/issues?project={self.project['id']}&status={sid}"), key=lambda i: i["ref"])

    def issue(self, issue_id: int) -> dict:
        return self.call("GET", f"/issues/{issue_id}")

    def _patch(self, issue: dict, changes: dict) -> dict:
        current = self.issue(issue["id"])
        return self.call("PATCH", f"/issues/{issue['id']}", {**changes, "version": current["version"]})

    def comment(self, issue: dict, text: str) -> None:
        self._patch(issue, {"comment": text[:60000]})

    def move(self, issue: dict, status: str, comment: str = "") -> None:
        changes = {"status": self.status_id[status.lower()]}
        if comment:
            changes["comment"] = comment[:60000]
        self._patch(issue, changes)
        log(f"#{issue['ref']} -> {status}")

    def attach(self, issue: dict, name: str, content: bytes, description: str = "") -> None:
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in (("project", str(self.project["id"])), ("object_id", str(issue["id"])),
                           ("description", description)):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attached_file"; filename="{name}"\r\n'
                     f"Content-Type: text/plain\r\n\r\n".encode() + content + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        self.call("POST", "/issues/attachments", raw=b"".join(parts), ctype=f"multipart/form-data; boundary={boundary}")

    def url(self, issue: dict) -> str:
        return f"{self.public}/project/{self.slug}/issue/{issue['ref']}" if self.public else f"#{issue['ref']}"


# ── is the running code luna-live? ───────────────────────────────────────────

def _skip(rel: str) -> bool:
    return "__pycache__" in rel or rel.endswith((".pyc", ".revision")) or ".bak" in rel


def _digest(data: bytes) -> str:
    return hashlib.sha1(data.replace(b"\r\n", b"\n")).hexdigest()


def tree_digests(rev: str) -> dict[str, str]:
    blob = subprocess.run(["git", f"--git-dir={REPO}", "archive", rev, *EXPORT], capture_output=True, check=True).stdout
    out = {}
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        for m in tar.getmembers():
            if m.isfile() and not _skip(m.name):
                out[m.name] = _digest(tar.extractfile(m).read())
    return out


def src_digests() -> dict[str, str]:
    out = {}
    for top in EXPORT:
        for path in (SRC / top).rglob("*"):
            rel = path.relative_to(SRC).as_posix()
            if path.is_file() and not _skip(rel):
                out[rel] = _digest(path.read_bytes())
    return out


def drift(rev: str = BRANCH) -> list[str]:
    """Files where the deployed code differs from rev (line endings ignored)."""
    a, b = tree_digests(rev), src_digests()
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


# ── tests ────────────────────────────────────────────────────────────────────

FAIL_RX = re.compile(r"^(?:FAIL|ERROR): (\S+) \((\S+)\)", re.M)


def _test_id(name: str, where: str) -> str:
    """unittest prints `name (module.Class.name)` on 3.11+ and `name (module.Class)` before."""
    return where if where.endswith("." + name) else f"{where}.{name}"


def run_tests(worktree: Path, *names: str) -> dict:
    p = subprocess.run([str(TOOLS / "run-tests.sh"), *names], cwd=worktree, capture_output=True, text=True,
                       timeout=1200)
    out = p.stdout + p.stderr
    ran = re.search(r"^Ran (\d+) tests?", out, re.M)
    return {"ok": p.returncode == 0, "ran": int(ran.group(1)) if ran else 0,
            "failed": sorted({_test_id(name, where) for name, where in FAIL_RX.findall(out)}),
            "tail": out[-3000:], "crashed": ran is None}


def baseline(sha: str, worktree: Path) -> dict:
    state = load_state()
    cached = state.get("baselines", {}).get(sha)
    if cached:
        return cached
    res = run_tests(worktree)
    res.pop("tail", None)
    state.setdefault("baselines", {})[sha] = res
    state["baselines"] = dict(list(state["baselines"].items())[-5:])
    save_state(state)
    return res


# ── fixing ───────────────────────────────────────────────────────────────────

PROMPT = """You are working on Luna, a personal AI assistant (Python 3.12, FastAPI, SQLAlchemy, APScheduler).
The current directory is a git worktree of the exact code running in production.
{origin} (Taiga issue #{ref}):

<report>
Subject: {subject}

{description}
</report>
{notes}
Do this:
{steps} Follow the style of the surrounding code. Only change files under server/ and tests/.
   Don't touch .env, data/, secrets, Docker or deploy files, and don't add dependencies.
4. Run tests with {runner} (offline, inside Luna's image). Pass unittest names, for example
   `{runner} test_self_health` or `{runner} test_self_health.CaptureTests`; with no names it runs the whole
   tests/tools suite (slow: run it once, at the end). Some tests may already fail before your change; that
   is fine as long as you don't add new failures.
5. Don't commit; the worker does that.

End your reply with exactly these lines (Markdown is fine inside them):
VERDICT: FIXED | NOT_CODE | CANNOT_FIX
ROOT CAUSE: <one or two sentences>
CHANGE: <what you changed and why it fixes it>
TEST: <the regression test you added, or why there is none>
RISK: <what else this could affect>
"""


ORIGIN_BUG = "Luna's own monitor filed this bug report"
ORIGIN_REQUEST = "The owner asked for this change from Luna's Lab"
STEPS_BUG = """1. Read the traceback and the code around it. Find the root cause, not just the line that raised.
2. Decide whether it is really a code bug. If the cause is outside the code (an outside service down, a
   missing or expired credential, configuration, a full disk), change nothing and finish with
   VERDICT: NOT_CODE.
3. Otherwise write a regression test under tests/tools/ that fails without the fix, then make the smallest
   correct fix."""
STEPS_REQUEST = """1. Find the code involved and understand how it works today.
2. If the request can't be done in server/ and tests/ (it needs the phone app, the UI, new credentials or
   an outside service), change nothing and finish with VERDICT: NOT_CODE, saying what it would take.
3. Otherwise make the change and add or update tests under tests/tools/ that cover it. Use VERDICT: FIXED
   when it's done; ROOT CAUSE then says what was missing."""


def _tags(issue: dict) -> set[str]:
    return {(t[0] if isinstance(t, list) else str(t)).lower() for t in issue.get("tags") or []}


def _section(text: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.+?)(?=^\s*(?:VERDICT|ROOT CAUSE|CHANGE|TEST|RISK):|\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def ask_claude(worktree: Path, issue: dict, notes: str) -> dict:
    runner = str(TOOLS / "run-tests.sh")
    request = "request" in _tags(issue)
    prompt = PROMPT.format(ref=issue["ref"], subject=issue["subject"], description=issue.get("description") or "",
                           notes=notes, runner=runner, origin=ORIGIN_REQUEST if request else ORIGIN_BUG,
                           steps=STEPS_REQUEST if request else STEPS_BUG)
    allowed = ["Read", "Edit", "Write", "Grep", "Glob", "TodoWrite", f"Bash({runner}:*)", f"Bash({runner})",
               "Bash(git diff:*)", "Bash(git status:*)", "Bash(git log:*)", "Bash(git show:*)"]
    cmd = [CLAUDE, "-p", prompt, "--output-format", "json", "--max-turns", str(CLAUDE_MAX_TURNS),
           "--permission-mode", "acceptEdits", "--allowedTools", *allowed,
           "--disallowedTools", "WebFetch", "WebSearch", "--strict-mcp-config", "--no-session-persistence"]
    env = {**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    p = subprocess.run(cmd, cwd=worktree, capture_output=True, text=True, timeout=CLAUDE_TIMEOUT, env=env)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError(f"Claude Code didn't return a result (exit {p.returncode}): {(p.stderr or p.stdout)[-800:]}")
    text = out.get("result") or ""
    verdict = (_section(text, "VERDICT").split() or ["CANNOT_FIX"])[0].upper().strip("*`")
    return {"verdict": verdict, "text": text, "turns": out.get("num_turns"), "error": out.get("is_error"),
            "subtype": out.get("subtype"), "seconds": round((out.get("duration_ms") or 0) / 1000)}


def _new_worktree(ref: int, base: str) -> Path:
    path = WORK / f"issue-{ref}"
    branch = f"fix/issue-{ref}"
    if path.exists():
        git("worktree", "remove", "--force", str(path), check=False)
        shutil.rmtree(path, ignore_errors=True)
    git("worktree", "prune")
    git("branch", "-D", branch, check=False)
    git("worktree", "add", "-q", "-b", branch, str(path), base)
    return path


def _drop_worktree(ref: int, keep_branch: bool = True) -> None:
    path = WORK / f"issue-{ref}"
    git("worktree", "remove", "--force", str(path), check=False)
    shutil.rmtree(path, ignore_errors=True)
    git("worktree", "prune", check=False)
    if not keep_branch:
        git("branch", "-D", f"fix/issue-{ref}", check=False)


def _history_notes(t: Taiga, issue: dict) -> str:
    """Earlier attempts and your comments, so a retry knows what was tried and what you said."""
    hist = t.call("GET", f"/history/issue/{issue['id']}?type=comment") or []
    comments = [h for h in hist if (h.get("comment") or "").strip() and not h.get("delete_comment_date")]
    if not comments:
        return ""
    lines = [f"- {h.get('user', {}).get('name', '?')}: {h['comment'][:1500]}" for h in comments[-6:]]
    return "\nComments on the issue so far (newest last; follow any instructions from the owner):\n" + "\n".join(lines) + "\n"


def fix(t: Taiga, issue: dict) -> None:
    ref = issue["ref"]
    state = load_state()
    today = dt.date.today().isoformat()
    runs = state.setdefault("runs", {})
    if runs.get(today, 0) >= MAX_FIXES_PER_DAY:
        return                                                  # picked up again tomorrow
    off = drift()
    if off:
        t.move(issue, "Needs you", "**Self-fix paused:** the code running on the server isn't the same as `luna-live` "
               f"({len(off)} file(s) differ, e.g. `{off[0]}`). A fix made on `luna-live` would undo that newer "
               "code. Push the current code from the PC (`deploy/selffix/sync-live.sh`), then move this back to "
               "*Ready for fix*.")
        return
    runs[today] = runs.get(today, 0) + 1
    state["runs"] = dict(list(runs.items())[-7:])
    save_state(state)

    base = git("rev-parse", BRANCH)
    t.move(issue, "Fixing", f"Claude Code is working on this (attempt {runs[today]} of {MAX_FIXES_PER_DAY} today), "
                            f"on `luna-live` @ `{base[:10]}`.")
    wt = _new_worktree(ref, base)
    try:
        before = baseline(base, wt)
        res = ask_claude(wt, issue, _history_notes(t, issue))
        verdict, text = res["verdict"], res["text"]
        git("add", "-A", cwd=wt)
        changed = [line for line in git("diff", "--cached", "--name-only", cwd=wt).splitlines() if line]
        stats = git("diff", "--cached", "--stat", cwd=wt)
        meta = f"\n\n<sub>Claude Code: {res['turns']} turns, {res['seconds']} s, {res['subtype']}.</sub>"

        if verdict == "NOT_CODE":
            t.move(issue, "Needs you", "## Claude Code: not a code bug\n\n" + text[-6000:] + meta)
            _drop_worktree(ref, keep_branch=False)
            return
        if verdict != "FIXED" or not changed:
            t.move(issue, "Fix failed", "## Claude Code couldn't fix this\n\n" + (text[-6000:] or "(no answer)") + meta
                   + "\n\nAdd a comment with a hint and move it back to *Ready for fix* to retry.")
            _drop_worktree(ref, keep_branch=False)
            return
        outside = [f for f in changed if not f.startswith(ALLOWED_PATHS)]
        if outside:
            t.move(issue, "Fix failed", "## Fix rejected\nIt changed files outside `server/` and `tests/`: "
                   + ", ".join(f"`{f}`" for f in outside) + meta)
            _drop_worktree(ref, keep_branch=False)
            return

        after = run_tests(wt)
        new_fail = sorted(set(after["failed"]) - set(before.get("failed", [])))
        fixed_now = sorted(set(before.get("failed", [])) - set(after["failed"]))
        if after["crashed"] or new_fail:
            why = "the test run crashed" if after["crashed"] else f"{len(new_fail)} test(s) that passed before now fail"
            t.move(issue, "Fix failed", f"## Fix rejected: {why}\n" + "".join(f"- `{n}`\n" for n in new_fail[:30])
                   + f"\n```\n{after['tail'][-2500:]}\n```\n\nClaude Code's notes:\n\n{text[-3000:]}{meta}")
            _drop_worktree(ref, keep_branch=False)
            return

        git("-c", "user.name=Luna self-fix", "-c", "user.email=selffix@luna.local", "commit", "-q", "-m",
            f"Fix self-health #{ref}: {issue['subject'][:80]}\n\n{_section(text, 'ROOT CAUSE')}", cwd=wt)
        sha = git("rev-parse", "HEAD", cwd=wt)
        diff = git("show", "--format=", sha, cwd=wt)
        t.attach(issue, f"fix-issue-{ref}-{sha[:10]}.diff", diff.encode(), "Proposed fix (Claude Code)")
        shown = diff if len(diff) < 12000 else diff[:12000] + "\n… (truncated; the full diff is attached)"
        body = [
            "## Fix ready: review and approve",
            f"**Root cause:** {_section(text, 'ROOT CAUSE') or '—'}",
            f"**Change:** {_section(text, 'CHANGE') or '—'}",
            f"**Regression test:** {_section(text, 'TEST') or '—'}",
            f"**Risk:** {_section(text, 'RISK') or '—'}",
            "",
            f"**Tests:** {after['ran']} ran · no new failures"
            + (f" · already failing before (unchanged): {len(after['failed'])}" if after["failed"] else "")
            + (f" · now passing: {', '.join(fixed_now[:5])}" if fixed_now else ""),
            f"**Commit:** `{sha[:10]}` on branch `fix/issue-{ref}` (based on `luna-live` @ `{base[:10]}`)",
            "",
            "```", stats.strip("\n"), "```",
            "",
            "```diff", shown, "```",
            "",
            "**To deploy:** move this issue to **Approved** (or tell Luna “approve self-health #%d”). It is merged "
            "into `luna-live`, rebuilt and health-checked, and rolled back automatically if Luna doesn't come "
            "back healthy. **To discard:** *Won't fix*. **To redo:** comment what to change and move it to "
            "*Ready for fix*." % ref,
            meta,
        ]
        t.move(issue, "Fix ready", "\n".join(body))
        _drop_worktree(ref)                                     # the branch keeps the commit
    except Exception as exc:  # noqa: BLE001
        log(f"#{ref} fix error: {exc}")
        t.move(issue, "Fix failed", f"## The self-fix worker hit an error\n```\n{str(exc)[-2500:]}\n```\n"
                                    "Move it back to *Ready for fix* to retry.")
        _drop_worktree(ref, keep_branch=False)


# ── deploying ────────────────────────────────────────────────────────────────

def _container_health() -> str:
    return sh("docker", "inspect", "-f", "{{.State.Health.Status}}", "luna", check=False).strip() or "missing"


def wait_healthy(seconds: int = 300) -> tuple[bool, str]:
    started = sh("docker", "inspect", "-f", "{{.State.StartedAt}}", "luna", check=False).strip()
    deadline = time.time() + seconds
    status = "unknown"
    while time.time() < deadline:
        time.sleep(10)
        status = _container_health()
        if status == "healthy":
            try:
                with urllib.request.urlopen(HEALTH_URL, timeout=10) as r:
                    if r.status == 200:
                        return True, f"healthy (container started {started})"
            except Exception as exc:  # noqa: BLE001
                status = f"health endpoint: {exc}"
        if status == "unhealthy":
            break
    logs = sh("docker", "logs", "--tail", "60", "luna", check=False, timeout=30)
    return False, f"{status}\n{logs[-3000:]}"


def _prune_backups() -> None:
    files = sorted(BACKUPS.glob("server-*.tgz"))
    for old in files[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)


def deploy(rev: str, label: str) -> tuple[bool, str]:
    """Put `rev`'s server/ live. On an unhealthy start, put the previous code and image back."""
    sha = git("rev-parse", rev)
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUPS / f"server-{label}-{stamp}.tgz"
    sh("tar", "-C", str(SRC), "--exclude=__pycache__", "--exclude=*.bak*", "-czf", str(backup), *EXPORT, *EXPORT_FILES)
    sh("docker", "tag", "luna-local:latest", "luna-local:rollback-selffix")
    stage = HOME / f"stage-{stamp}"
    stage.mkdir()
    try:
        blob = subprocess.run(["git", f"--git-dir={REPO}", "archive", sha, *EXPORT, *EXPORT_FILES], capture_output=True,
                              check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            tar.extractall(stage, filter="data")
        (stage / "server" / ".revision").write_text(sha + "\n", encoding="utf-8")
        for top in EXPORT:                                   # *.bak* hand backups on the server are kept
            (SRC / top).mkdir(parents=True, exist_ok=True)
            sh("rsync", "-a", "--delete", "--exclude=__pycache__", "--exclude=*.bak*", f"{stage}/{top}/", f"{SRC}/{top}/")
        for name in EXPORT_FILES:
            shutil.copyfile(stage / name, SRC / name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    log(f"deploy {sha[:10]} ({label}): building")
    try:
        sh("docker", "compose", "build", "luna", cwd=APP, timeout=1800)
        sh("docker", "compose", "up", "-d", "luna", cwd=APP, timeout=300)
        ok, detail = wait_healthy()
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, str(exc)
    if ok:
        _prune_backups()
        log(f"deploy {sha[:10]}: {detail}")
        return True, detail
    log(f"deploy {sha[:10]} failed, rolling back: {detail[:300]}")
    for top in EXPORT:
        for path in (SRC / top).rglob("*"):                  # put the old files back, keep *.bak*
            if path.is_file() and ".bak" not in path.name:
                path.unlink()
    sh("tar", "-C", str(SRC), "-xzf", str(backup))
    sh("docker", "tag", "luna-local:rollback-selffix", "luna-local:latest")
    sh("docker", "compose", "up", "-d", "--force-recreate", "luna", cwd=APP, timeout=300)
    back, back_detail = wait_healthy()
    return False, f"{detail}\n\nRollback: {'healthy again' if back else 'STILL UNHEALTHY: ' + back_detail[:800]}"


def approve(t: Taiga, issue: dict) -> None:
    ref = issue["ref"]
    branch = f"fix/issue-{ref}"
    if not git("rev-parse", "--verify", "-q", branch, check=False):
        t.move(issue, "Fix failed", f"There's no fix branch `{branch}` to deploy. Move it to *Ready for fix* first.")
        return
    off = drift()
    if off:
        t.move(issue, "Needs you", "**Not deployed:** the code running on the server isn't the same as `luna-live` "
               f"({len(off)} file(s) differ, e.g. `{off[0]}`), so this fix would undo newer code. Push the current "
               "code from the PC (`deploy/selffix/sync-live.sh`), then move this back to *Ready for fix*.")
        return
    t.move(issue, "Deploying", "Approved. Merging into `luna-live` and deploying…")
    previous = git("rev-parse", BRANCH)
    tmp = WORK / f"merge-{ref}"
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        git("worktree", "add", "-q", "--detach", str(tmp), previous)
        merged = subprocess.run(["git", "-c", "user.name=Luna self-fix", "-c", "user.email=selffix@luna.local",
                                 "merge", "--no-ff", "-q", "-m", f"Merge self-fix #{ref}", branch],
                                cwd=tmp, capture_output=True, text=True)
        if merged.returncode != 0:
            t.move(issue, "Fix failed", "The fix no longer merges cleanly into `luna-live` (it changed since). "
                   f"Move it to *Ready for fix* to redo it on the current code.\n```\n{merged.stdout[-1500:]}\n```")
            return
        new = git("rev-parse", "HEAD", cwd=tmp)
    finally:
        git("worktree", "remove", "--force", str(tmp), check=False)
        shutil.rmtree(tmp, ignore_errors=True)
    git("update-ref", f"refs/heads/{BRANCH}", new, previous)
    ok, detail = deploy(new, f"issue-{ref}")
    if ok:
        git("branch", "-D", branch, check=False)
        t.move(issue, "Watching", f"## Deployed\n`luna-live` is now `{new[:10]}`; Luna came back {detail}.\n\n"
                                  "Luna watches for the problem for 24 h and closes this if it doesn't come back.")
    else:
        git("update-ref", f"refs/heads/{BRANCH}", previous, new)
        t.move(issue, "Fix failed", f"## Deploy failed: rolled back\n`luna-live` is back at `{previous[:10]}`.\n"
                                    f"```\n{detail[-3500:]}\n```")


# ── main ─────────────────────────────────────────────────────────────────────

def once(t: Taiga, recover: bool = False) -> None:
    t.load()
    for status in ("Deploying", "Fixing") if recover else ():  # interrupted by a restart: say so, don't redo
        for issue in t.issues(status):
            t.move(issue, "Fix failed", f"The self-fix worker restarted while this was *{status}*. "
                                        "Check Luna is healthy, then move it to *Ready for fix* or *Approved* again.")
    for issue in t.issues("Approved"):
        approve(t, issue)
    for issue in t.issues("Ready for fix")[:1]:                 # one at a time; the next pass takes the next
        fix(t, issue)


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "once"
    if cmd == "check":
        off = drift()
        print("running code == luna-live" if not off else f"{len(off)} file(s) differ:\n" + "\n".join(off[:50]))
        return 1 if off else 0
    if cmd == "deploy":
        rev = sys.argv[2] if len(sys.argv) > 2 else BRANCH
        ok, detail = deploy(rev, "manual")
        print(("OK " if ok else "FAILED ") + detail)
        return 0 if ok else 1
    t = Taiga()
    if cmd == "once":
        once(t)
        return 0
    if cmd == "loop":
        log("self-fix worker started")
        recover = True
        while True:
            try:
                once(t, recover)
                recover = False
            except Exception as exc:  # noqa: BLE001
                log(f"pass failed: {exc}")
            time.sleep(POLL)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())

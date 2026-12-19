# Self-health: problems Luna finds in herself

Luna notices her own failures, files a detailed ticket for each one, and sends the ones caused by code
to Claude Code on the server. Claude Code finds the cause, writes the fix and a regression test, and runs
the tests. Nothing is deployed until you approve it; if Luna doesn't come back healthy after the
deploy, it's rolled back automatically.

Board: **Taiga → Luna Self-Health**
(https://my-server.my-tailnet.ts.net:9443/project/luna-self-health/issues)

## The pipeline

```
 Luna (container)                         Taiga: luna-self-health           my-server: luna-selffix
 ───────────────                          ───────────────────────           ──────────────────────────
 tool raises / ERROR logged / HTTP 500
   → fingerprint, count, redact
   → data/self_health.db
 threshold crossed ───────────────────▶  code bug   → Ready for fix ────▶  worktree of luna-live
                                          outside    → Needs you            Claude Code: cause, fix, test
                                          unclear    → New                  tests offline in luna-local image
                                                                     ◀────  Fix ready  (diff + tests on the issue)
                                                                            Needs you  (not a code bug)
                                                                            Fix failed (couldn't / broke tests)
 you: move it to Approved (or tell Luna) ─▶ Approved ─────────────────▶  merge → luna-live, build, health-check
                                                                     ◀────  Watching   (healthy)
                                                                            Fix failed (rolled back)
 no recurrence for 24 h ──────────────▶  Done
 it comes back ───────────────────────▶  reopened (Ready for fix / Needs you) with the new traceback
```

## What gets reported

| Signal | Where it's caught | Files a ticket when |
|---|---|---|
| A tool raises an exception | `tool_runner/executor.py` (`self_health.capture_exception`) | code bug: twice in 24 h |
| An ERROR log line from `server.*`, `luna.*` | log handler installed in `server/main.py` | code bug: twice in 24 h |
| A request crashes (HTTP 500) | `uvicorn.error` logger | code bug: the first time |
| A scheduled job fails | `apscheduler` logger | code bug: twice in 24 h |
| Outside problems (Ollama down, sign-in expired, rate limits, disk full…) | same | 3 times in 24 h |

Library chatter (for example chromadb telemetry) is ignored. Each problem has a **fingerprint**
(exception type + message with numbers/ids/strings blanked + the innermost frame in Luna's code), so
repeats update one ticket instead of opening new ones.

Every ticket has: what happened and where (`file:line in function()`), how often (total, last 24 h,
first/last seen), the classification and why, the error, the traceback, tool arguments by name (never
their values), the log lines from the same request, Luna's version (`server/.revision`) and the
fingerprint. Secrets are removed first: every token/password/key from settings, bearer tokens, `xox…`/
`ghp_…`/`sk-…` style tokens, `password=…` pairs, emails and long random strings.

Tags: `self-health`, `code` / `external` / `unknown`, `kind:tool|http|job|log`, `area:<tool or module>`,
and `auto-fix` on the ones sent to Claude Code.

## Statuses

| Status | Meaning | Who moves it |
|---|---|---|
| New | Unclear whether it's code. Move to *Ready for fix* to send it to Claude Code. | Luna |
| Needs you | Not something code can fix (credentials, outside service, config). The ticket says what to do. Closes itself 24 h after it stops. | Luna / worker |
| Ready for fix | Queued for Claude Code. | Luna, or you |
| Fixing | Claude Code is working on it. | worker |
| Fix ready | Root cause, change, test results and the diff are on the ticket (full diff attached). | worker |
| **Approved** | **You**: deploy this fix. | you, or Luna after you confirm in chat |
| Deploying | Merging into `luna-live`, building, health-checking. | worker |
| Watching | Live. Closes itself after 24 h without the problem. | worker |
| Fix failed | Claude Code couldn't fix it, the fix broke other tests, or the deploy was rolled back. Comment a hint and move it to *Ready for fix* to retry. | worker |
| Done / Won't fix | Closed. *Done* reopens if it comes back; *Won't fix* stays closed. | Luna / you |

In chat: "what's in self-health?", "show self-health #3", "approve self-health #3" (Luna asks you to
confirm before moving it). The work briefing puts *Fix ready*, *Needs you* and *Fix failed* tickets
in "Needs you first".

## The worker (my-server)

- Service: `systemctl --user status luna-selffix` · log: `/srv/luna/selffix/fixer.log`
- Code: `deploy/selffix/fixer.py` and `run-tests.sh`, installed in `/srv/luna/selffix/bin/`
- Repo: `/srv/luna/selffix/luna.git`, branch **`luna-live`** = what runs in production.
  Fix branches are `fix/issue-<ref>`.
- Claude Code: `~/.local/bin/claude`, signed in as the server user. Runs with
  `--permission-mode acceptEdits` and only these tools: Read, Edit, Write, Grep, Glob, the test runner,
  and read-only `git diff/status/log/show`. No web access, no MCP servers, no other shell commands.
- Guard rails: one fix at a time; at most 6 attempts a day (`SELFFIX_MAX_PER_DAY`); 80 turns and 40 min
  per attempt; changes only under `server/` and `tests/` (anything else is rejected); the whole
  `tests/tools` suite must not gain failures compared with `luna-live` before the change; tests run
  offline (`--network none`, read-only code, throwaway data dir) in the `luna-local` image.
- It refuses to fix or deploy when the code running on the server isn't `luna-live` (for example after
  a deploy from the PC that wasn't pushed). The ticket goes to *Needs you* and says so.
- Deploy: backs up `src/server` to `selffix/backups/` (last 5 kept), tags the running image
  `luna-local:rollback-selffix`, exports `server/` and the UI folders the image copies (`interfaces/desktop/src/renderer`, `interfaces/desktop/resources`) from `luna-live` into `src/`, writes
  `server/.revision`, builds and starts, then waits for Docker's healthcheck and `/api/system/health`.
  If Luna isn't healthy within 5 minutes, it puts the old code and image back and `luna-live` back
  where it was.

```bash
python3 /srv/luna/selffix/bin/fixer.py check    # running code == luna-live?
python3 /srv/luna/selffix/bin/fixer.py once     # one pass now
python3 /srv/luna/selffix/bin/fixer.py deploy   # deploy luna-live with health check + rollback
systemctl --user stop luna-selffix                               # pause the worker
```

## Deploying from the PC (changed)

Fixes Luna deploys on the server have to reach `E:\Luna` before the next deploy from the PC, or that
deploy would undo them. So deploy from the PC with:

```bash
deploy/selffix/sync-live.sh --deploy     # Git Bash, in E:\Luna
```

It (1) applies fixes from the server's `luna-live` that you don't have yet to your working files,
(2) snapshots your working files into the local `luna-live` branch (your current branch, index and
files are left alone), (3) pushes it to the server, and (4) runs the server's deploy with health check
and rollback. Without `--deploy` it only does 1–3.

## Settings

| Setting (`.env`) | Default | |
|---|---|---|
| `self_health_enabled` | `true` | turn the monitor off |
| `self_health_project` | `luna-self-health` | Taiga project slug |

Luna's Taiga account (`taiga_username`) is a member of the project. The worker logs in with the same
account, read from the server's `.env`.

## Safety notes

- The ticket text (error messages, log lines) is shown to Claude Code. Error messages can contain text
  from outside (a web page, an email subject). That's why Claude Code has no web, shell or deploy
  access, its changes are limited to `server/` and `tests/`, and every fix waits for your approval
  with the diff in front of you.
- Data is never sent along: tool arguments are recorded by name only, and secrets are stripped.
- Turn it all off: `self_health_enabled=false` in `.env` and `systemctl --user disable --now luna-selffix`.

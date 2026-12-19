# Taiga: Luna's local issue tracker

[Taiga](https://taiga.io) is an open-source project tracker (issues, user stories, tasks, sprints)
that runs on your own machine. Luna reads tickets from it, comments on them and moves them
between statuses, so the bugfix workflow (ticket, fix, tests, PR) works without a cloud account.

Taiga runs on the CPU in Docker and needs about 1 to 2 GB of RAM while it is on.

## 1. Run Taiga

```bash
git clone --depth 1 https://github.com/taigaio/taiga-docker.git
cd taiga-docker
```

Before starting it, edit two files:

- `.env`: replace `SECRET_KEY`, `POSTGRES_PASSWORD`, `RABBITMQ_PASS` and `RABBITMQ_ERLANG_COOKIE`
  with long random values, and set `ENABLE_TELEMETRY=False`.
- `docker-compose.yml`: change the gateway's port from `"9000:80"` to `"127.0.0.1:9000:80"`,
  so only this PC can reach Taiga.

Then start it and create an admin:

```bash
docker compose up -d
./taiga-manage.sh createsuperuser
```

Open http://127.0.0.1:9000, sign in, and create a project. Its slug is in the URL,
for example `http://127.0.0.1:9000/project/luna-bugs/`.

## 2. Give Luna a user

Create a separate Taiga user for Luna and add it to the project as a member. Luna can only see
and change what that user can, which also makes Luna's comments easy to spot.

Add to `.env`:

```ini
taiga_base_url=http://127.0.0.1:9000
taiga_username=luna
taiga_password=...
taiga_project=luna-bugs
```

`luna doctor` checks that Taiga is reachable and that the sign-in works.

## What Luna can do

| Tool | What it does | Asks first |
|---|---|---|
| `taiga_search` | Find issues, stories and tasks by text | no |
| `taiga_get_item` | Read `#12` with its last five comments | no |
| `taiga_comment` | Comment on an item | yes |
| `taiga_set_status` | Move an item, e.g. to "In progress" or "Closed" | yes |
| `taiga_create_issue` | Create an issue | yes |

The bugfix workflow takes `taiga_ref`: it reads that ticket for context and, after the fix is
committed and tests pass, comments on the ticket with the branch, the changed files and the PR link.

Every call goes to the audit log with the project, the reference and the outcome. The session
token stays in memory only. Errors say what went wrong: not configured, sign-in failed,
missing permission, not found, rate limited, or Taiga not running.

Claude Desktop can use the same tools through the `luna-taiga` MCP server
(`python -m server.mcp.server_taiga`).

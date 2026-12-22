import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Phoenix")
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from server.models.database import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _utc_naive(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


class _Patched:
    """Freeze the clock and time zone, and stub every external source unless a test overrides it."""

    def __init__(self, **overrides):
        from server.services.channels import messages_brief
        from server.services.work_integrations import slack, jira
        from server.services.hud import widgets
        from server.plugins.github import client as github
        self.patches = [
            mock.patch.object(widgets, "_local_now", return_value=NOW),
            mock.patch.object(widgets, "_tz", return_value=TZ),
            mock.patch.object(widgets, "google_events", mock.AsyncMock(return_value=([], "off"))),
            mock.patch.object(messages_brief, "brief_gmail", mock.AsyncMock(
                return_value=messages_brief.SourceBrief("Gmail", False, note="Gmail isn't connected to Luna."))),
            mock.patch.object(slack, "is_configured", return_value=False),
            mock.patch.object(jira, "is_configured", return_value=False),
            mock.patch("server.services.work_integrations.work_briefing._github",
                       mock.AsyncMock(side_effect=lambda now: _section("github", "off", note="GitHub isn't connected."))),
        ]
        targets = {"google_events": (widgets, "google_events"), "brief_gmail": (messages_brief, "brief_gmail"),
                   "slack_search": (slack, "search_messages"), "jira_search": (jira, "search_issues"),
                   "github_search": (github, "search_issues")}
        for name, value in overrides.items():
            if name == "slack_configured":
                self.patches.append(mock.patch.object(slack, "is_configured", return_value=value))
            elif name == "jira_configured":
                self.patches.append(mock.patch.object(jira, "is_configured", return_value=value))
            elif name == "real_github":
                self.patches = [p for p in self.patches if getattr(p, "attribute", "") != "_github"]
                self.patches.append(mock.patch.object(github, "is_connected", return_value=True))
            else:
                obj, attr = targets[name]
                self.patches.append(mock.patch.object(obj, attr, value))

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


def _section(source, status, items=(), note=""):
    from server.services.work_integrations.work_briefing import Section
    return Section(source, status, list(items), note)


def _run(db=None, **kw):
    from server.services.work_integrations.work_briefing import work_briefing
    return asyncio.run(work_briefing(db, **kw))


class BriefingTests(unittest.TestCase):
    def test_everything_disconnected_still_answers_with_fixes(self):
        with _Patched():
            out = _run(_db())
        self.assertIn("Briefing for Monday December 14, 9:00 AM — next 24 h", out)
        self.assertIn("nothing urgent from the connected sources", out)
        self.assertIn("Sources: Tasks ✓ (nothing)", out)
        self.assertIn("- Gmail not connected: Gmail isn't connected to Luna.", out)
        self.assertIn("- Slack not connected", out)
        self.assertIn("- Jira not connected", out)

    def test_ranks_meeting_soon_and_overdue_task_first(self):
        from server.models.database import Task
        db = _db()
        db.add(Task(title="File taxes", due_date=_utc_naive(NOW - timedelta(days=3)), priority="high"))
        db.add(Task(title="Buy milk", due_date=_utc_naive(NOW + timedelta(hours=5))))
        db.add(Task(title="Done thing", due_date=_utc_naive(NOW - timedelta(days=1)), completed=True))
        db.add(Task(title="Next month", due_date=_utc_naive(NOW + timedelta(days=30))))
        db.commit()
        events = [
            {"title": "Standup", "start": (NOW + timedelta(minutes=30)).isoformat(),
             "end": (NOW + timedelta(minutes=45)).isoformat(), "link": "https://meet/x"},
            {"title": "1:1", "start": (NOW + timedelta(hours=6)).isoformat(), "end": (NOW + timedelta(hours=7)).isoformat()},
            {"title": "Already over", "start": (NOW - timedelta(hours=2)).isoformat(),
             "end": (NOW - timedelta(hours=1)).isoformat()},
        ]
        with _Patched(google_events=mock.AsyncMock(return_value=(events, "ok"))):
            out = _run(db)
        first = out.split("**Needs you first**")[1].split("\n\n")[0]
        lines = [line for line in first.splitlines() if line.startswith("- ")]
        self.assertTrue(lines[0].startswith("- Calendar: [Standup](https://meet/x) — 9:30 AM (in 30 min)"))
        self.assertIn("File taxes — overdue by 3 days", lines[1])
        self.assertNotIn("Buy milk", first)                       # due later today, normal priority: not "first"
        self.assertIn("- Buy milk — due 2:00 PM", out)
        self.assertNotIn("Done thing", out)
        self.assertNotIn("Next month", out)
        self.assertNotIn("Already over", out)
        self.assertIn("**Calendar** (2)", out)

    def test_github_review_requests_rank_above_own_prs_and_dedupe(self):
        pr = {"number": 7, "title": "Fix login", "repo": "me/app", "is_pr": True, "draft": False,
              "user": "bob", "updated": (NOW - timedelta(hours=3)).isoformat(), "url": "https://gh/me/app/pull/7"}
        mine = dict(pr, number=9, title="My change", url="https://gh/me/app/pull/9")
        issue = dict(pr, number=3, title="Crash", is_pr=False, url="https://gh/me/app/issues/3")

        async def search(q, limit):
            if "review-requested" in q:
                return [pr]
            if "assignee" in q:
                return [issue, pr]                                   # the PR again: shown once
            return [mine]

        with _Patched(real_github=True, github_search=search), \
                mock.patch("server.config.reload_settings"):
            out = _run(_db(), sources=["github"])
        self.assertEqual(out.count("https://gh/me/app/pull/7"), 2)    # once in "first", once in the section
        first = out.split("**Needs you first**")[1].split("\n\n")[0]
        self.assertLess(first.index("Fix login"), first.index("Crash"))
        self.assertNotIn("My change", first)
        self.assertIn("review requested · PR · updated 3 h ago", out)

    def test_github_error_message_is_passed_through(self):
        from server.plugins.github import client as github

        async def boom(q, limit):
            raise github.GitHubError("suspended", "The GitHub account this token belongs to is suspended.")

        with _Patched(real_github=True, github_search=boom), \
                mock.patch("server.config.reload_settings"):
            out = _run(_db(), sources=["github", "tasks"])
        self.assertIn("- GitHub unavailable: The GitHub account this token belongs to is suspended.", out)

    def test_one_source_crashing_or_hanging_does_not_sink_the_rest(self):
        from server.services.work_integrations import work_briefing

        async def hang():
            await asyncio.sleep(5)

        with _Patched(google_events=mock.AsyncMock(side_effect=RuntimeError("kaboom"))), \
                mock.patch.object(work_briefing, "SOURCE_TIMEOUT", 0.05), \
                mock.patch.object(work_briefing, "_gmail", hang):
            out = _run(_db())
        self.assertIn("Calendar unavailable: Calendar failed: kaboom", out)
        self.assertIn("Gmail unavailable: Gmail didn't answer within 0.05s.", out)
        self.assertIn("Tasks ✓", out)

    def test_slack_bot_token_gets_a_clear_explanation(self):
        with _Patched(slack_configured=True,
                      slack_search=mock.AsyncMock(side_effect=RuntimeError("Slack API error: not_allowed_token_type"))):
            out = _run(_db(), sources=["slack"])
        self.assertIn("needs a user token (xoxp-…)", out)

    def test_slack_and_jira_items(self):
        msgs = [{"channel": "eng", "user": "ann", "text": "can you look at\nthe deploy?", "permalink": "https://s/1"}]
        issues = [{"key": "OPS-1", "summary": "DB down", "status": "In Progress", "priority": "Highest",
                   "url": "https://j/OPS-1"},
                  {"key": "OPS-2", "summary": "Docs", "status": "To Do", "priority": "Low", "url": "https://j/OPS-2"}]
        with _Patched(slack_configured=True, slack_search=mock.AsyncMock(return_value=msgs),
                      jira_configured=True, jira_search=mock.AsyncMock(return_value=issues)):
            out = _run(_db(), sources=["slack", "jira"])
        first = out.split("**Needs you first**")[1].split("\n\n")[0]
        self.assertIn("Jira: [OPS-1 DB down](https://j/OPS-1) — In Progress · highest (highest priority)", first)
        self.assertIn("Slack: [#eng](https://s/1) — ann: can you look at the deploy? (message to you)", first)
        self.assertNotIn("OPS-2", first)
        self.assertIn("OPS-2 Docs", out)

    def test_gmail_items(self):
        from server.services.channels.messages_brief import Item, SourceBrief
        brief = SourceBrief("Gmail", True, [Item("Ann", 3, "Invoice"), Item("Bob", 1, "Lunch?")], "Unread in the last 2 days (4).")
        with _Patched(brief_gmail=mock.AsyncMock(return_value=brief)):
            out = _run(_db(), sources=["gmail"])
        self.assertIn("**Gmail** (2) — Unread in the last 2 days (4).", out)
        self.assertIn("- Ann — 3 unread · Invoice", out)

    def test_unknown_sources_fall_back_to_all_and_hours_clamped(self):
        with _Patched():
            out = _run(_db(), sources=["myspace"], hours=9999)
        self.assertIn("next 168 h", out)
        self.assertIn("Jira not connected", out)


class TaigaBriefingTests(unittest.TestCase):
    def test_blocked_and_high_priority_tickets_come_first(self):
        from server.services.work_integrations import taiga
        found = [
            {"ref": 4, "subject": "Docs typo", "status": "New", "priority": "Low", "severity": "Minor",
             "blocked": False, "updated": (NOW - timedelta(hours=2)).isoformat(), "url": "https://t/4"},
            {"ref": 2, "subject": "Login loop", "status": "In progress", "priority": "High", "severity": "Normal",
             "blocked": False, "updated": NOW.isoformat(), "url": "https://t/2"},
            {"ref": 7, "subject": "Waiting on API", "status": "New", "priority": "Normal", "severity": "Normal",
             "blocked": True, "updated": NOW.isoformat(), "url": "https://t/7"},
        ]
        with _Patched(), mock.patch.object(taiga, "is_configured", return_value=True), \
                mock.patch.object(taiga, "open_items", mock.AsyncMock(return_value=found)):
            out = _run(_db(), sources=["taiga"])
        first = out.split("**Needs you first**")[1].split("\n\n")[0]
        lines = [line for line in first.splitlines() if line.startswith("- ")]
        self.assertTrue(lines[0].startswith("- Taiga: [#7 Waiting on API](https://t/7)"))
        self.assertIn("(blocked)", lines[0])
        self.assertIn("[#2 Login loop](https://t/2) — In progress · high", lines[1])
        self.assertEqual(len(lines), 2)
        self.assertIn("**Taiga** (3)", out)
        self.assertIn("- [#4 Docs typo](https://t/4) — New · updated 2 h ago", out)

    def test_lunas_own_problems_that_wait_on_you_come_first(self):
        from server.services.work_integrations import taiga
        work = [{"ref": 4, "subject": "Docs typo", "status": "New", "priority": "Low", "severity": "Minor",
                 "blocked": False, "updated": NOW.isoformat(), "url": "https://t/4"}]
        own = [{"ref": 9, "subject": "[analyze_data] KeyError: 'region'", "status": "Fix ready", "url": "https://t/s9"},
               {"ref": 8, "subject": "[web_search] ConnectError", "status": "Needs you", "url": "https://t/s8"},
               {"ref": 7, "subject": "[memory] ValueError", "status": "Fixing", "url": "https://t/s7"}]

        async def open_items(project="", max_results=20):
            return own if project == "luna-self-health" else work

        from server.config import settings
        with _Patched(), mock.patch.object(taiga, "is_configured", return_value=True), \
                mock.patch.object(settings, "self_health_enabled", True), \
                mock.patch.object(settings, "self_health_project", "luna-self-health"), \
                mock.patch.object(taiga, "default_project", return_value="luna-bugs"), \
                mock.patch.object(taiga, "open_items", open_items):
            out = _run(_db(), sources=["taiga"])
        first = out.split("**Needs you first**")[1].split("\n\n")[0]
        lines = [line for line in first.splitlines() if line.startswith("- ")]
        self.assertIn("[Luna #9 [analyze_data] KeyError: 'region'](https://t/s9)", lines[0])
        self.assertIn("(Luna's fix is ready: approve to deploy)", lines[0])
        self.assertIn("(Luna can't fix this herself)", lines[1])
        self.assertEqual(len(lines), 2)                  # "Fixing" is in hand; it's listed, not flagged
        self.assertNotIn("Luna #7", out)

    def test_unreachable_taiga_says_so(self):
        from server.services.work_integrations import taiga
        with _Patched(), mock.patch.object(taiga, "is_configured", return_value=True), \
                mock.patch.object(taiga, "open_items", mock.AsyncMock(
                    side_effect=taiga.TaigaError("Can't reach Taiga at http://127.0.0.1:9000 (ConnectError). Is it running?"))):
            out = _run(_db(), sources=["taiga"])
        self.assertIn("- Taiga unavailable: Can't reach Taiga at http://127.0.0.1:9000", out)


class TaigaOpenItemsTests(unittest.TestCase):
    def test_lists_open_items_with_priority_names_and_public_links(self):
        import httpx
        from server.services.work_integrations import taiga
        seen = []

        def handler(request):
            seen.append(request)
            path = request.url.path
            if path.endswith("/auth"):
                return httpx.Response(200, json={"auth_token": "tok"})
            if path.endswith("/projects/by_slug"):
                return httpx.Response(200, json={"id": 1, "priorities": [{"id": 3, "name": "High"}],
                                                 "severities": [{"id": 5, "name": "Critical"}]})
            if path.endswith("/issues"):
                return httpx.Response(200, json=[{"ref": 2, "subject": "Bug", "priority": 3, "severity": 5,
                                                  "is_blocked": True, "modified_date": "2026-12-14T10:00:00Z",
                                                  "status_extra_info": {"name": "New"}}])
            return httpx.Response(200, json=[])

        real = httpx.AsyncClient
        with mock.patch.multiple(taiga.settings, taiga_base_url="http://127.0.0.1:9000", taiga_username="luna",
                                 taiga_password="pw", taiga_project="luna-bugs",
                                 taiga_public_url="https://board.example:9443"), \
                mock.patch.object(taiga, "reload_settings"), mock.patch.object(taiga, "_audit"), \
                mock.patch.dict(taiga._session, {"token": "", "at": 0.0}), \
                mock.patch.object(taiga.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)):
            out = asyncio.run(taiga.open_items())
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["priority"], out[0]["severity"], out[0]["blocked"]), ("High", "Critical", True))
        self.assertEqual(out[0]["url"], "https://board.example:9443/project/luna-bugs/issue/2")
        listing = [r for r in seen if r.url.path.endswith("/issues")][0]
        self.assertEqual(listing.url.params["status__is_closed"], "false")
        self.assertTrue(str(listing.url).startswith("http://127.0.0.1:9000/api/v1/"))


class SlackTokenTests(unittest.TestCase):
    def test_search_uses_user_token_and_everything_else_the_bot(self):
        from server.services.work_integrations import slack
        with mock.patch.multiple(slack.settings, slack_bot_token="xoxb-bot", slack_user_token="xoxp-user"), \
                mock.patch.object(slack, "reload_settings"):
            self.assertEqual(slack._headers(search=True)["Authorization"], "Bearer xoxp-user")
            self.assertEqual(slack._headers()["Authorization"], "Bearer xoxb-bot")
        with mock.patch.multiple(slack.settings, slack_bot_token="xoxb-bot", slack_user_token=""), \
                mock.patch.object(slack, "reload_settings"):
            self.assertEqual(slack._headers(search=True)["Authorization"], "Bearer xoxb-bot")


class JiraClientTests(unittest.TestCase):
    def _client(self, handler):
        import httpx
        real = httpx.AsyncClient
        return mock.patch("server.services.work_integrations.jira.httpx.AsyncClient",
                          lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    def _configured(self):
        from server.config import settings
        return mock.patch.multiple(settings, jira_base_url="https://acme.atlassian.net", jira_email="a@b.c",
                                   jira_api_token="tok", create=True)

    def test_search_uses_search_jql_endpoint_and_returns_priority(self):
        import httpx
        from server.services.work_integrations import jira
        seen = []

        def handler(request):
            seen.append(request.url)
            return httpx.Response(200, json={"issues": [{"key": "OPS-1", "fields": {
                "summary": "DB down", "status": {"name": "Open"}, "priority": {"name": "High"}}}]})

        with self._configured(), mock.patch("server.services.work_integrations.jira.reload_settings"), self._client(handler):
            out = asyncio.run(jira.search_issues("assignee = currentUser()"))
        self.assertEqual(seen[0].path, "/rest/api/3/search/jql")
        self.assertIn("priority", seen[0].params["fields"])
        self.assertEqual(out[0]["priority"], "High")
        self.assertEqual(out[0]["url"], "https://acme.atlassian.net/browse/OPS-1")

    def test_errors_say_what_to_fix(self):
        import httpx
        from server.services.work_integrations import jira
        cases = {401: "check jira_email and jira_api_token", 404: "wasn't found in Jira", 429: "rate limit",
                 400: "Jira couldn't run that: bad JQL"}
        for code, expected in cases.items():
            def handler(request, code=code):
                return httpx.Response(code, json={"errorMessages": ["bad JQL"]})

            with self.subTest(code=code), self._configured(), mock.patch("server.services.work_integrations.jira.reload_settings"), \
                    self._client(handler):
                with self.assertRaises(jira.JiraError) as cm:
                    asyncio.run(jira.search_issues("x"))
                self.assertIn(expected, str(cm.exception))


if __name__ == "__main__":
    unittest.main()

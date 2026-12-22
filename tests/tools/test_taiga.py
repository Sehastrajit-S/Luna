"""Taiga connector: reads, approved writes, audit entries, and errors that say what went wrong."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from tests.tools import _bootstrap  # noqa: F401

BASE = "http://taiga.test"
REAL_CLIENT = httpx.AsyncClient


class FakeTaiga:
    """Just enough of Taiga's REST API: auth, resolver, issues, history, statuses, search."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.logins = 0
        self.revoke_next = False
        self.fail: dict[str, int] = {}          # path -> status code to return
        self.issue = {"id": 501, "ref": 12, "subject": "Discount is wrong", "version": 3,
                      "status_extra_info": {"name": "New"}, "modified_date": "2026-12-05T10:00:00Z",
                      "assigned_to_extra_info": {"full_name_display": "Sam"}, "description": "50 at 20% gives -950"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        body = json.loads(request.content) if request.content else {}
        self.requests.append((request.method, path, body))
        if path in self.fail:
            return httpx.Response(self.fail[path], json={"_error_message": "nope"})
        if path == "/auth":
            if body.get("password") != "pw":
                return httpx.Response(400, json={"_error_message": "Username or password does not matches user."})
            self.logins += 1
            return httpx.Response(200, json={"auth_token": f"tok{self.logins}"})
        if request.headers.get("authorization") != f"Bearer tok{self.logins}" or self.revoke_next:
            self.revoke_next = False
            return httpx.Response(401, json={"detail": "Invalid token"})
        if path == "/projects/by_slug":
            return httpx.Response(200, json={"id": 7, "slug": request.url.params["slug"]})
        if path == "/resolver":
            if request.url.params["ref"] == "12":
                return httpx.Response(200, json={"project": 7, "issue": 501})
            return httpx.Response(404, json={"_error_message": "Not found."})
        if path == "/issues/501" and request.method == "GET":
            return httpx.Response(200, json=self.issue)
        if path == "/issues/501" and request.method == "PATCH":
            if body.get("version") != self.issue["version"]:
                return httpx.Response(400, json={"_error_message": "The version doesn't match"})
            self.issue["version"] += 1
            return httpx.Response(200, json=self.issue)
        if path == "/issues" and request.method == "POST":
            return httpx.Response(201, json={**self.issue, "id": 502, "ref": 13, "subject": body["subject"]})
        if path == "/history/issue/501":
            return httpx.Response(200, json=[
                {"comment": "", "user": {"username": "sam"}, "created_at": "1"},
                {"comment": "Seen on checkout", "user": {"full_name_display": "Sam"}, "created_at": "2"},
                {"comment": "deleted", "user": {}, "created_at": "3", "delete_comment_date": "4"},
            ])
        if path == "/issue-statuses":
            return httpx.Response(200, json=[{"id": 1, "name": "New", "order": 1},
                                             {"id": 4, "name": "Closed", "order": 4}])
        if path == "/search":
            return httpx.Response(200, json={"issues": [self.issue], "userstories": [
                {"ref": 3, "subject": "Discounts", "modified_date": "2026-12-01T00:00:00Z"}], "tasks": []})
        return httpx.Response(404, json={})


class TaigaTestCase(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.work_integrations import taiga

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.audit_path = Path(tmp.name) / "audit.jsonl"
        self.fake = FakeTaiga()
        taiga._session.update(token="", at=0.0)
        real = REAL_CLIENT
        patches = [
            mock.patch.multiple(taiga.settings, taiga_base_url=BASE, taiga_username="luna",
                                taiga_password="pw", taiga_project="shop"),
            mock.patch.object(taiga, "reload_settings", lambda: None),
            mock.patch("server.services.work_integrations.jira.reload_settings", lambda: None),
            mock.patch("server.services.work_integrations.slack.reload_settings", lambda: None),
            mock.patch("server.plugins.github.client.reload_settings", lambda: None),
            mock.patch.multiple(taiga.settings, jira_base_url="", slack_bot_token=""),
            mock.patch("server.services.access.audit_log.AUDIT_PATH", self.audit_path),
            mock.patch("httpx.AsyncClient",
                       side_effect=lambda **kw: real(transport=httpx.MockTransport(self.fake.handler), **kw)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.taiga = taiga

    def audit(self) -> list[dict]:
        if not self.audit_path.exists():
            return []
        return [json.loads(line) for line in self.audit_path.read_text(encoding="utf-8").splitlines()]


class ReadTests(TaigaTestCase):
    def test_get_item_resolves_the_ref_and_keeps_only_real_comments(self) -> None:
        item = asyncio.run(self.taiga.get_item("#12"))
        self.assertEqual((item["kind"], item["ref"], item["status"], item["assignee"]), ("issue", 12, "New", "Sam"))
        self.assertEqual(item["url"], f"{BASE}/project/shop/issue/12")
        self.assertEqual([c["text"] for c in item["comments"]], ["Seen on checkout"])
        self.assertEqual(self.audit()[-1]["tool"], "get_item")
        self.assertEqual(self.audit()[-1]["args"], {"project": "shop", "ref": 12})

    def test_search_merges_issues_and_stories_newest_first(self) -> None:
        items = asyncio.run(self.taiga.search_items("discount"))
        self.assertEqual([(i["kind"], i["ref"]) for i in items], [("issue", 12), ("story", 3)])

    def test_refs_can_name_their_project(self) -> None:
        self.assertEqual(self.taiga.parse_ref("billing#7"), ("billing", 7))
        self.assertEqual(self.taiga.parse_ref(" #7 "), ("shop", 7))
        self.assertEqual(self.taiga.parse_ref("12"), ("shop", 12))
        self.assertEqual(self.taiga.parse_ref("q4-2026#12"), ("q4-2026", 12))
        with self.assertRaises(self.taiga.TaigaNotFoundError):
            self.taiga.parse_ref("seven")

    def test_signs_in_once_and_again_only_when_the_token_is_revoked(self) -> None:
        asyncio.run(self.taiga.get_item("12"))
        asyncio.run(self.taiga.get_item("12"))
        self.assertEqual(self.fake.logins, 1)
        self.fake.revoke_next = True
        asyncio.run(self.taiga.get_item("12"))
        self.assertEqual(self.fake.logins, 2)


class WriteTests(TaigaTestCase):
    def test_comment_sends_the_current_version(self) -> None:
        out = asyncio.run(self.taiga.add_comment("#12", "Fixed in luna-fix-discount"))
        self.assertTrue(out["ok"])
        patch = [b for m, p, b in self.fake.requests if m == "PATCH"][0]
        self.assertEqual(patch, {"comment": "Fixed in luna-fix-discount", "version": 3})
        self.assertEqual((self.audit()[-1]["tool"], self.audit()[-1]["risk"]), ("add_comment", "risky"))

    def test_set_status_matches_names_and_lists_choices_when_wrong(self) -> None:
        out = asyncio.run(self.taiga.set_status("#12", "closed"))
        self.assertEqual(out["status"], "Closed")
        with self.assertRaises(self.taiga.TaigaNotFoundError) as ctx:
            asyncio.run(self.taiga.set_status("#12", "Shipped"))
        self.assertIn("New, Closed", str(ctx.exception))

    def test_create_issue(self) -> None:
        out = asyncio.run(self.taiga.create_issue("Tax rounding"))
        self.assertEqual(out["ref"], 13)
        post = [b for m, p, b in self.fake.requests if m == "POST" and p == "/issues"][0]
        self.assertEqual(post["project"], 7)

    def test_writes_ask_for_approval(self) -> None:
        from server.services.tool_runner.tool_registry import RiskLevel, TOOL_REGISTRY as TOOLS
        for name in ("taiga_comment", "taiga_set_status", "taiga_create_issue"):
            self.assertEqual(TOOLS[name].risk, RiskLevel.RISKY, name)
        for name in ("taiga_search", "taiga_get_item"):
            self.assertEqual(TOOLS[name].risk, RiskLevel.SAFE, name)


class ErrorTests(TaigaTestCase):
    def test_each_failure_has_its_own_kind(self) -> None:
        t = self.taiga
        cases = [("/resolver", 403, t.TaigaPermissionError), ("/resolver", 429, t.TaigaRateLimitError),
                 ("/resolver", 502, t.TaigaError)]
        for path, code, error in cases:
            self.fake.fail = {path: code}
            with self.assertRaises(error):
                asyncio.run(t.get_item("#12"))
        self.fake.fail = {}
        with self.assertRaises(t.TaigaNotFoundError):
            asyncio.run(t.get_item("#99"))
        self.assertEqual(self.audit()[-1]["status"], "error")

    def test_wrong_password_and_missing_settings(self) -> None:
        with mock.patch.object(self.taiga.settings, "taiga_password", "bad"):
            with self.assertRaises(self.taiga.TaigaAuthError) as ctx:
                asyncio.run(self.taiga.get_item("#12"))
        self.assertNotIn("bad", str(ctx.exception))                        # no secrets in errors
        with mock.patch.object(self.taiga.settings, "taiga_base_url", ""):
            with self.assertRaises(self.taiga.TaigaNotConfiguredError):
                asyncio.run(self.taiga.get_item("#12"))

    def test_taiga_down_is_reported_as_unreachable(self) -> None:
        def down(request):
            raise httpx.ConnectError("refused")

        real = REAL_CLIENT
        with mock.patch("httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(down), **kw)):
            with self.assertRaises(self.taiga.TaigaError) as ctx:
                asyncio.run(self.taiga.get_item("#12"))
        self.assertIn("Is it running?", str(ctx.exception))

    def test_every_taiga_tool_runs_through_the_tool_layer(self) -> None:
        from server.services.tool_runner.executor import _execute_tool_call
        calls = {
            "taiga_search": ({"text": "discount"}, lambda o: o[0]["ref"] == 12),
            "taiga_get_item": ({"ref": "#12"}, lambda o: o["subject"] == "Discount is wrong"),
            "taiga_comment": ({"ref": "#12", "text": "On it"}, lambda o: o["ok"]),
            "taiga_set_status": ({"ref": "#12", "status": "Closed"}, lambda o: o["status"] == "Closed"),
            "taiga_create_issue": ({"subject": "Tax rounding"}, lambda o: o["ref"] == 13),
        }
        for tool, (args, check) in calls.items():
            out = json.loads(asyncio.run(_execute_tool_call({"tool": tool, "args": args}, None, 0)))
            self.assertTrue(check(out), (tool, out))

    def test_tool_layer_returns_a_structured_error(self) -> None:
        from server.services.tool_runner.executor import _execute_tool_call
        with mock.patch.object(self.taiga.settings, "taiga_password", "bad"):
            out = asyncio.run(_execute_tool_call({"tool": "taiga_get_item", "args": {"ref": "#12"}}, None, 0))
        self.assertEqual(json.loads(out)["error"], "auth")


class WorkflowTests(TaigaTestCase):
    def test_workflow_reads_the_ticket_and_reports_back(self) -> None:
        from server.services.work_integrations import enterprise_workflow as wf

        ctx = asyncio.run(wf._collect_context({"taiga_ref": "#12"}, "discount bug", ""))
        self.assertEqual([s.status for s in ctx["steps"] if s.name.startswith("taiga")], ["ok"], ctx["steps"])
        self.assertIn("Taiga ticket", ctx["text"])
        self.assertIn("50 at 20% gives -950", ctx["text"])

        step = asyncio.run(wf._report_to_taiga("#12", "luna-fix-discount", "fix: discount", ["pricing.py"],
                                               "python -m unittest", {"url": "https://github.com/o/r/pull/5"}))
        self.assertEqual(step.status, "ok", step.detail)
        comment = [b for m, p, b in self.fake.requests if m == "PATCH"][0]["comment"]
        self.assertIn("`pricing.py`", comment)
        self.assertIn("https://github.com/o/r/pull/5", comment)


if __name__ == "__main__":
    unittest.main()

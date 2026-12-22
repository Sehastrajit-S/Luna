"""My day's Google tasks: every list, dates as plain days, checking off, and clear errors."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from tests.tools import _bootstrap  # noqa: F401

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.apps.tasks import router as tasks_router
from server.apps.tasks import google_tasks
from server.services.workspace_integrations.base import WorkspaceIntegrationError


class GoogleTasksTests(unittest.TestCase):
    def setUp(self) -> None:
        google_tasks._cache = None
        app = FastAPI()
        app.include_router(tasks_router.router)
        self.client = TestClient(app)
        self.audit = patch.object(google_tasks, "record_audit").start()
        self.request = patch.object(google_tasks, "_request", new_callable=AsyncMock).start()
        self.addCleanup(patch.stopall)

    async def _google(self, method, url, provider, params=None, json_body=None):
        if url.endswith("/lists"):
            return {"items": [{"id": "A", "title": "Mine"}, {"id": "B", "title": "Work"}]}
        if "/lists/A/" in url:
            if not params.get("pageToken"):
                return {"items": [{"id": "1", "title": " Pay rent ", "due": "2026-12-12T00:00:00.000Z"}], "nextPageToken": "p2"}
            return {"items": [{"id": "2", "title": ""}, {"id": "3", "title": "Done", "status": "completed"}]}
        return {"items": [{"id": "4", "title": "Call Sam"}]}

    def test_lists_open_tasks_from_every_list_and_page(self) -> None:
        self.request.side_effect = self._google
        tasks = self.client.get("/api/tasks/google").json()["tasks"]
        self.assertEqual([(t["title"], t["list_name"], t["due"]) for t in tasks],
                         [("Pay rent", "Mine", "2026-12-12"), ("Call Sam", "Work", None)])
        calls = self.request.await_count
        self.client.get("/api/tasks/google")
        self.assertEqual(self.request.await_count, calls, "a second look within a minute uses what was read")

    def test_complete_patches_google_and_reads_again(self) -> None:
        google_tasks._cache = (float("inf"), [])
        self.request.return_value = {}
        r = self.client.post("/api/tasks/google/A/1/complete")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.request.await_args.args[0], "PATCH")
        self.assertTrue(self.request.await_args.args[1].endswith("/lists/A/tasks/1"))
        self.assertEqual(self.request.await_args.kwargs["json_body"], {"status": "completed"})
        self.assertIsNone(google_tasks._cache)
        self.assertEqual(self.audit.call_args.args[0], "google_tasks.complete")

    def test_odd_ids_never_reach_google(self) -> None:
        self.assertEqual(self.client.post("/api/tasks/google/A/a%3Fb/complete").status_code, 400)
        self.request.assert_not_awaited()

    def test_errors_say_what_is_wrong(self) -> None:
        for text, code, kind in [
            ("google workspace access token is not configured", 409, "not_configured"),
            ("Google sign-in has expired or was revoked.", 401, "expired_token"),
            ("google API error 403: insufficient authentication scopes", 403, "missing_scope"),
            ("google API error 403: rateLimitExceeded", 429, "rate_limited"),
            ("google API error 404: not found", 404, "not_found"),
            ("google API error 500: oops", 502, "upstream"),
        ]:
            self.request.side_effect = WorkspaceIntegrationError(text)
            r = self.client.get("/api/tasks/google")
            self.assertEqual((r.status_code, r.json()["detail"]["kind"]), (code, kind), text)


if __name__ == "__main__":
    unittest.main()

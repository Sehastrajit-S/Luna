"""The ClearML plugin and plugin cards, against a simulated ClearML."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.plugins import manager
from server.plugins.clearml import client as clearml
from server.routers import plugins as routes

GOOD = json.dumps({"server": "https://clearml.test", "access_key": "AK", "secret_key": "SK"}, separators=(",", ":"))
real_client = httpx.AsyncClient


class ClearMLPluginTests(unittest.TestCase):
    def setUp(self):
        self.calls, self.valid = [], "t1"
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        clearml._tokens.clear()

        def answer(request):
            self.calls.append(request.url.path)
            if request.url.path == "/auth.login":
                ok = request.headers["authorization"] == "Basic QUs6U0s="
                return httpx.Response(200, json={"data": {"token": self.valid}}) if ok else httpx.Response(401, json={})
            if request.headers["authorization"] != f"Bearer {self.valid}":
                return httpx.Response(401, json={})
            if request.url.path == "/users.get_current_user":
                return httpx.Response(200, json={"data": {"user": {"name": "Test User"}}})
            return httpx.Response(200, json={"data": {"tasks": [
                {"id": "a", "name": "old", "status": "completed", "started": "2026-01-01T10:00:00+00:00", "completed": "2026-01-01T11:30:00+00:00"},
                {"id": "b", "name": "resnet", "status": "in_progress", "started": "2026-01-01T10:00:00", "runtime": {"progress": "64"}}]}})

        fake = lambda **kw: real_client(**kw, transport=httpx.MockTransport(answer))
        for target in (patch.object(clearml.httpx, "AsyncClient", fake), patch.object(manager, "DATA_DIR", Path(folder.name))):
            target.start()
            self.addCleanup(target.stop)
        app = FastAPI()
        app.include_router(routes.router)
        app.dependency_overrides[routes.require_local_token] = lambda: None
        self.http = TestClient(app)

    def connect(self, credential=GOOD):
        self.http.put("/api/plugins/clearml/installation")
        return self.http.put("/api/plugins/clearml/connection", json={"credential": credential})

    def test_connects_and_shows_jobs_running_first(self):
        self.assertEqual(self.connect().json()["account"], "Test User")
        items = self.http.get("/api/plugins/clearml/card").json()["items"]
        self.assertEqual([(i["title"], i["status"], i["percent"]) for i in items], [("resnet", "running", 64), ("old", "done", None)])
        self.assertEqual(items[1]["minutes"], 90)

    def test_signs_in_again_when_the_token_runs_out(self):
        self.connect()
        self.valid = "t2"
        self.assertEqual(self.http.get("/api/plugins/clearml/card").status_code, 200)
        self.assertEqual(self.calls.count("/auth.login"), 2)

    def test_wrong_or_missing_details_are_explained(self):
        self.assertIn("didn't accept", self.connect(GOOD.replace("SK", "NO")).json()["detail"])
        self.assertIn("access key", self.connect('{"server":"https://clearml.test"}').json()["detail"])
        self.assertIn("https://", self.connect(GOOD.replace("https://", "file://")).json()["detail"])

    def test_card_needs_a_connection_and_a_plugin_that_has_one(self):
        self.assertEqual(self.http.get("/api/plugins/clearml/card").status_code, 400)
        self.assertEqual(self.http.get("/api/plugins/github/card").status_code, 404)
        self.assertNotIn("secret_key\":", self.http.get("/api/plugins").text)


if __name__ == "__main__":
    unittest.main()

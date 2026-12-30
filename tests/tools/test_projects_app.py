"""Projects and roadmaps: edits, conflicts, Progress import, ticks, LeetCode."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.apps.projects import roadmaps, router as projects, store
from server.models.database import Base, Task, get_db

PROGRESS = [{"id": "p1", "title": "Thesis", "icon": "book", "deadline": "2027-01-10", "createdAt": "2026-12-01", "archived": False,
             "milestones": [{"id": "m1", "title": "Write", "tasks": [
                 {"id": "t1", "title": "Draft", "weight": 2, "dueDate": "2027-01-02", "priority": "high", "notes": "",
                  "subtasks": [{"id": "s1", "title": "Intro", "done": True}, {"id": "s2", "title": "Body", "progress": 25}]}]}]}]


class ProjectsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = mock.patch.object(store, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        app = FastAPI()
        app.include_router(projects.router)

        def db():
            with self.Session() as s:
                yield s
        app.dependency_overrides[get_db] = db
        self.c = TestClient(app)

    def test_edit_and_conflict(self):
        p = self.c.post("/api/projects", json={"title": "A"}).json()
        p["milestones"][0]["tasks"].append({"title": "x", "subtasks": [{"title": "y", "progress": 50}]})
        saved = self.c.put(f"/api/projects/{p['id']}", json=p).json()
        self.assertEqual(saved["rev"], 1)
        self.assertEqual(saved["milestones"][0]["tasks"][0]["subtasks"][0]["progress"], 50)
        self.assertEqual(self.c.put(f"/api/projects/{p['id']}", json=p).status_code, 409)   # an old page
        self.assertEqual(self.c.delete(f"/api/projects/{p['id']}").status_code, 204)
        self.assertEqual(self.c.get("/api/projects").json(), {"projects": []})

    def test_import_twice_adds_once(self):
        answers = {"/api/data": PROGRESS, "/api/quicktasks": [{"id": "q", "title": "Call bank", "progress": 100}],
                   "/api/roadmaps/state": {"done": {"neetcode": ["two-sum", "unknown"]}, "leetcode": {"username": "someone"}}}
        real = httpx.AsyncClient
        fake = lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answers[r.url.path])))
        with mock.patch.object(projects.httpx, "AsyncClient", fake):
            one = self.c.post("/api/projects/import", json={"url": "http://box:8892/"}).json()
            two = self.c.post("/api/projects/import", json={"url": "http://box:8892/"}).json()
        self.assertEqual(one, {"projects": 1, "tasks": 1, "roadmap_items": 1})
        self.assertEqual(two, {"projects": 0, "tasks": 0, "roadmap_items": 0})
        subs = self.c.get("/api/projects").json()["projects"][0]["milestones"][0]["tasks"][0]["subtasks"]
        self.assertEqual([s["progress"] for s in subs], [100, 25])
        self.assertTrue(self.Session().query(Task).one().completed)

    def test_bad_import_adds_nothing(self):
        r = self.c.post("/api/projects/import", json={"projects": [*PROGRESS, {"id": "bad"}]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.get("/api/projects").json(), {"projects": []})
        self.assertEqual(self.c.post("/api/projects/import", json={"url": "file:///etc/passwd"}).status_code, 400)

    def test_damaged_file_is_not_wiped(self):
        (self.root / "projects.json").write_text("{oops")
        with self.assertRaises(ValueError):
            self.c.post("/api/projects", json={"title": "A"})
        self.assertEqual((self.root / "projects.json").read_text(), "{oops")

    def test_ticks_and_leetcode(self):
        self.assertEqual(self.c.put("/api/roadmaps/neetcode/two-sum", json={"done": False}).json()["done"]["neetcode"], [])
        self.assertEqual(self.c.put("/api/roadmaps/neetcode/nope", json={"done": True}).status_code, 404)
        roadmaps.set_username("https://leetcode.com/u/someone/")
        solves = [{"titleSlug": "two-sum", "timestamp": "1000"}, {"titleSlug": "valid-anagram", "timestamp": "1000"}]
        real = httpx.AsyncClient
        fake = lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
            "data": {"matchedUser": {"username": "someone"}, "recentAcSubmissionList": solves}})))
        with mock.patch.object(roadmaps.httpx, "AsyncClient", fake):
            asyncio.run(roadmaps.sync(force=True))
        state = self.c.get("/api/roadmaps/state").json()
        self.assertEqual(state["done"]["neetcode"], ["valid-anagram"])     # unticked by hand stays unticked
        self.assertEqual(state["leetcode"]["username"], "someone")


if __name__ == "__main__":
    unittest.main()

"""Phase 3 of the memory plan: Luna keeps her memory right by herself, and you control all of it.

- Nightly audit (memory_manager/audit.py): junk and duplicates fixed, doubts on a "Luna isn't sure" list.
- Recall self-test (memory_manager/selftest.py): questions about the user, asked in temporary chats, scored;
  a bad score files a self-health ticket.
- Library controls: correct a memory, make it private, forget a conversation's memories, export everything.
"""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


def _db():
    from server.models.database import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _memory(db):
    from server.services.memory_manager import MemoryManager
    m = MemoryManager(db)
    m._embed = mock.AsyncMock(return_value=[])
    m._get_collection = mock.Mock(return_value=mock.Mock(count=mock.Mock(return_value=0)))
    return m


class AuditTests(unittest.TestCase):
    def test_fixes_what_it_is_sure_of_and_flags_the_rest(self):
        from server.models.database import Fact
        from server.services.memory_manager import audit
        db = _db()
        old = datetime.utcnow() - timedelta(days=90)
        rows = {
            "request": Fact(category="event", content="User asked Luna to play some music", memory_type="short"),
            "neutral": Fact(category="context", content="User felt neutral about the meeting setup", memory_type="short"),
            "short": Fact(category="preference", content="User likes jazz"),
            "full": Fact(category="preference", content="User likes jazz and lo-fi music while working"),
            "boston": Fact(category="personal", content="User lives in Boston", created_at=old),
            "denver": Fact(category="personal", content="User lives in Denver"),
            "mood": Fact(category="behavior", content="User often feels sad on Wednesdays", source="pattern_mining"),
            "active": Fact(category="behavior", content="User is usually active around 11pm", source="pattern_mining"),
            "allergy": Fact(category="health", content="User is allergic to cashews"),
            "told": Fact(category="health", content="User is allergic to penicillin", source="explicit"),
            "stale": Fact(category="preference", content="User is interested in instant ramen", updated_at=old,
                          created_at=old),
            "moment": Fact(category="personal", content="User asked Luna to open Chrome", memory_type="moment"),
        }
        db.add_all(rows.values())
        db.commit()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(audit, "REPORT_PATH", Path(tmp) / "audit.json"):
                report = audit.audit(db)
                saved = json.loads((Path(tmp) / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["checked"], 12)
        db.expire_all()
        on = {k: f.is_active for k, f in rows.items()}
        self.assertFalse(on["request"] or on["neutral"] or on["short"] or on["boston"])
        self.assertTrue(on["full"] and on["denver"] and on["mood"] and on["allergy"] and on["told"] and on["moment"])
        self.assertEqual(rows["short"].superseded_by, rows["full"].id)
        self.assertEqual(rows["boston"].superseded_by, rows["denver"].id)
        self.assertEqual(rows["mood"].review, audit.REASON_MOOD)
        self.assertIsNone(rows["active"].review)                     # a pattern, but not about mood
        self.assertEqual(rows["allergy"].review, audit.REASON_SENSITIVE)
        self.assertIsNone(rows["told"].review)                       # you said it: never doubted
        self.assertEqual(rows["stale"].review, audit.REASON_STALE)
        self.assertEqual(rows["denver"].review, audit.REASON_SENSITIVE)  # an inferred home is identity too
        self.assertEqual(len(report["flagged"]), 4)
        self.assertEqual(len(audit.audit(db, save=False)["flagged"]), 0)   # flagged once, not every night
        _memory(db).confirm_fact(rows["mood"].id)
        db.expire_all()
        self.assertIsNone(rows["mood"].review)
        self.assertEqual(rows["mood"].trust, "confirmed")


class SelfTestTests(unittest.TestCase):
    def setUp(self):
        from server.models.database import Fact
        self.db = _db()
        self.db.add_all([Fact(id=1, category="personal", content="User's name is Alex", source="explicit"),
                         Fact(id=2, category="preference", content="User wants white noise to sleep"),
                         Fact(id=3, category="context", content="User felt tired"),
                         Fact(id=4, category="health", content="User is allergic to dust", is_private=True)])
        self.db.commit()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "selftest.json"

    def test_picks_what_luna_should_know(self):
        from server.services.memory_manager.selftest import pick_facts
        self.assertEqual([f.id for f in pick_facts(self.db)], [1, 2])   # told first; no context, nothing private

    def test_questions_must_not_give_the_answer_away(self):
        from server.services.memory_manager.selftest import _parse_questions, pick_facts
        facts = pick_facts(self.db)
        raw = 'Sure: [{"n": 1, "q": "What is my name?", "keys": ["Alex"]}, {"n": 2, "q": "Do I use white noise?", ' \
              '"keys": ["white noise"]}, {"n": 9, "q": "?", "keys": ["x"]}, ' \
              '{"n": 2, "q": "What helps people sleep?", "keys": ["white noise"]}]'
        # Not the answer in the question, not a general question (that one gets a web search, not memory).
        self.assertEqual([t["q"] for t in _parse_questions(raw, facts)], ["What is my name?"])

    def test_a_self_test_turn_can_only_read(self):
        from server.services.conversation import read_only_turn
        from server.services.tool_runner.executor import execute_tool_call
        token = read_only_turn.active.set(True)
        try:
            self.assertFalse(read_only_turn.refuses("search_past_conversations"))
            out = asyncio.run(execute_tool_call({"tool": "spotify_play", "args": {"query": "white noise"}}, self.db, 1))
            self.assertIn("read-only", out)
        finally:
            read_only_turn.active.reset(token)
        self.assertFalse(read_only_turn.refuses("spotify_play"))

    def test_answer_check(self):
        from server.services.memory_manager.selftest import answered
        self.assertTrue(answered("Your name is Alex.", ["Alex"]))
        self.assertTrue(answered("White noise helps you sleep", ["white noise", "sleep"]))
        self.assertFalse(answered("I don't know your name yet.", ["Alex"]))
        self.assertFalse(answered("Rain sounds", ["white noise", "fan"]))

    def run_test(self, answers):
        from server.services.memory_manager import selftest
        questions = json.dumps([{"n": 1, "q": "What's my name?", "keys": ["Alex"]},
                                {"n": 2, "q": "What helps me fall asleep?", "keys": ["white noise"]}])
        with mock.patch("server.services.llm.ollama.complete", new=mock.AsyncMock(return_value=questions)), \
             mock.patch.object(selftest, "_ask", new=mock.AsyncMock(side_effect=[(a, None) for a in answers])), \
             mock.patch("server.services.diagnostics.self_health.report_problem") as report:
            result = asyncio.run(selftest.run(self.db, path=self.path))
        return result, report

    def test_a_run_is_scored_kept_and_a_bad_score_is_reported(self):
        from server.services.memory_manager import selftest
        result, report = self.run_test(["You're Alex.", "White noise, usually."])
        self.assertEqual((result["passed"], result["total"]), (2, 2))
        report.assert_not_called()
        self.assertFalse(selftest.due(path=self.path))
        result, report = self.run_test(["You're Alex.", "I'm not sure, maybe music?"])
        self.assertEqual(result["score"], 0.5)
        report.assert_called_once()
        title, details = report.call_args.args
        self.assertIn("1/2 recalled (was 100%)", title)
        self.assertIn("What helps me fall asleep?", details)
        self.assertEqual(len(selftest.history(self.path)), 2)

    def test_a_selftest_problem_is_filed_at_once(self):
        from server.services.diagnostics import self_health
        with tempfile.TemporaryDirectory() as tmp:
            self_health.reset_for_tests(Path(tmp) / "sh.db")
            with mock.patch.object(self_health.settings, "self_health_enabled", True):
                fp = self_health.report_problem("Memory recall test: 1/2 recalled", "details", source="memory_recall")
            row = self_health._row(fp)
            self.assertTrue(self_health.due(row))
            self.assertIn("self-test", self_health.describe(row))
            self_health.reset_for_tests(Path(tmp) / "closed.db")

    def test_temporary_chats_do_not_refresh_memories(self):
        from server.models.database import Fact
        old = datetime.utcnow() - timedelta(days=20)
        f = self.db.get(Fact, 2)
        f.updated_at = old
        self.db.commit()
        memory = _memory(self.db)
        asyncio.run(memory.retrieve_relevant("white noise sleep", strengthen=False))
        self.db.expire_all()
        self.assertEqual(self.db.get(Fact, 2).updated_at, old)
        asyncio.run(memory.retrieve_relevant("white noise sleep"))
        self.db.expire_all()
        self.assertGreater(self.db.get(Fact, 2).updated_at, old)


class ControlTests(unittest.TestCase):
    def test_first_person_and_you_become_memory_form(self):
        from server.services.memory_manager.profile import third_person
        cases = {"I sleep with white noise": "User sleeps with white noise",
                 "You often feel sad on Wednesdays": "User often feels sad on Wednesdays",
                 "Your name is Alex": "User's name is Alex", "I'm allergic to cashews": "User is allergic to cashews",
                 "My sister is Maya and she visits me": "User's sister is Maya and she visits them",
                 "I study at MIT": "User studies at MIT", "User likes jazz": "User likes jazz"}
        for said, stored in cases.items():
            self.assertEqual(third_person(said), stored)

    def test_library_controls(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from server.models.database import Conversation, Episode, Fact, Message, get_db
        from server.routers import knowledge

        db = _db()
        db.add_all([Conversation(id=7, summary="Talked about Candace"),
                    Message(conversation_id=7, role="user", content="Candace"),
                    Message(conversation_id=7, role="assistant", content="Who is Candace?"),
                    Episode(conversation_id=7, summary="Talked about Candace"),
                    Fact(id=1, category="personal", content="User's name is Candace", source_conversation_id=7),
                    Fact(id=2, category="personal", content="User mentioned Candace", source_conversation_id=7),
                    Fact(id=3, category="preference", content="User wants white noise to sleep", source="inferred",
                         review="Still true?")])
        db.commit()
        app = FastAPI()
        app.include_router(knowledge.router)
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)
        with mock.patch("server.services.memory_manager.MemoryManager._get_collection"), \
             mock.patch("server.services.memory_manager.MemoryManager._embed", new=mock.AsyncMock(return_value=[])), \
             mock.patch("server.services.memory_manager.MemoryManager.link_related"):
            r = client.patch("/api/knowledge/facts/3", json={"content": "I sleep with white noise every night"})
            self.assertEqual(r.json()["content"], "User sleeps with white noise every night")
            self.assertEqual(client.patch("/api/knowledge/facts/3", json={"private": True}).json()["private"], True)
            self.assertEqual(client.patch("/api/knowledge/facts/3", json={"content": "  "}).status_code, 400)
            forgotten = client.post("/api/knowledge/conversations/7/forget").json()["forgotten"]
        self.assertEqual(sorted(forgotten), ["User mentioned Candace", "User's name is Candace"])
        db.expire_all()
        f3 = db.get(Fact, 3)
        self.assertEqual((f3.source, f3.review, f3.is_private), ("explicit", None, True))
        self.assertEqual({db.get(Fact, i).trust for i in (1, 2)}, {"forgotten"})
        conv = db.get(Conversation, 7)
        self.assertIsNone(conv.summary)
        self.assertEqual(conv.learned_count, 2)                     # not learned from again
        self.assertEqual(db.query(Episode).count(), 0)

        with tempfile.TemporaryDirectory() as tmp:
            from server.services.knowledge import store
            store.use_path(Path(tmp) / "knowledge.db")
            try:
                export = client.get("/api/knowledge/memory/export")
            finally:
                store.use_path(Path(tmp) / "closed.db")
        self.assertIn("attachment", export.headers["content-disposition"])
        body = export.json()
        self.assertEqual(len(body["memories"]), 3)
        self.assertEqual({m["id"]: m["trust"] for m in body["memories"]}[1], "forgotten")
        self.assertIn("profile", body)


if __name__ == "__main__":
    unittest.main()

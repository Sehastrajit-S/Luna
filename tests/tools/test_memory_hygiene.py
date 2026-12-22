"""Memory hygiene: what Luna saves about the user must be what the user said, current, and never test data.

Each test is a bug that put wrong facts in the real memory:
- a one-word message "Candace" was saved as the user's name;
- the activity miner kept "most active around 3pm", "... 5pm", "... 11pm" side by side;
- an eval run against the live backend saved its test sentences (a dog, an allergy) as the user's facts.
"""
import asyncio
import unittest
from datetime import datetime, timedelta
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker


def _sessions():
    from server.models.database import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


class NameTests(unittest.TestCase):
    def test_a_name_counts_only_when_the_user_says_it_is_theirs(self):
        from server.services.memory_manager.fact_extractor import names_self
        for said in ("my name is Alex", "I'm Alex", "call me Alex", "hi, this is Alex", "My name's Alex"):
            self.assertTrue(names_self("Alex", said), said)
        for said in ("Candace", "can you text Candace", "Candace is coming over", "I'm tired"):
            self.assertFalse(names_self("Candace", said), said)

    def test_name_lookup_ignores_a_bare_name(self):
        from server.services.memory_manager import fact_extractor
        convo = "User: Candace\nLuna: Nearest coffee: Dutch Bros."
        with mock.patch.object(fact_extractor.ollama, "complete", new=mock.AsyncMock(return_value="Candace")):
            self.assertIsNone(asyncio.run(fact_extractor.extract_user_name(convo)))

    def test_extractor_drops_a_name_fact_the_user_did_not_give(self):
        from server.services.memory_manager import fact_extractor
        reply = ('[{"category": "personal", "content": "User\'s name is Candace", "quote": "Candace", '
                 '"confidence": 0.9, "importance": 0.95, "memory_type": "long"},'
                 ' {"category": "preference", "content": "User wants white noise to sleep", '
                 '"quote": "white noise to sleep", "confidence": 0.9, "importance": 0.6, "memory_type": "long"}]')
        memory = mock.Mock(store_fact=mock.AsyncMock(return_value=1))
        convo = "User: Candace\nLuna: Hi!\nUser: I want white noise to sleep"
        with mock.patch.object(fact_extractor.ollama, "complete", new=mock.AsyncMock(return_value=reply)):
            asyncio.run(fact_extractor.extract_facts_from_conversation(convo, mock.Mock(), 1, memory))
        saved = [c.args[0] for c in memory.store_fact.await_args_list]
        self.assertEqual(saved, ["User wants white noise to sleep"])


class PatternTests(unittest.TestCase):
    def test_a_new_peak_hour_replaces_the_old_one(self):
        from server.models.database import Fact, StateEvent
        from server.services.scheduler import jobs

        Session = _sessions()
        db = Session()
        db.add(Fact(category="behavior", content="User is most active around 3pm", source="pattern_mining", is_active=True))
        db.add(Fact(category="behavior", content="User often feels sad on Wednesdays", source="pattern_mining", is_active=True))
        db.add(Fact(category="preference", content="User wants white noise to sleep", source="inferred", is_active=True))
        now = datetime.utcnow()
        for i in range(30):
            db.add(StateEvent(timestamp=now - timedelta(hours=i), hour=23, day_of_week=0, emotion="neutral",
                              inferred_state="active"))
        db.commit()

        async def store_fact(self, content, category, **kw):
            s = Session()
            s.add(Fact(category=category, content=content, source=kw.get("source", "inferred"), is_active=True))
            s.commit()
            s.close()
            return 1

        with mock.patch.object(jobs, "SessionLocal", Session), \
             mock.patch("server.services.memory_manager.MemoryManager.store_fact", new=store_fact):
            jobs.mine_behavioral_patterns()
        db = Session()
        active = {f.content for f in db.query(Fact).filter(Fact.is_active.is_(True))}
        self.assertIn("User is most active around 11pm", active)
        self.assertIn("User is frequently active late at night", active)
        self.assertNotIn("User is most active around 3pm", active)            # no longer true: retired
        self.assertNotIn("User often feels sad on Wednesdays", active)        # not seen in the last 30 days
        self.assertIn("User wants white noise to sleep", active)              # other memories untouched


class ForgetTests(unittest.TestCase):
    def test_forgetting_a_fact_also_clears_summaries_that_name_it(self):
        from server.models.database import Fact
        from server.services.memory_manager import MemoryManager

        db = _sessions()()
        db.add(Fact(id=88, category="relationship", content="Quillon is the user's 4-year-old dog", is_active=True))
        db.add(Fact(id=99, category="preference", content="User wants white noise to sleep", is_active=True))
        db.commit()
        col = mock.Mock()
        col.get.return_value = {"ids": ["fact_88", "conv_138", "conv_140"],
                                "documents": ["Quillon is the user's 4-year-old dog", "Facts: Quillon is 4 years old.",
                                              "Facts: user asked about the weather."],
                                "metadatas": [{"type": "fact"}, {"type": "conversation"}, {"type": "conversation"}]}
        m = MemoryManager(db)
        with mock.patch.object(m, "_get_collection", return_value=col):
            self.assertEqual(m.forget_fact(88), "Quillon is the user's 4-year-old dog")
            self.assertEqual(col.delete.call_args.kwargs["ids"], ["fact_88", "conv_138"])   # not the unrelated summary
            col.reset_mock()
            m.forget_fact(99)                                   # no names in it: only its own vector goes
            self.assertEqual(col.delete.call_args.kwargs["ids"], ["fact_99"])
        self.assertFalse(db.get(Fact, 88).is_active)
        self.assertIsNone(m.forget_fact(12345))


class EvalTrafficTests(unittest.TestCase):
    def test_the_live_backend_refuses_eval_requests(self):
        from fastapi.testclient import TestClient
        from server.config import settings
        from server.main import app

        client = TestClient(app)
        r = client.get("/api/system/health", headers={"X-Luna-Eval": "1"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["kind"], "eval_on_live")
        with mock.patch.object(settings, "accept_eval_traffic", True):
            self.assertNotEqual(client.get("/api/system/health", headers={"X-Luna-Eval": "1"}).status_code, 409)
        self.assertNotEqual(client.get("/api/system/health").status_code, 409)


if __name__ == "__main__":
    unittest.main()

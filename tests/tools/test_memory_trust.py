"""Phase 1 of the memory plan: Luna learns from every conversation and doesn't believe guesses.

- Said outright is used at once; inferred identity/health/people facts wait for a yes or a second mention;
  inferred interests wait to come up on another day (memory_manager/trust.py).
- Luna asks once about a waiting fact; yes confirms it, no forgets it (memory_manager/confirm.py).
- A conversation that goes quiet is learned from once, whatever its length (chat_background).
"""
import asyncio
import unittest
from datetime import datetime, timedelta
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
    m._embed = mock.AsyncMock(return_value=[])          # no vector store in tests: duplicates match by words
    m._get_collection = mock.Mock(return_value=mock.Mock(count=mock.Mock(return_value=0)))
    return m


class TrustRuleTests(unittest.TestCase):
    def test_said_outright_versus_inferred(self):
        from server.services.memory_manager.trust import is_stated, sentence_of
        for said in ("I'm allergic to cashews", "btw my sister is Maya", "Actually I love jazz", "call me Alex",
                     "No, I live in Denver now", "I'm allergic to cashews, can you find a recipe?"):
            self.assertTrue(is_stated(said), said)
        for said in ("how do I make instant ramen", "can you play jazz", "Candace", "what's good near Denver?",
                     "remind Maya about dinner"):
            self.assertFalse(is_stated(said), said)
        # The extractor often quotes part of a sentence; the whole sentence decides.
        self.assertEqual(sentence_of("allergic to cashews", "hey. Btw I'm allergic to cashews! ok"),
                         "Btw I'm allergic to cashews")

    def test_what_waits(self):
        from server.services.memory_manager.trust import CANDIDATE, UNCONFIRMED, initial_trust
        cases = [
            ("User is allergic to cashews", "health", "long", False, UNCONFIRMED),
            ("User's name is Candace", "personal", "long", False, UNCONFIRMED),
            ("User has a dog named Quillon", "relationship", "long", False, UNCONFIRMED),
            ("User lives in Denver", "personal", "long", False, UNCONFIRMED),
            ("User is interested in instant ramen", "preference", "long", False, CANDIDATE),
            ("User likes lo-fi music", "personal", "long", False, CANDIDATE),
            ("User is allergic to cashews", "health", "long", True, None),          # said outright
            ("User likes lo-fi music", "preference", "long", True, None),
            ("User is eating pasta", "personal", "moment", False, None),           # moments never wait
            ("User feels stressed about the deadline", "context", "short", False, None),
            ("User is working on a PV paper", "goal", "long", False, None),
        ]
        for content, category, kind, stated, want in cases:
            self.assertEqual(initial_trust(content, category, kind, stated), want, content)


class WaitingFactTests(unittest.TestCase):
    def setUp(self):
        from server.models.database import Conversation
        self.db = _db()
        for i in (1, 2):
            self.db.add(Conversation(id=i))
        self.db.commit()
        self.memory = _memory(self.db)

    def store(self, content, category, conv, trust, source="inferred"):
        return asyncio.run(self.memory.store_fact(content, category, conv, 0.8, source=source, trust=trust))

    def fact(self, fid):
        from server.models.database import Fact
        self.db.expire_all()
        return self.db.get(Fact, fid)

    def test_an_inferred_allergy_is_not_used_until_backed_up_in_another_conversation(self):
        fid = self.store("User is allergic to cashews", "health", 1, "unconfirmed")
        f = self.fact(fid)
        self.assertFalse(f.is_active)
        self.assertEqual(f.trust, "unconfirmed")
        self.assertNotIn("User is allergic to cashews", self.memory.get_core_facts())
        self.assertEqual(self.store("User is allergic to cashews", "health", 1, "unconfirmed"), fid)
        self.assertFalse(self.fact(fid).is_active)                      # same conversation: still one mention
        self.store("User is allergic to cashews", "health", 2, "unconfirmed")
        f = self.fact(fid)
        self.assertTrue(f.is_active)
        self.assertIsNone(f.trust)
        self.assertIsNone(f.expires_at)

    def test_saying_it_outright_promotes_at_once(self):
        fid = self.store("User's name is Alex", "personal", 1, "unconfirmed")
        self.store("User's name is Alex", "personal", 1, None, source="explicit")
        f = self.fact(fid)
        self.assertTrue(f.is_active)
        self.assertEqual(f.source, "explicit")
        self.assertIn("User's name is Alex", self.memory.get_core_facts())

    def test_an_interest_needs_another_day(self):
        fid = self.store("User is interested in instant ramen", "preference", 1, "candidate")
        self.store("User is interested in instant ramen", "preference", 2, "candidate")
        self.assertFalse(self.fact(fid).is_active)                      # same day, even in another chat
        self.fact(fid).created_at = datetime.utcnow() - timedelta(days=1)
        self.db.commit()
        self.store("User is interested in instant ramen", "preference", 2, "candidate")
        self.assertTrue(self.fact(fid).is_active)

    def test_waiting_facts_expire_and_forgetting_ends_the_wait(self):
        fid = self.store("User has a dog named Quillon", "relationship", 1, "unconfirmed")
        self.assertGreater(self.fact(fid).expires_at, datetime.utcnow() + timedelta(days=29))
        self.memory.forget_fact(fid)
        f = self.fact(fid)
        self.assertFalse(f.is_active)
        self.assertEqual(f.trust, "forgotten")
        # Forgotten for good: the same guess again starts a new wait, it doesn't revive the old one.
        self.assertNotEqual(self.store("User has a dog named Quillon", "relationship", 2, "unconfirmed"), fid)


class AskOnceTests(unittest.TestCase):
    def setUp(self):
        from server.models.database import Conversation
        self.db = _db()
        self.db.add(Conversation(id=1))
        self.db.commit()
        self.memory = _memory(self.db)
        from server.services.memory_manager import confirm
        confirm._offers.clear()
        self.confirm = confirm
        self.fid = asyncio.run(self.memory.store_fact("User is allergic to cashews", "health", 1, 0.8,
                                                      trust="unconfirmed"))

    def ask(self, reply):
        block, fid = self.confirm.question_block(self.db)
        self.assertEqual(fid, self.fid)
        self.assertIn("should I remember that you're allergic to cashews", block)
        return self.confirm.note_asked(self.db, fid, reply)

    def fact(self):
        from server.models.database import Fact
        self.db.expire_all()
        return self.db.get(Fact, self.fid)

    def test_yes_confirms(self):
        self.assertTrue(self.ask("Here's a recipe. By the way, should I remember that you're allergic to cashews?"))
        self.assertEqual(self.confirm.question_block(self.db), ("", None))     # asked: never again, not soon
        note = self.confirm.resolve_answer(self.db, self.memory, "…should I remember that?", "yes please")
        self.assertIn("confirmed", note)
        f = self.fact()
        self.assertTrue(f.is_active)
        self.assertEqual(f.trust, "confirmed")

    def test_no_forgets(self):
        self.ask("Sure. Should I remember that you're allergic to cashews?")
        note = self.confirm.resolve_answer(self.db, self.memory, "Should I remember that?", "no, that was a test")
        self.assertIn("forgotten", note)
        self.assertFalse(self.fact().is_active)
        self.assertEqual(self.fact().trust, "forgotten")

    def test_anything_else_leaves_it_waiting(self):
        self.ask("Should I remember that you're allergic to cashews?")
        self.assertIsNone(self.confirm.resolve_answer(self.db, self.memory, "Should I remember that?",
                                                      "what's the weather"))
        self.assertEqual(self.fact().trust, "unconfirmed")

    def test_a_reply_that_did_not_ask_is_not_counted_and_offers_stop_after_three(self):
        self.assertFalse(self.ask("Here's your recipe."))
        self.assertIsNone(self.fact().asked_at)
        self.confirm.question_block(self.db)
        self.confirm.question_block(self.db)
        self.assertEqual(self.confirm.question_block(self.db), ("", None))  # offered 3 times: pause


class QuietConversationTests(unittest.TestCase):
    def setUp(self):
        from server.models.database import Conversation, Message
        self.db = _db()
        old = datetime.utcnow() - timedelta(minutes=30)
        talk = [("user", "I started a new job at the solar lab this week"), ("assistant", "Congrats!"),
                ("user", "thanks, it's mostly PV imagery work"), ("assistant", "Sounds great.")]
        self.db.add_all([Conversation(id=1), Conversation(id=2, temporary=True), Conversation(id=3),
                         Conversation(id=4)])
        for conv in (1, 2):
            for role, text in talk:
                self.db.add(Message(conversation_id=conv, role=role, content=text, created_at=old))
        self.db.add(Message(conversation_id=3, role="user", content="hi", created_at=old))         # nothing to learn
        self.db.add(Message(conversation_id=4, role="user", content="I just moved to a new flat in Denver",
                            created_at=datetime.utcnow() - timedelta(minutes=2)))              # still going
        self.db.commit()
        from server.services.conversation import chat_background
        chat_background._quiet_backoff_until = 0.0
        chat_background._summarized_at.clear()
        self.cb = chat_background

    def run_pass(self, summary="User started a job at a solar lab."):
        extract = mock.AsyncMock(return_value=[])
        with mock.patch.object(self.cb, "summarize_conversation", new=mock.AsyncMock(return_value=summary)) as s, \
             mock.patch.object(self.cb, "extract_facts_from_conversation", new=extract), \
             mock.patch.object(self.cb.MemoryManager, "store_conversation_summary", new=mock.AsyncMock()), \
             mock.patch("server.services.memory_manager.selftest.due", return_value=False):
            learned = asyncio.run(self.cb.learn_from_quiet_conversations(self.db))
        return learned, s, extract

    def test_short_quiet_conversations_are_learned_from_once(self):
        from server.models.database import Conversation
        learned, summarize, extract = self.run_pass()
        self.assertEqual(sorted(learned), [1, 3])               # not the temporary chat, not the live one
        self.assertEqual(summarize.await_count, 1)              # "hi" costs no model call
        self.assertEqual(extract.await_args.args[2], 1)
        self.assertIn("solar lab", extract.await_args.args[0])
        self.assertEqual(self.db.get(Conversation, 1).summary, "User started a job at a solar lab.")
        self.assertEqual(self.db.get(Conversation, 1).learned_count, 4)
        self.assertEqual(self.db.get(Conversation, 2).learned_count, 0)
        self.assertEqual(self.run_pass()[0], [])                # nothing new: nothing done

    def test_model_unavailable_means_retry_later_not_lost(self):
        from server.models.database import Conversation
        learned, _, extract = self.run_pass(summary="")
        self.assertNotIn(1, learned)
        self.assertEqual(self.db.get(Conversation, 1).learned_count, 0)
        extract.assert_not_awaited()
        self.assertEqual(self.run_pass()[0], [])                # backing off
        self.cb._quiet_backoff_until = 0.0
        self.assertIn(1, self.run_pass()[0])


class LibraryTrustTests(unittest.TestCase):
    def test_waiting_memories_are_listed_and_can_be_confirmed(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from server.models.database import Fact, get_db
        from server.routers import knowledge

        db = _db()
        db.add_all([Fact(id=1, category="personal", content="User's name is Alex", source="explicit"),
                    Fact(id=2, category="health", content="User is allergic to cashews", is_active=False,
                         trust="unconfirmed", expires_at=datetime.utcnow() + timedelta(days=20)),
                    Fact(id=3, category="health", content="User is allergic to peanuts", is_active=False,
                         trust="unconfirmed", expires_at=datetime.utcnow() - timedelta(days=1)),   # expired
                    Fact(id=4, category="preference", content="User likes jazz", is_active=False)])  # forgotten
        db.commit()
        facts = {f["id"]: f for f in knowledge._facts(db)}
        self.assertEqual(sorted(facts), [1, 2])
        self.assertEqual((facts[1]["level"], facts[1]["waiting"]), ("told", None))
        self.assertEqual((facts[2]["level"], facts[2]["waiting"]), ("inferred", "unconfirmed"))

        app = FastAPI()
        app.include_router(knowledge.router)
        app.dependency_overrides[get_db] = lambda: db
        with mock.patch("server.services.memory_manager.MemoryManager.link_related"):
            self.assertEqual(TestClient(app).post("/api/knowledge/facts/2/confirm").status_code, 200)
        db.expire_all()
        self.assertTrue(db.get(Fact, 2).is_active)
        self.assertEqual({f["id"]: f["level"] for f in knowledge._facts(db)}[2], "confirmed")


if __name__ == "__main__":
    unittest.main()

"""Memory recall: the right memories come back for a question, and expired ones never do."""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timedelta
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.models.database import Base, Fact, FactRelationship
from tests.evals.memory_recall import MemoryCollection, run, stand_in_embedding


class RecallEvalTests(unittest.TestCase):
    def test_recall_eval_finds_what_it_should_and_never_expired_facts(self) -> None:
        full = asyncio.run(run())
        meaning_only = asyncio.run(run(keyword=False, links=False))
        self.assertGreaterEqual(full.recall, 0.9, full.misses)
        self.assertGreater(full.recall, meaning_only.recall)        # keywords and links add recall
        self.assertEqual(full.leaks, [])


class MemoryCase(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.memory_manager import MemoryManager

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.col = MemoryCollection()
        self.memory = MemoryManager(self.db)
        self.memory._get_collection = lambda: self.col

        async def embed(text):
            return stand_in_embedding(text)

        self.memory._embed = embed
        p = mock.patch.object(MemoryManager, "_bg_llm_contradiction_check", new=mock.AsyncMock())
        p.start()
        self.addCleanup(p.stop)

    def store(self, content, category="personal", age_days=10, **kw) -> int:
        fact_id = asyncio.run(self.memory.store_fact(content, category, **kw))
        fact = self.db.get(Fact, fact_id)
        fact.created_at = fact.updated_at = datetime.utcnow() - timedelta(days=age_days)
        self.db.commit()
        return fact_id

    def recall(self, query, n=6) -> list[str]:
        got = asyncio.run(self.memory.retrieve_relevant(query, n=n))
        return got["short_term"] + got["long_term"]


class RecallTests(MemoryCase):
    def test_expired_facts_are_not_recalled_before_cleanup(self) -> None:
        fid = self.store("User has a dentist appointment on Tuesday at 3pm", "context")
        self.db.get(Fact, fid).expires_at = datetime.utcnow() - timedelta(hours=1)
        self.db.commit()
        self.assertEqual(self.recall("dentist appointment Tuesday"), [])
        self.assertTrue(self.db.get(Fact, fid).is_active)            # filtered, not yet cleaned up

    def test_all_slots_go_to_the_best_memories_whatever_their_age(self) -> None:
        for hobby in ("guitar", "bouldering", "film photography", "cooking", "chess"):
            self.store(f"User's hobby is {hobby}", "preference", age_days=60)
        self.assertEqual(len(self.recall("what are my hobbies", n=5)), 5)     # was capped at 2 or 3

    def test_names_link_facts_and_links_are_followed(self) -> None:
        dog = self.store("User has a dog named Quillon", "relationship")
        age = self.store("Quillon is 4 years old", "relationship")
        links = self.db.query(FactRelationship).filter(FactRelationship.relationship == "related_to").all()
        self.assertEqual({frozenset((r.fact_id_a, r.fact_id_b)) for r in links}, {frozenset((dog, age))})
        self.assertIn("Quillon is 4 years old", self.recall("how old is my dog", n=2))

    def test_keywords_find_numbers_and_lowercase_names(self) -> None:
        self.store("PR 482 fixes the memory recall split", "context")
        self.store("User has a dog named Quillon", "relationship")
        self.store("User likes long walks", "preference")
        with mock.patch.object(self.memory, "_embed", side_effect=RuntimeError("embedding model down")):
            self.assertEqual(self.recall("what was 482 about", n=1), ["PR 482 fixes the memory recall split"])
            self.assertEqual(self.recall("is quillon ok", n=1), ["User has a dog named Quillon"])

    def test_a_common_word_alone_is_not_a_keyword_match(self) -> None:
        for i, thing in enumerate(("tea", "coffee", "water", "juice")):
            self.store(f"User likes {thing}", "preference")
        hits = self.memory._keyword_hits("what does the user like")
        self.assertEqual(hits, {})          # "like" is in every fact, so it identifies none

    def test_relink_all_backfills_links_once(self) -> None:
        with mock.patch.object(self.memory, "link_related", return_value=0):      # saved before linking existed
            self.store("User's sister is Maya", "relationship")
            self.store("Maya works as a nurse in Phoenix", "relationship")
            self.store("User lives in Denver", "personal")
        self.assertEqual(self.memory.relink_all(), 1)
        self.assertEqual(self.memory.relink_all(), 0)

    def test_summaries_are_kept_as_episodes(self) -> None:
        from server.models.database import Conversation
        conv = Conversation(title="t")
        self.db.add(conv)
        self.db.commit()
        fid = self.store("User's sister is Maya", "relationship", conversation_id=conv.id)
        asyncio.run(self.memory.store_conversation_summary("Talked about Maya moving to Phoenix.", conv.id))
        row = self.db.execute(text("select summary, key_fact_ids, key_entities from episodes")).fetchone()
        self.assertEqual(row[0], "Talked about Maya moving to Phoenix.")
        self.assertEqual(row[1], f"[{fid}]")
        self.assertIn("maya", row[2])


class ClockFactTests(MemoryCase):
    """The date and time are read from the clock; memory keeps neither."""

    def test_statements_of_the_date_or_time_are_refused(self) -> None:
        from server.services.memory_manager.manager import is_clock_fact
        for junk in ("Today is Wednesday, September 23, 2026", "Today is Wednesday, September 23, 2026.",
                     "The current date is September 23, 2026", "The current time is 10:34 AM",
                     "It's 3pm", "It is now Monday", "The date today is the 5th", "Current time: 10:34",
                     "User asked for today's date", "The user wanted to know what time it is"):
            self.assertTrue(is_clock_fact(junk), junk)
            self.assertEqual(asyncio.run(self.memory.store_fact(junk, "event")), 0, junk)
        for real in ("User's birthday is on 14 August", "User works the night shift on Mondays",
                     "It is important to User to call his mom weekly", "Today's plans are flexible for User",
                     "User's current job is nurse", "The date of the wedding is June 2"):
            self.assertFalse(is_clock_fact(real), real)
        self.assertEqual(self.db.query(Fact).count(), 0)

    def test_relative_days_become_dates(self) -> None:
        from server.services.memory_manager.manager import anchor_relative_dates
        wed = datetime(2026, 9, 23, 10, 0)
        cases = {
            "User needs to attend a meeting at 9 am today with Bharath":
                "User needs to attend a meeting at 9 am on Wednesday, September 23, 2026 with Bharath",
            "User has a task for today: paper outline": "User has a task for Wednesday, September 23, 2026: paper outline",
            "User flies to Seattle tomorrow": "User flies to Seattle on Thursday, September 24, 2026",
            "User went climbing yesterday": "User went climbing on Tuesday, September 22, 2026",
            "User is watching a film tonight": "User is watching a film on the night of Wednesday, September 23, 2026",
            "User likes todays news": "User likes todays news",                      # not the word "today"
        }
        for before, after in cases.items():
            self.assertEqual(anchor_relative_dates(before, wed), after)

    def test_saved_facts_hold_the_date_not_the_word(self) -> None:
        fid = self.store("User has a dentist appointment tomorrow at 3pm", "context")
        content = self.db.get(Fact, fid).content
        self.assertNotIn("tomorrow", content)
        self.assertRegex(content, r"on \w+day, \w+ \d{1,2}, \d{4} at 3pm")

    def test_old_clock_facts_are_retired(self) -> None:
        keep = self.store("User's sister is Maya", "relationship")
        junk = Fact(content="Today is Wednesday, September 23, 2026", category="event", is_active=True)
        self.db.add(junk)
        self.db.commit()
        self.assertEqual(self.memory.retire_clock_facts(), ["Today is Wednesday, September 23, 2026"])
        self.assertFalse(self.db.get(Fact, junk.id).is_active)
        self.assertTrue(self.db.get(Fact, keep).is_active)

    def test_save_memory_tool_explains_the_refusal(self) -> None:
        from server.services.tool_runner.executor import _execute_tool_call
        out = asyncio.run(_execute_tool_call(
            {"tool": "save_memory", "args": {"fact": "Today is Friday, December 4, 2026"}}, self.db, 0))
        self.assertIn("Not saved", out)


if __name__ == "__main__":
    unittest.main()

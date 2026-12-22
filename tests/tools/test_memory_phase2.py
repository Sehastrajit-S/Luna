"""Phase 2 of the memory plan: Luna knows the user as a person, keeps a journal, and says where memories come from.

- Profile slots (memory_manager/profile.py): facts fall into named slots; a new home replaces the old one.
- Journal (services/journal.py): a nightly entry per day and a weekly roll-up on the Library's Journal shelf,
  read back for "what did I do last Saturday".
- Recall (memory_manager/recall.py): one search over memories, journal and conversations, with sources.
"""
import asyncio
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TZ = ZoneInfo("America/Phoenix")          # UTC-7, no DST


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


def _utc(day: date, hour: int, minute: int = 0) -> datetime:
    """A local (Phoenix) time as the naive UTC the database stores."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ).astimezone(timezone.utc).replace(tzinfo=None)


class ProfileTests(unittest.TestCase):
    def test_slots(self):
        from server.services.memory_manager.profile import slot_for
        cases = {
            "User's name is Alex": "name", "User lives in Denver": "home", "User is a PhD student at MIT": "school",
            "User works at Intel as a data engineer": "work", "User's sister lives in Denver": "people",
            "User has a dog named Quillon": "pets", "User is allergic to cashews": "health",
            "User wants white noise to sleep": "sleep", "User likes butter chicken": "food",
            "User likes lo-fi music": "music", "User is writing a paper on PV recycling": "projects",
            "User is usually active in the late evening": "routines", "User enjoys hiking": "interests",
        }
        for content, slot in cases.items():
            self.assertEqual(slot_for(content, "personal"), slot, content)
        self.assertIsNone(slot_for("User had pasta for dinner", "personal", "moment"))
        self.assertIsNone(slot_for("User feels stressed today", "context"))

    def test_a_new_home_replaces_the_old_one_but_not_a_vague_one(self):
        from server.models.database import Fact
        db = _db()
        memory = _memory(db)
        boston = asyncio.run(memory.store_fact("User lives in Boston", "personal", source="explicit"))
        sister = asyncio.run(memory.store_fact("User's sister lives in Mumbai", "relationship", source="explicit"))
        denver = asyncio.run(memory.store_fact("User moved to Denver", "personal", source="explicit"))
        flat = asyncio.run(memory.store_fact("User lives in a small apartment", "personal", source="explicit"))
        db.expire_all()
        self.assertFalse(db.get(Fact, boston).is_active)
        self.assertEqual(db.get(Fact, boston).superseded_by, denver)
        self.assertTrue(db.get(Fact, denver).is_active)            # "a small apartment" names no new place
        self.assertTrue(db.get(Fact, flat).is_active)
        self.assertTrue(db.get(Fact, sister).is_active)           # the sister's home is not yours

    def test_waiting_facts_do_not_replace_until_promoted(self):
        from server.models.database import Fact
        db = _db()
        memory = _memory(db)
        alex = asyncio.run(memory.store_fact("User's name is Alex", "personal", source="explicit"))
        guess = asyncio.run(memory.store_fact("User's name is Candace", "personal", 1, trust="unconfirmed"))
        db.expire_all()
        self.assertTrue(db.get(Fact, alex).is_active)
        memory.confirm_fact(guess)                                # the user said yes: now it does replace
        db.expire_all()
        self.assertFalse(db.get(Fact, alex).is_active)

    def test_prompt_lines(self):
        from server.models.database import Fact
        from server.services.memory_manager.profile import prompt_lines
        db = _db()
        db.add_all([Fact(category="personal", content="User's name is Alex"),
                    Fact(category="preference", content="User wants white noise to sleep"),
                    Fact(category="health", content="User is allergic to penicillin", is_private=True),
                    Fact(category="personal", content="User had pasta", memory_type="moment")])
        db.commit()
        lines = prompt_lines(db)
        self.assertEqual(lines[:2], ["Name: User's name is Alex", "Sleep: User wants white noise to sleep"])
        self.assertTrue(lines[-1].startswith("Not known yet: where they live, what they do for work"))
        self.assertIn("never ask", lines[-1])
        self.assertFalse(any("penicillin" in ln or "pasta" in ln for ln in lines))


class JournalTests(unittest.TestCase):
    def setUp(self):
        from server.models.database import CalendarEvent, Conversation, Fact, Message, Task
        from server.services.activity.activity_tracker import SPOTIFY_ACTIVITY_MARKER, Activity
        from server.services.knowledge import store
        self.tmp = tempfile.TemporaryDirectory()
        store.use_path(Path(self.tmp.name) / "knowledge.db")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: store.use_path(Path(self.tmp.name) / "closed.db"))
        self.day = date(2026, 12, 12)                              # a Saturday
        d = self.day
        db = self.db = _db()
        db.add_all([
            Conversation(id=1, summary="**Facts:**\n- x\n\n**Discussed:**\n- Plans for the PV paper\n- Lunch ideas"),
            Conversation(id=2), Conversation(id=3, temporary=True),
            Message(conversation_id=1, role="user", content="let's plan the paper", created_at=_utc(d, 9, 5)),
            Message(conversation_id=2, role="user", content="how do I make butter chicken", created_at=_utc(d, 19)),
            Message(conversation_id=3, role="user", content="a secret temporary chat", created_at=_utc(d, 20)),
            Message(conversation_id=2, role="user", content="next day", created_at=_utc(d, 23, 59) + timedelta(hours=1)),
            Activity(title="Working in VS Code", status="done", started_at=_utc(d, 10), completed_at=_utc(d, 12, 30)),
            Activity(title="Listening to Blinding Lights", description=SPOTIFY_ACTIVITY_MARKER, status="done",
                     started_at=_utc(d, 13), completed_at=_utc(d, 13, 3)),
            Activity(title="Listening to Blinding Lights", description=SPOTIFY_ACTIVITY_MARKER, status="done",
                     started_at=_utc(d, 14), completed_at=_utc(d, 14, 3)),
            CalendarEvent(title="Thesis meeting", start_datetime=_utc(d, 15)),
            Task(title="Submit the SatPV report", completed=True, completed_at=_utc(d, 16), created_at=_utc(d, 8)),
            Fact(category="personal", content="User had butter chicken for dinner", memory_type="moment",
                 is_active=False, created_at=_utc(d, 20, 30), expires_at=_utc(d, 20, 30) + timedelta(days=2)),
            Fact(category="personal", content="User mentioned Candace", memory_type="moment", is_active=False,
                 created_at=_utc(d, 21), expires_at=datetime.utcnow() + timedelta(days=1)),   # switched off early: forgotten
            Fact(category="personal", content="User asked Luna to play some music", memory_type="moment",
                 created_at=_utc(d, 21), expires_at=datetime.utcnow() + timedelta(days=1)),   # a request, not learned
            Message(conversation_id=2, role="user", content="[Live camera mode. Answer briefly.]\nwhat is this?\n(Objects detected: mug)",
                    created_at=_utc(d, 19, 1)),
            Fact(category="goal", content="User wants to finish the PV paper by Friday", created_at=_utc(d, 9, 10)),
            Fact(category="preference", content="User likes jazz", is_active=False, created_at=_utc(d, 9, 20)),
        ])
        db.commit()
        self.tz = mock.patch("server.services.memory_manager.journal._tz", return_value=TZ)
        self.tz.start()
        self.addCleanup(self.tz.stop)

    def test_a_day_entry(self):
        from server.services.memory_manager.journal import compose_day, entry_text
        with mock.patch("server.services.hud.recipes._load", return_value=[
                {"title": "Butter Chicken", "updated": _utc(self.day, 19, 30).replace(tzinfo=timezone.utc).timestamp(),
                 "cooked": True}]):
            entry = compose_day(self.db, self.day)
        self.assertEqual(entry["title"], "Saturday, 12 December 2026")
        s = dict(entry["sections"])
        self.assertEqual(s["Talked about"].splitlines(), [
            "- 09:05 · Plans for the PV paper; Lunch ideas",
            "- 19:00 · You said: \"how do I make butter chicken\" / \"what is this?\""])
        self.assertNotIn("secret", entry_text(entry))              # temporary chats are never kept
        self.assertEqual(s["Did"], "- 10:00–12:30 · Working in VS Code")
        self.assertEqual(s["Cooked"], "- Butter Chicken (cooked it)")
        self.assertEqual(s["Music"], "2 songs: Blinding Lights ×2")
        self.assertEqual(s["Calendar"], "- 15:00 · Thesis meeting")
        self.assertEqual(s["Tasks"], "- Finished: Submit the SatPV report")
        self.assertEqual(s["Learned about you"].splitlines(), [
            "- User wants to finish the PV paper by Friday", "- User had butter chicken for dinner"])
        self.assertNotIn("jazz", entry_text(entry))                # forgotten memories stay forgotten
        self.assertNotIn("Candace", entry_text(entry))
        self.assertNotIn("Live camera", entry_text(entry))
        self.assertIsNone(compose_day(self.db, self.day - timedelta(days=30)))

    def test_written_to_the_journal_shelf_once_and_read_back(self):
        from server.services.memory_manager import journal
        from server.services.knowledge import store
        with mock.patch("server.services.knowledge.ingest._kick"), mock.patch("server.services.hud.recipes._load", return_value=[]):
            first = journal.write_journal(self.db, today=date(2026, 12, 14))      # Monday
            again = journal.write_journal(self.db, today=date(2026, 12, 14))
        self.assertEqual(sorted(first["days"]), ["2026-12-12", "2026-12-13"])
        self.assertEqual(first["week"], "2026-12-07")
        self.assertEqual(again["days"], ["2026-12-13"])            # only yesterday is looked at again
        docs = {d["title"]: d for d in store.documents("journal")}
        self.assertIn("Saturday, 12 December 2026", docs)
        self.assertIn("Week of 7–13 December 2026", docs)
        week = store.get_document(docs["Week of 7–13 December 2026"]["id"])
        self.assertIn("Saturday 12: Plans for the PV paper", week["text"])
        self.assertIn("1 task finished", week["text"])

        with mock.patch("server.services.hud.recipes._load", return_value=[]):
            block = journal.journal_block(self.db, "what did I do last Saturday?", today=date(2026, 12, 15))
            self.assertIn("Saturday, 12 December 2026", block)
            self.assertIn("Working in VS Code", block)
            self.assertEqual(journal.journal_block(self.db, "play some music on Saturday", today=date(2026, 12, 15)), "")

    def test_which_days_a_question_means(self):
        from server.services.memory_manager.journal import referenced
        today = date(2026, 12, 15)                                 # Tuesday
        self.assertEqual(referenced("what did I do yesterday", today), ([date(2026, 12, 14)], []))
        self.assertEqual(referenced("what did I eat on Saturday", today)[0], [date(2026, 12, 12)])
        self.assertEqual(referenced("what did I do last tuesday", today)[0], [date(2026, 12, 8)])
        self.assertEqual(referenced("what happened on 3 Dec", today)[0], [date(2026, 12, 3)])
        self.assertEqual(referenced("what did we do on December 20th", today)[0], [date(2025, 12, 20)])
        self.assertEqual(referenced("how was last week", today), ([], [date(2026, 12, 7)]))
        self.assertEqual(referenced("what did I do three days ago", today)[0], [date(2026, 12, 12)])


class RecallTests(unittest.TestCase):
    def test_one_search_with_sources(self):
        from server.models.database import Conversation, Fact, Message
        from server.services.memory_manager.recall import recall
        db = _db()
        db.add_all([Conversation(id=1), Conversation(id=2),
                    Fact(category="health", content="User is allergic to cashews", source="explicit",
                         created_at=datetime(2026, 12, 3, 10)),
                    Fact(category="health", content="User is allergic to dust", trust="confirmed",
                         created_at=datetime(2026, 11, 1), updated_at=datetime(2026, 12, 4)),
                    Fact(category="health", content="User is allergic to cats", is_active=False),
                    Message(conversation_id=1, role="user", content="the cashew allergy thing again", created_at=datetime(2026, 12, 3))])
        db.commit()
        with mock.patch("server.services.memory_manager.recall.matching_journal",
                        return_value=["[journal: Thursday, 3 December 2026] Talked about: cashew-free recipes"]), \
             mock.patch("server.services.memory_manager.recall.when",
                        side_effect=lambda dt, now=None: f"{dt.day} {dt:%b}" if dt else ""):
            out = recall(db, "allergic allergy", exclude_conversation_id=2)
        self.assertIn("User is allergic to cashews (you told me on 3 Dec)", out)
        self.assertIn("User is allergic to dust (you confirmed it on 4 Dec)", out)
        self.assertNotIn("cats", out)
        self.assertIn("[journal: Thursday, 3 December 2026]", out)
        self.assertIn("conversation 1", out)

    def test_recalled_memories_in_the_prompt_say_where_they_came_from(self):
        from server.models.database import Fact
        db = _db()
        db.add(Fact(category="pets", content="User's dog Sparky is a border collie", source="explicit",
                    created_at=datetime(2026, 12, 1)))
        db.commit()
        memory = _memory(db)
        plain = asyncio.run(memory.retrieve_relevant("tell me about sparky"))
        cited = asyncio.run(memory.retrieve_relevant("tell me about sparky", cite=True))
        self.assertIn("User's dog Sparky is a border collie", plain["long_term"])
        self.assertIn("User's dog Sparky is a border collie (you told me on 1 Dec)", cited["long_term"])


if __name__ == "__main__":
    unittest.main()

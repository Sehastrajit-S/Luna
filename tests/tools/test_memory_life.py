"""Memory that lasts and memory that passes: event boundaries from the PC, moments, consolidation,
recall strengthening, and whose activity it is. No model needed (the LLM calls are stubbed)."""
import asyncio
import unittest
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from tests.tools import _bootstrap  # noqa: F401

PHOENIX = ZoneInfo("America/Phoenix")       # UTC-7, no DST: UTC midnight is 5 pm there
NETFLIX = {"app": "chrome.exe", "title": "Dune: Part Two | Netflix - Google Chrome", "idle_seconds": 4}
VSCODE = {"app": "Code.exe", "title": "main.py - Luna - Visual Studio Code", "idle_seconds": 3}


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from server.models.database import Base
    from server.services.activity import activity_tracker  # noqa: F401  (registers the activities table)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _memory(db):
    from server.services.memory_manager import MemoryManager
    from tests.evals.memory_recall import MemoryCollection, stand_in_embedding

    memory = MemoryManager(db)
    collection = MemoryCollection()
    memory._get_collection = lambda: collection

    async def embed(text):
        return stand_in_embedding(text)

    memory._embed = embed
    return memory, collection


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.activity import activity_tracker

        activity_tracker._pc_pending.clear()
        self.room = mock.patch("server.services.activity.activity_tracker._room_state", return_value={})
        self.room.start()
        self.no_pc = mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None)
        self.no_pc.start()
        self.tz = mock.patch("server.services.location.geo.user_tz", return_value=PHOENIX)
        self.tz.start()
        self.no_check = mock.patch("server.services.memory_manager.manager.MemoryManager._bg_llm_contradiction_check",
                                   new=mock.AsyncMock())
        self.no_check.start()
        self.db = _db()

    def tearDown(self) -> None:
        self.tz.stop()
        self.no_check.stop()
        self.room.stop()
        self.no_pc.stop()
        self.db.close()


class EventBoundaryTests(_Base):
    """Idea 1: the PC ends (and starts) what you're watching."""

    def _watching(self, started: datetime, **kw):
        from server.services.activity.activity_tracker import Activity

        act = Activity(title="Watching Dune: Part Two on Netflix", status="in_progress", category="entertainment",
                       started_at=started, last_updated=started, **kw)
        self.db.add(act)
        self.db.commit()
        return act

    def test_netflix_closed_ends_the_movie_when_it_was_last_seen(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        t0 = datetime(2026, 12, 6, 2, 0)                       # 7 pm in Phoenix
        act = self._watching(t0)
        tracker = ActivityTracker(self.db)
        tracker.sync_pc(NETFLIX, t0 + timedelta(minutes=1))
        tracker.sync_pc({**NETFLIX, "idle_seconds": 7000}, t0 + timedelta(hours=2))   # no typing: still watching
        self.assertEqual(act.pc_seen_at, t0 + timedelta(hours=2))
        self.assertEqual(tracker.sync_pc(VSCODE, t0 + timedelta(hours=2, minutes=1)), [])   # an alt-tab, not the end
        ended = tracker.sync_pc(VSCODE, t0 + timedelta(hours=2, minutes=4))
        self.assertEqual([a.id for a in ended], [act.id])
        self.assertEqual(act.status, "done")
        self.assertEqual(act.completed_at, t0 + timedelta(hours=2))

    def test_a_long_movie_on_screen_outlives_the_timer(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        t0 = datetime(2026, 12, 6, 2, 0)
        act = self._watching(t0)
        tracker = ActivityTracker(self.db)
        tracker.sync_pc({**NETFLIX, "idle_seconds": 14000}, t0 + timedelta(hours=3, minutes=50))
        with mock.patch("server.services.activity.activity_tracker.datetime") as dt:
            dt.utcnow.return_value = t0 + timedelta(hours=3, minutes=55)
            current = tracker.get_current_activities()
        self.assertIn(act.id, [a.id for a in current])          # past the 3 h entertainment limit, still on screen

    def test_the_pc_doesnt_end_what_it_never_showed_or_while_nobody_is_at_it(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        t0 = datetime(2026, 12, 6, 2, 0)
        tv = self._watching(t0)                                    # a movie on the TV: never on the PC
        tracker = ActivityTracker(self.db)
        self.assertEqual(tracker.sync_pc(VSCODE, t0 + timedelta(minutes=30)), [])
        self.assertEqual(tv.status, "in_progress")
        tracker.sync_pc(NETFLIX, t0 + timedelta(minutes=40))
        away = {**VSCODE, "idle_seconds": 900}                     # left the desk: can't tell
        self.assertEqual(tracker.sync_pc(away, t0 + timedelta(minutes=50)), [])
        self.assertEqual(tracker.sync_pc(None, t0 + timedelta(minutes=55)), [])   # reporter off
        self.assertEqual(tv.status, "in_progress")

    def test_a_video_in_front_for_five_minutes_starts_an_activity(self) -> None:
        from server.services.activity.activity_tracker import PC_ACTIVITY_MARKER, Activity, ActivityTracker

        t0 = datetime(2026, 12, 6, 2, 0)
        tracker = ActivityTracker(self.db)
        tracker.sync_pc(NETFLIX, t0)
        tracker.sync_pc(NETFLIX, t0 + timedelta(minutes=3))
        self.assertEqual(self.db.query(Activity).count(), 0)
        tracker.sync_pc(NETFLIX, t0 + timedelta(minutes=5))
        act = self.db.query(Activity).one()
        self.assertEqual((act.title, act.description, act.started_at), ("Watching Dune: Part Two", PC_ACTIVITY_MARKER, t0))

    def test_midnight_is_the_users_not_utcs(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        started = datetime(2026, 12, 6, 23, 30)                    # 4:30 pm in Phoenix
        act = self._watching(started)
        with mock.patch("server.services.activity.activity_tracker.datetime") as dt:
            dt.utcnow.return_value = datetime(2026, 12, 7, 0, 10)  # 5:10 pm in Phoenix, the next day in UTC
            current = ActivityTracker(self.db).get_current_activities()
        self.assertIn(act.id, [a.id for a in current])

    def test_timer_end_uses_the_usual_length(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        t0 = datetime(2026, 12, 6, 2, 0)
        meal = Activity(title="Eating pasta for dinner", status="in_progress", category="meal", started_at=t0,
                        last_updated=t0, estimated_duration_minutes=40)
        self.db.add(meal)
        self.db.commit()
        with mock.patch("server.services.activity.activity_tracker.datetime") as dt:
            dt.utcnow.return_value = t0 + timedelta(hours=2)
            ActivityTracker(self.db).get_current_activities()
        self.assertEqual((meal.status, meal.completed_at), ("done", t0 + timedelta(minutes=40)))


class WhoDidItTests(_Base):
    """Idea 5: someone else's activity is not yours."""

    def test_someone_elses_activity_is_not_tracked(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        reply = '{"title": "Watching the football game", "status": "in_progress", "category": "entertainment", "who": "other"}'
        with mock.patch("server.services.activity.activity_tracker.ollama.complete", new=mock.AsyncMock(return_value=reply)):
            got = asyncio.run(ActivityTracker(self.db).process_message("my roommate is watching the game", 1))
        self.assertIsNone(got)
        self.assertEqual(self.db.query(Activity).count(), 0)

    def test_the_users_own_activity_keeps_its_usual_length(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        reply = ('{"title": "Pizza delivery", "status": "in_progress", "category": "meal", "who": "user", '
                 '"estimated_duration_minutes": 35}')
        with mock.patch("server.services.activity.activity_tracker.ollama.complete", new=mock.AsyncMock(return_value=reply)):
            got = asyncio.run(ActivityTracker(self.db).process_message("ordered a pizza, 35 minutes", 1))
        self.assertEqual((got.title, got.estimated_duration_minutes), ("Pizza delivery", 35))


class MomentTests(_Base):
    """Idea 2: passing things are episodes, not facts."""

    def test_a_moment_lives_two_days_and_never_becomes_a_core_fact(self) -> None:
        from server.models.database import Fact

        memory, _ = _memory(self.db)
        fid = asyncio.run(memory.store_fact("User had pasta for dinner on 2026-12-06", "personal",
                                            importance=0.9, memory_type="moment"))
        fact = self.db.get(Fact, fid)
        self.assertLessEqual(fact.importance, 0.3)
        self.assertAlmostEqual((fact.expires_at - datetime.utcnow()).total_seconds() / 86400, 2, places=1)
        self.assertNotIn(fact.content, memory.get_core_facts())
        found = asyncio.run(memory.retrieve_relevant("what did I have for dinner, pasta?"))
        self.assertIn(fact.content, found["short_term"])          # recalled the same evening


class ConsolidationTests(_Base):
    """Idea 3: overnight, repeats become habits and the day becomes an episode."""

    def _moment(self, memory, text, day):
        from server.models.database import Fact

        fid = asyncio.run(memory.store_fact(text, "event", memory_type="moment"))
        fact = self.db.get(Fact, fid)
        fact.created_at = fact.updated_at = day
        self.db.commit()

    def test_a_moment_on_three_days_becomes_a_habit_and_claims_are_checked(self) -> None:
        from server.models.database import Fact

        memory, _ = _memory(self.db)
        now = datetime(2026, 12, 10, 10, 0)
        for d in (2, 4, 7):
            self._moment(memory, f"User had pasta for dinner on 2026-12-0{d}", datetime(2026, 12, d, 3, 0))
        self._moment(memory, "User watched anime on 2026-12-05", datetime(2026, 12, 5, 3, 0))
        reply = ('[{"habit": "User often has pasta for dinner", "category": "behavior", '
                 '"days": ["2026-12-01", "2026-12-03", "2026-12-06"]}, '
                 '{"habit": "User watches anime every night", "category": "preference", '
                 '"days": ["2026-12-01", "2026-12-03", "2026-12-04"]}]')
        with mock.patch("server.services.memory_manager.manager.ollama.complete", new=mock.AsyncMock(return_value=reply)):
            promoted = asyncio.run(memory.promote_repeated_moments(now))
        self.assertEqual(promoted, ["User often has pasta for dinner"])     # anime: only one day really has it
        habit = self.db.query(Fact).filter(Fact.content == "User often has pasta for dinner").one()
        self.assertEqual((habit.memory_type, habit.expires_at, habit.source), ("long", None, "consolidation"))

    def test_fewer_than_three_days_asks_nothing(self) -> None:
        memory, _ = _memory(self.db)
        self._moment(memory, "User had pasta for dinner on 2026-12-02", datetime(2026, 12, 2, 3, 0))
        llm = mock.AsyncMock(return_value="[]")
        with mock.patch("server.services.memory_manager.manager.ollama.complete", new=llm):
            self.assertEqual(asyncio.run(memory.promote_repeated_moments(datetime(2026, 12, 10))), [])
        llm.assert_not_awaited()

    def test_yesterday_is_kept_as_one_episode(self) -> None:
        from server.services.activity.activity_tracker import Activity

        memory, collection = _memory(self.db)
        # Phoenix day 2026-12-05 = 07:00 UTC on the 5th to 07:00 UTC on the 6th.
        self._moment(memory, "User had pasta for dinner on 2026-12-05", datetime(2026, 12, 6, 2, 0))
        self.db.add(Activity(title="Watching Dune: Part Two", status="done", category="entertainment",
                             started_at=datetime(2026, 12, 6, 2, 30), completed_at=datetime(2026, 12, 6, 5, 15)))
        self.db.commit()
        text = asyncio.run(memory.store_day_episode(datetime(2026, 12, 6, 10, 0)))   # 3 am Phoenix on the 6th
        self.assertIn("Saturday 2026-12-05", text)
        self.assertIn("pasta", text)
        self.assertIn("Watching Dune: Part Two (19:30–22:15)", text)
        self.assertIn("day_2026-12-05", collection.rows)


class RecallStrengthensTests(_Base):
    """Idea 4: a memory Luna uses stays fresh."""

    def test_recall_refreshes_a_fact_once_a_day_but_not_a_moment(self) -> None:
        from server.models.database import Fact

        memory, _ = _memory(self.db)
        fid = asyncio.run(memory.store_fact("User's sister Priya works at Intel", "relationship"))
        mid = asyncio.run(memory.store_fact("User had sushi with Priya on 2026-12-06", "event", memory_type="moment"))
        old = datetime.utcnow() - timedelta(days=20)
        for f in (self.db.get(Fact, fid), self.db.get(Fact, mid)):
            f.created_at = f.updated_at = old
        self.db.commit()
        found = asyncio.run(memory.retrieve_relevant("where does Priya work?"))
        self.assertIn("User's sister Priya works at Intel", found["long_term"])   # still long-term: learned 20 days ago
        fact, moment = self.db.get(Fact, fid), self.db.get(Fact, mid)
        self.assertLess(datetime.utcnow() - fact.updated_at, timedelta(minutes=1))
        self.assertEqual(moment.updated_at, old)
        first = fact.updated_at
        asyncio.run(memory.retrieve_relevant("where does Priya work?"))
        self.assertEqual(self.db.get(Fact, fid).updated_at, first)            # not again the same day


if __name__ == "__main__":
    unittest.main()

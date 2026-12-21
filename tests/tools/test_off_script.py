"""Days that go off script (tests/evals/week2.py): sick, a day off, plans called off, someone else at the PC while
the user's phone is across town, out late without the phone, talking in bed after "good night"."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from tests.tools import _bootstrap  # noqa: F401

PHOENIX = ZoneInfo("America/Phoenix")
WED_9AM = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
HOME = {"lat": 33.4242, "lon": -111.9281}
FRIEND = (33.4150, -111.8315)


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from server.models.database import Base
    from server.services.activity import activity_tracker  # noqa: F401 — registers the activities table

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class DayStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "day_status.json"
        self.tz = mock.patch("server.services.location.geo.user_tz", return_value=PHOENIX)
        self.tz.start()

    def tearDown(self) -> None:
        self.tz.stop()

    def note(self, text, now=WED_9AM):
        from server.services.activity import day_status

        return day_status.note(text, now, self.path)

    def test_sick_is_the_users_own_and_lasts_until_better(self) -> None:
        from server.services.activity import day_status

        self.assertIsNone(self.note("my brother is sick"))
        self.assertIsNone(self.note("should I call in sick?"))
        self.assertEqual(self.note("ugh I feel awful, I think I have the flu. staying in bed today"), "sick")
        self.assertTrue(day_status.sick(WED_9AM + timedelta(hours=10), self.path))
        self.assertIn("sick", day_status.prompt_note(WED_9AM, self.path))
        self.assertEqual(self.note("feeling a bit better now", WED_9AM + timedelta(hours=11)), "better")
        self.assertFalse(day_status.sick(WED_9AM + timedelta(hours=12), self.path))

    def test_sick_wears_off_without_a_word(self) -> None:
        from server.services.activity import day_status

        self.note("I have a cold")
        self.assertFalse(day_status.sick(WED_9AM + timedelta(hours=40), self.path))

    def test_a_day_off_is_that_day_only(self) -> None:
        from server.services.activity import day_status

        self.assertIsNone(self.note("should I take Friday off?"))
        self.assertEqual(self.note("feeling better. taking tomorrow off, it's Christmas Eve"), "off")
        self.assertFalse(day_status.off_today(WED_9AM, self.path))
        self.assertTrue(day_status.off_today(WED_9AM + timedelta(days=1), self.path))
        self.assertFalse(day_status.off_today(WED_9AM + timedelta(days=2), self.path))
        self.note("taking Monday off")
        self.assertTrue(day_status.off_today(datetime(2026, 12, 28, 17, 0, tzinfo=timezone.utc), self.path))


class _Away(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.away import mode as away_mode

        self.dir = Path(tempfile.mkdtemp())
        self.fix: dict = {}
        self.patches = [
            mock.patch.object(away_mode, "STATE_PATH", self.dir / "away.json"),
            mock.patch("server.services.system_controls.pc_control.send"),
            mock.patch("server.services.location.geo._load", side_effect=lambda: {"latest": self.fix} if self.fix else {}),
            mock.patch("server.services.location.geo.home", return_value=HOME),
            mock.patch("server.services.location.geo.user_tz", return_value=PHOENIX),
            mock.patch.object(away_mode, "_push_brief"),
            mock.patch.object(away_mode, "_audit"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()

    def phone(self, where, at):
        self.fix = {"lat": where[0], "lon": where[1], "at": at.isoformat()}


class SomeoneElseAtThePcTests(_Away):
    def test_the_brother_gaming_isnt_the_user_coming_back(self) -> None:
        from server.services.away import mode as away_mode

        t = WED_9AM
        self.phone(FRIEND, t)
        self.assertEqual(away_mode.tick(t + timedelta(minutes=1)), "out")
        self.assertTrue(away_mode.phone_away(t + timedelta(hours=2)))      # a phone says nothing while it sits still
        self.assertFalse(away_mode.phone_away(t + timedelta(hours=4)))
        # He closes the away clock: it goes, away mode stays.
        away_mode.clicked(t + timedelta(minutes=30))
        self.assertEqual(away_mode.mode(), "out")
        self.assertFalse(away_mode.status().get("clock"))
        with mock.patch("server.services.training.dataset_recorder.pc_state", return_value={"idle_seconds": 0}):
            self.assertIsNone(away_mode.tick(t + timedelta(minutes=40)))
        self.assertEqual(away_mode.mode(), "out")
        away_mode.after_presence(True, t + timedelta(minutes=45))         # walking past the camera
        self.assertEqual(away_mode.mode(), "out")
        self.phone((HOME["lat"], HOME["lon"]), t + timedelta(hours=3))
        self.assertEqual(away_mode.tick(t + timedelta(hours=3, minutes=1)), "back")

    def test_clicking_the_clock_without_the_phone_away_is_the_user(self) -> None:
        from server.services.away import mode as away_mode

        away_mode.enter("out", "said", WED_9AM)
        away_mode.clicked(WED_9AM + timedelta(minutes=8))
        self.assertIsNone(away_mode.mode())
        self.assertEqual(away_mode.status()["last_back"]["reason"], "clicked")


class TalkingInBedTests(_Away):
    def test_talking_in_the_morning_ends_sleep_mode(self) -> None:
        from server.services.away import mode as away_mode

        night = datetime(2026, 12, 23, 6, 40, tzinfo=timezone.utc)        # 23:40 in Phoenix
        away_mode.enter("sleep", "said", night)
        self.assertIsNone(away_mode.chat("ugh I feel awful", night + timedelta(minutes=30)))
        self.assertEqual(away_mode.mode(), "sleep")                         # still the night
        self.assertIsNone(away_mode.chat("ugh I feel awful", WED_9AM))
        self.assertIsNone(away_mode.mode())


class PlansCalledOffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _db()
        self.t0 = datetime(2026, 12, 23, 0, 40)                             # 17:40 in Phoenix, naive UTC
        self.patches = [mock.patch("server.services.location.geo.user_tz", return_value=PHOENIX),
                        mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None)]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.db.close()

    def _gym(self):
        from server.services.activity.activity_tracker import Activity

        act = Activity(title="Going to the gym", status="in_progress", category="health",
                       started_at=self.t0 + timedelta(seconds=20), last_updated=self.t0)
        self.db.add(act)
        self.db.commit()
        return act

    def _current(self, now, room):
        from server.services.activity.activity_tracker import ActivityTracker

        with mock.patch("server.services.activity.activity_tracker._room_state", return_value=room), \
                mock.patch("server.services.activity.activity_tracker.datetime") as dt:
            dt.utcnow.return_value = now
            return [a.id for a in ActivityTracker(self.db).get_current_activities()]

    def test_back_at_the_desk_in_minutes_means_it_didnt_happen(self) -> None:
        gym = self._gym()
        out = {"mode": "out", "mode_since": self.t0}
        self.assertIn(gym.id, self._current(self.t0 + timedelta(minutes=5), out))   # leaving is what it's for
        back = {"back_from_out": (self.t0, self.t0 + timedelta(minutes=8))}
        self.assertNotIn(gym.id, self._current(self.t0 + timedelta(minutes=10), back))
        self.assertEqual(gym.status, "abandoned")

    def test_a_real_trip_ends_when_back_home(self) -> None:
        gym = self._gym()
        back = {"back_from_out": (self.t0, self.t0 + timedelta(minutes=95))}
        self.assertNotIn(gym.id, self._current(self.t0 + timedelta(minutes=100), back))
        self.assertEqual(gym.status, "done")
        self.assertEqual(gym.completed_at, self.t0 + timedelta(minutes=95))


class StateTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.state_engine.engine import StateEngine

        self.db = _db()
        self.engine = StateEngine()
        self.patches = [mock.patch("server.services.state_engine.engine.get_active_app", return_value="")]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.db.close()

    def _at(self, hour, where, idle=None):
        with mock.patch("server.services.state_engine.engine.datetime") as dt, \
                mock.patch("server.services.state_engine.engine._whereabouts", return_value=where), \
                mock.patch("server.services.state_engine.engine.get_pc_idle_seconds", return_value=idle):
            dt.now.return_value = datetime(2026, 12, 27, hour, 30)
            return self.engine.update(self.db)

    def test_out_and_asleep_come_from_away_mode(self) -> None:
        from server.services.state_engine.states import UserState

        self.assertEqual(self._at(15, ("out", False), idle=0), UserState.OUT)
        self.assertEqual(self._at(23, ("sleep", False), idle=None), UserState.SLEEPING)

    def test_an_empty_room_at_night_isnt_sleep(self) -> None:
        from server.services.state_engine.states import UserState

        self.assertEqual(self._at(1, (None, False), idle=9999), UserState.SLEEPING)
        self.assertNotEqual(self._at(1, (None, True), idle=9999), UserState.SLEEPING)

    def test_the_day_note_rides_along_with_any_state(self) -> None:
        from server.services.state_engine.states import UserState

        with mock.patch("server.services.activity.day_status.prompt_note", return_value="The user said they're sick."):
            self.assertIn("sick", self.engine.build_state_context(UserState.NORMAL))
            self.assertIn("sick", self.engine.build_state_context(UserState.FOCUS_MODE))


class PcHistoryTests(unittest.TestCase):
    def test_someone_elses_pc_time_is_its_own_segment(self) -> None:
        from server.services.activity import day_log

        path = Path(tempfile.mkdtemp()) / "pc.json"
        with mock.patch.object(day_log, "_pc_open", None), mock.patch.object(day_log, "_pc_saved", None):
            day_log.pc_seen({"app": "VALORANT.exe", "idle_seconds": 0}, WED_9AM, path)
            day_log.pc_seen({"app": "VALORANT.exe", "idle_seconds": 0, "other": True}, WED_9AM + timedelta(minutes=1), path)
            segs = day_log.pc_segments(path)
        self.assertEqual([bool(s.get("other")) for s in segs], [False, True])


if __name__ == "__main__":
    unittest.main()

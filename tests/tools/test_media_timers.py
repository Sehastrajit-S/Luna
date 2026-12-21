"""Sleep timers for music: "turn it off in an hour if I'm sleeping" (server/services/media/media_timers.py)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.tools import _bootstrap  # noqa: F401

T0 = datetime(2026, 11, 29, 23, 0, tzinfo=timezone.utc)


def at(minutes: float):
    return T0 + timedelta(minutes=minutes)


class ParseTests(unittest.TestCase):
    def test_phrasings(self) -> None:
        from server.services.media.media_timers import parse_command as p

        cases = {
            "make sure you turn it off in an hour if I'm sleeping": ("at", 60, True),
            "turn the music off in 30 minutes if I am asleep": ("at", 30, True),
            "Luna, stop spotify in half an hour": ("at", 30, False),
            "pause the music in 90 mins": ("at", 90, False),
            "if I fall asleep, turn it off after an hour": ("after_sleep", 60, True),
            "once I'm asleep stop the music in 45 minutes": ("after_sleep", 45, True),
            "sleep timer 20 minutes": ("at", 20, False),
            "turn off the white noise in an hour and a half if i'm sleeping": ("at", 90, True),
            "shut it off in 2 hours": ("at", 120, False),
        }
        for text, (mode, minutes, sleep) in cases.items():
            cmd = p(text)
            self.assertIsNotNone(cmd, text)
            self.assertEqual((cmd["mode"], cmd["delay"].total_seconds() / 60, cmd["require_sleep"]), (mode, minutes, sleep), text)

    def test_cancel_and_non_timers(self) -> None:
        from server.services.media.media_timers import parse_command as p

        self.assertEqual(p("cancel the sleep timer"), {"action": "cancel"})
        for text in ("turn it off", "pause", "turn off the lights in an hour", "what time is it", "stop it"):
            self.assertIsNone(p(text), text)

    def test_durations(self) -> None:
        from server.services.media.media_timers import parse_duration as d

        self.assertEqual(d("an hour"), timedelta(hours=1))
        self.assertEqual(d("1.5 hours"), timedelta(minutes=90))
        self.assertEqual(d("forty-five minutes"), timedelta(minutes=45))
        self.assertIsNone(d("a while"))


class TickTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.media.media_timers import Timers

        self.t = Timers()

    def actions(self, minutes, state="sitting", since=None, watching=True):
        return [(x["action"], x["reason"]) for x in self.t.tick(at(minutes), state, since, watching)]

    def test_conditional_timer_pauses_only_when_asleep(self) -> None:
        self.t.add("at", timedelta(hours=1), True, T0)
        self.assertEqual(self.actions(59, "sleeping"), [])                 # not due yet
        self.assertEqual(self.actions(60, "sleeping"), [("pause", "asleep")])
        self.assertEqual(self.t.timers, [])

    def test_conditional_timer_leaves_music_when_awake(self) -> None:
        self.t.add("at", timedelta(hours=1), True, T0)
        self.assertEqual(self.actions(61, "sitting"), [("skip", "awake")])

    def test_conditional_timer_does_not_guess_without_the_camera(self) -> None:
        self.t.add("at", timedelta(hours=1), True, T0)
        self.assertEqual(self.actions(61, "away", watching=False), [("skip", "not_watching")])

    def test_plain_timer_always_pauses(self) -> None:
        self.t.add("at", timedelta(minutes=30), False, T0)
        self.assertEqual(self.actions(31, "sitting", watching=False), [("pause", "timer")])

    def test_after_falling_asleep_waits_for_sleep_then_the_delay(self) -> None:
        self.t.add("after_sleep", timedelta(hours=1), True, T0)
        self.assertEqual(self.actions(90, "sitting"), [])                   # still up: keep waiting
        fell_asleep = at(100)
        self.assertEqual(self.actions(130, "sleeping", fell_asleep), [])    # asleep 30 min
        self.assertEqual(self.actions(161, "sleeping", fell_asleep), [("pause", "asleep")])

    def test_after_falling_asleep_expires(self) -> None:
        self.t.add("after_sleep", timedelta(hours=1), True, T0)
        self.assertEqual(self.actions(13 * 60, "sitting"), [("skip", "expired")])

    def test_cancel_and_public_view(self) -> None:
        self.t.add("at", timedelta(hours=1), True, T0)
        view = self.t.public(at(15))
        self.assertEqual(view["active"][0]["minutes_left"], 45)
        self.assertEqual(view["active"][0]["says"], "In an hour, if you're asleep, I'll stop the music.")
        self.assertEqual(self.t.cancel_all(), 1)
        self.assertEqual(self.t.public()["active"], [])

    def test_outcomes_are_logged(self) -> None:
        self.t.add("at", timedelta(minutes=10), True, T0)
        self.actions(11, "sitting")
        self.assertEqual(self.t.public()["log"][0]["reason"], "awake")


class BodySleepStatusTests(unittest.TestCase):
    def test_watching_needs_recent_samples(self) -> None:
        import tempfile
        from pathlib import Path

        from server.services.activity.body_state import BodyTracker

        with tempfile.TemporaryDirectory() as d:
            tracker = BodyTracker(path=Path(d) / "t.json", sleep_store=type("S", (), {"start": lambda *a: 1, "end": lambda *a: None})())
            self.assertFalse(tracker.sleep_status(T0)[2])
            tracker.update(None, T0)
            self.assertTrue(tracker.sleep_status(T0 + timedelta(minutes=1))[2])
            self.assertFalse(tracker.sleep_status(T0 + timedelta(minutes=5))[2])


if __name__ == "__main__":
    unittest.main()

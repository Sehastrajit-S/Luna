"""Away mode (server/services/away/mode.py): leaving the house and going to sleep."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.away import mode as away_mode  # noqa: E402

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)
HOME = {"lat": 33.4163, "lon": -111.9215}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.sent = []
        patches = [
            mock.patch.object(away_mode, "STATE_PATH", Path(self.dir.name) / "away.json"),
            mock.patch("server.services.system_controls.pc_control.send", side_effect=lambda a, **k: self.sent.append(a) or {"id": 1}),
            mock.patch.object(away_mode, "_flag"),
            mock.patch.object(away_mode, "_audit"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.spotify = mock.MagicMock(is_connected=True)
        self.spotify.get_current.return_value = {"is_playing": True, "title": "Veezha Veera"}
        self.spotify.pause.return_value = True
        p = mock.patch("server.plugins.spotify.client.spotify_service", self.spotify)
        p.start()
        self.addCleanup(p.stop)


class ParseTests(unittest.TestCase):
    def test_phrases(self):
        cases = {"I'm leaving": "out", "ok I'm heading out": "out", "off to work": "out", "going to the gym": "out",
                 "bye luna, heading out": "out", "good night": "sleep", "going to bed": "sleep",
                 "I'm back": "back", "I'm home": "back", "good morning": "wake", "I'm up": "wake"}
        for text, kind in cases.items():
            self.assertEqual(away_mode.parse(text), kind, text)
        for text in ["I'm going to take a bath", "going to the bathroom", "going to sleep in 10 minutes",
                     "I might go out later", "when should I leave", "leaving in 5 minutes",
                     "i'm home alone tonight what should I cook", "morning routine ideas", "what time do I leave"]:
            self.assertIsNone(away_mode.parse(text), text)


class OutTests(Base):
    def test_leaving_and_coming_back(self):
        reply = away_mode.chat("I'm leaving", now=NOW)
        self.assertEqual(reply, "Got it. Away clock on, music paused. See you later. Click the clock when you're back.")
        self.assertEqual(self.sent, ["clock_show"])
        self.assertEqual(away_mode.mode(), "out")
        with mock.patch("server.services.perception.room_answers.what_changed", return_value="The chair moved (20 minutes ago)."):
            reply = away_mode.chat("I'm back", now=NOW + timedelta(hours=2, minutes=5))
        self.assertEqual(reply, "Welcome back. You were out for 2 hours 5 minutes. In the room: the chair moved (20 minutes ago).")
        self.assertEqual(self.sent, ["clock_show", "clock_close"])
        self.assertIsNone(away_mode.mode())

    def test_im_back_when_not_away_is_left_to_the_model(self):
        self.assertIsNone(away_mode.chat("I'm back", now=NOW))

    def test_phone_leaves_and_returns(self):
        self.assertIn("since=", away_mode.clock_url("out", NOW))
        far = {"lat": 33.45, "lon": -111.95, "at": NOW.isoformat()}
        with mock.patch("server.services.location.geo._load", return_value={"latest": far}), \
                mock.patch("server.services.location.geo.home", return_value=HOME), \
                mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None):
            self.assertEqual(away_mode.tick(NOW), "out")
        near = {"lat": 33.4164, "lon": -111.9216, "at": (NOW + timedelta(hours=1)).isoformat()}
        with mock.patch("server.services.location.geo._load", return_value={"latest": near}), \
                mock.patch("server.services.location.geo.home", return_value=HOME), \
                mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None), \
                mock.patch.object(away_mode, "_push_brief") as pushed:
            self.assertEqual(away_mode.tick(NOW + timedelta(hours=1)), "back")
        self.assertEqual(pushed.call_args.args[0]["mode"], "out")

    def test_click_on_the_clock_ends_it_and_a_nudged_mouse_does_not(self):
        away_mode.enter("out", "said", NOW)
        with mock.patch("server.services.location.geo._load", return_value={}),                 mock.patch("server.services.training.dataset_recorder.pc_state", return_value={"idle_seconds": 3}):
            self.assertIsNone(away_mode.tick(NOW + timedelta(minutes=30)))       # clock up: the mouse moved, still away
        with mock.patch("server.services.perception.room_answers.what_changed", return_value="Nothing has changed."):
            out = away_mode.clicked(NOW + timedelta(minutes=45))
        self.assertEqual(out["say"], "Welcome back. You were out for 45 minutes.")
        self.assertIsNone(away_mode.mode())
        self.assertEqual(self.sent, ["clock_show"])           # the clock shows the brief, then closes itself

    def test_your_face_after_ten_minutes_means_back(self):
        away_mode.enter("out", "said", NOW)
        with mock.patch("server.services.perception.faces.facebook") as faces:
            faces.owner_name.return_value = "Alex"
            self.assertIsNone(away_mode.after_faces(["Alex"], NOW + timedelta(minutes=3)))      # still getting ready
            self.assertIsNone(away_mode.after_faces(["Priya"], NOW + timedelta(minutes=30)))     # someone else
            away_mode.after_presence(True, NOW + timedelta(minutes=30))                        # a body isn't enough
            self.assertEqual(away_mode.mode(), "out")
            back = away_mode.after_faces(["Alex"], NOW + timedelta(minutes=30))
        self.assertEqual(back["reason"], "face")
        self.assertIsNone(away_mode.mode())
        self.assertEqual(self.sent, ["clock_show", "clock_close"])

    def test_pc_used_again_means_back_without_the_clock(self):
        away_mode.enter("out", "said", NOW)
        data = away_mode.status(); data["clock"] = False; away_mode._save(data)
        with mock.patch("server.services.location.geo._load", return_value={}), \
                mock.patch("server.services.training.dataset_recorder.pc_state", return_value={"idle_seconds": 3}), \
                mock.patch.object(away_mode, "_push_brief"):
            self.assertIsNone(away_mode.tick(NOW + timedelta(seconds=40)))      # still finishing up at the desk
            self.assertEqual(away_mode.tick(NOW + timedelta(minutes=30)), "back")


class SleepTests(Base):
    def test_good_night_and_good_morning(self):
        with mock.patch("server.services.media.media_timers.timers") as timers, \
                mock.patch("server.services.media.media_timers.ensure_running"):
            reply = away_mode.chat("good night", now=NOW)
        self.assertEqual(reply, "Good night. Away clock on, music stops in 30 minutes or when you fall asleep.")
        timers.add.assert_called_once()
        self.assertTrue(away_mode.quiet())
        with mock.patch.object(away_mode, "morning_extras", return_value=" 53°F in Denver, clear. Nothing on your list today."), \
                mock.patch("server.services.activity.body_state.tracker") as tracker:
            tracker.summary.return_value = {"last_sleep": {"minutes": 430}}
            reply = away_mode.chat("good morning", now=NOW + timedelta(hours=8))
        self.assertIn("You slept 7 hours 10 minutes. 53°F in Denver, clear. Nothing on your list today.", reply)
        self.assertFalse(away_mode.quiet())

    def test_camera_sleep_and_wake(self):
        away_mode.after_body([{"kind": "state", "from": "in_bed", "to": "sleeping"}], NOW)
        self.assertEqual(away_mode.mode(), "sleep")
        self.spotify.pause.assert_not_called()                     # the awareness rule pauses music when asleep
        away_mode.after_body([{"kind": "state", "from": "sleeping", "to": "sitting"}], NOW + timedelta(hours=7))
        self.assertIsNone(away_mode.mode())
        self.assertEqual(away_mode.last_back(NOW + timedelta(hours=7, minutes=1), "sleep")["reason"], "woke")


class AwarenessTests(unittest.TestCase):
    def test_quiet_night_and_briefs(self):
        from server.services.perception.vision_awareness import Awareness, Snapshot

        now = datetime(2026, 11, 30, 23, 0).astimezone()
        quiet = Snapshot(now=now, present=True, body_state="sitting", quiet=True,
                         body_history=[{"kind": "sit_long", "minutes": 60, "at": now.isoformat()}])
        self.assertEqual([n for n in Awareness().evaluate(quiet) if n.say], [])          # said good night: no nudges
        back = Snapshot(now=now, present=True, present_since=now, body_state="standing", away_brief="Welcome back. You were out 2 hours.")
        self.assertEqual([n.say for n in Awareness().evaluate(back)], ["Welcome back. You were out 2 hours."])


if __name__ == "__main__":
    unittest.main()

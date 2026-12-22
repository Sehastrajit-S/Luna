"""Stepping away inside the home: "I'm going to take a bath" → trip, music offer, welcome back, log."""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from server.services.away import plans as away_plans
from server.services.perception import presence  # noqa: E402
from server.services.perception.vision_awareness import Awareness, Snapshot  # noqa: E402

T0 = datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc)


class ParseTests(unittest.TestCase):
    def test_trips(self):
        for text, want in [("I'm going to take a bath", "bath"), ("gonna bathe now", "bath"),
                           ("about to hop in the shower", "shower"), ("brb, bathroom", "bathroom"),
                           ("I need to use the toilet", "bathroom"), ("let me brush my teeth", "teeth"),
                           ("Luna, I'm going to take a quick shower", "shower"), ("bath time", "bath"),
                           ("Good take a bath.", "bath"), ("taking a shower", "shower")]:
            self.assertEqual((away_plans.parse(text) or {}).get("activity"), want, text)

    def test_not_trips(self):
        for text in ["play music on the bathroom speaker", "switch to the bathroom speaker", "I took a bath earlier",
                     "I'm not going to shower today", "where is the bathroom?", "I'm going to clean the bathroom",
                     "the shower is broken", "I'm going to the store"]:
            self.assertIsNone(away_plans.parse(text), text)


class TripFlowTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "presence.json"
        self.patches = [
            mock.patch.object(presence, "_PATH", self.path),
            mock.patch.object(away_plans, "_start_activity", return_value=42),
            mock.patch.object(away_plans, "_finish_activity"),
            mock.patch.object(away_plans, "_bathroom_speaker", return_value="Bathroom"),
        ]
        for p in self.patches:
            p.start()
        # presence functions take path=_PATH as a default bound at import: route them to the temp file
        for name in ("get_plan", "set_plan", "update_plan", "update_last_trip", "record", "status",
                     "trip_left", "trip_back"):
            f = getattr(presence, name)
            p = mock.patch.object(presence, name, side_effect=lambda *a, _f=f, **k: _f(*a, **{"path": self.path, **k}))
            p.start()
            self.patches.append(p)
        away_plans.take_pc_commands()
        presence.record("arrive", at=T0 - timedelta(minutes=30))

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_no_music_offer_without_a_bathroom_speaker(self):
        with mock.patch.object(away_plans, "_bathroom_speaker", return_value=""):
            heard = away_plans.note("I'm going to take a bath", at=T0, music_playing=True)
        self.assertFalse(heard["offer"])
        self.assertNotIn("speaker", heard["say"])

    def test_bath_with_music(self):
        heard = away_plans.note("I'm going to take a bath", at=T0, music_playing=True)
        self.assertEqual(heard["activity"], "bath")
        self.assertIn("bathroom speaker?", heard["say"])
        # "yes" within the minute moves the music: a command for the PC reporter
        self.assertEqual(away_plans.answer_offer("yes please", at=T0 + timedelta(seconds=20)),
                         "Moving the music to the bathroom speaker.")
        cmds = away_plans.take_pc_commands()
        self.assertEqual([c["action"] for c in cmds], ["audio_to"])
        self.assertEqual(cmds[0]["device"], "Bathroom")
        with mock.patch.object(presence, "_now", return_value=T0 + timedelta(seconds=30)):
            away_plans.pc_done([{"id": cmds[0]["id"], "ok": True, "device": "Bathroom Speaker (8642)"}])
        self.assertTrue(presence.get_plan(now=T0)["music"]["ok"])
        # leaves view, back 25 minutes later
        presence.record("leave", at=T0 + timedelta(minutes=2))
        self.assertEqual(presence.get_plan(now=T0 + timedelta(minutes=10))["left"], (T0 + timedelta(minutes=2)).isoformat())
        back = T0 + timedelta(minutes=27)
        status = presence.record("arrive", at=back)
        self.assertIsNone(status["plan"])
        trip = status["last_trip"]
        self.assertEqual((trip["activity"], trip["seconds"]), ("bath", 25 * 60))
        away_plans.after_presence("arrive", status, now=back + timedelta(seconds=3))
        away_plans._finish_activity.assert_called_once_with(42)
        restore = away_plans.take_pc_commands()
        self.assertEqual([c["action"] for c in restore], ["audio_restore"])
        # Luna says so once you're back
        s = presence.status(now=back + timedelta(seconds=5))
        snap = Snapshot(now=back + timedelta(seconds=5), present=True, present_since=back, away_seconds_before=1500,
                        last_trip=s["last_trip"], plan=s["plan"])
        said = [n.say for n in Awareness().evaluate(snap) if n.say]
        self.assertEqual(said, ["Back from your bath. 25 minutes. Music's back on the PC."])

    def test_body_tracker_times_the_trip(self):
        """The camera page's presence already thought you were gone: the body tracker's away / back still counts."""
        presence.record("leave", at=T0 - timedelta(minutes=2))
        away_plans.note("Good take a bath.", at=T0, music_playing=False)
        away_plans.after_body([{"kind": "state", "from": "present", "to": "away"}], at=T0 + timedelta(minutes=1))
        back = T0 + timedelta(minutes=39)
        away_plans.after_body([{"kind": "state", "from": "away", "to": "present"}], at=back)
        trip = presence.status(now=back)["last_trip"]
        self.assertEqual((trip["activity"], trip["seconds"]), ("bath", 38 * 60))
        away_plans._finish_activity.assert_called_once_with(42)

    def test_no_music_no_offer_and_no_answer(self):
        heard = away_plans.note("gonna shower", at=T0, music_playing=False)
        self.assertEqual(heard["say"], "Enjoy your shower.")
        self.assertIsNone(away_plans.answer_offer("yes", at=T0 + timedelta(seconds=5)))

    def test_offer_expires(self):
        away_plans.note("I'm going to take a bath", at=T0, music_playing=True)
        self.assertIsNone(away_plans.answer_offer("yes", at=T0 + timedelta(minutes=2)))
        self.assertEqual(away_plans.take_pc_commands(), [])

    def test_plan_dropped_if_never_left(self):
        away_plans.note("brb bathroom", at=T0, music_playing=False)
        self.assertIsNotNone(presence.get_plan(now=T0 + timedelta(minutes=5)))
        self.assertIsNone(presence.get_plan(now=T0 + timedelta(minutes=20)))

    def test_quick_trip_is_quiet_and_not_heading_out(self):
        away_plans.note("brb bathroom", at=T0, music_playing=False)
        presence.record("leave", at=T0 + timedelta(minutes=1))
        back = T0 + timedelta(minutes=15)
        s = presence.record("arrive", at=back)
        snap = Snapshot(now=back + timedelta(seconds=2), present=True, present_since=back, away_seconds_before=14 * 60,
                        last_trip=s["last_trip"], plan=s["plan"])
        self.assertEqual([n for n in Awareness().evaluate(snap) if n.say], [])   # no "welcome back, you were out"

    def test_bath_cancels_heading_out_nudges(self):
        away_plans.note("I'm heading out to shower", at=T0, music_playing=False)
        s = presence.status(now=T0)
        snap = Snapshot(now=T0 + timedelta(seconds=30), present=True, present_since=T0 - timedelta(minutes=30),
                        leaving_said_at=T0 - timedelta(seconds=1), plan=s["plan"],
                        objects=[{"label": "keys"}])
        self.assertEqual([n.kind for n in Awareness().evaluate(snap)], [])


class ReporterTests(unittest.TestCase):
    def test_pick_output(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        try:
            import pc_activity_reporter as r
        except ImportError:
            self.skipTest("Windows only")
        devices = [{"id": "a", "name": "Headphones (2- 8642)", "active": False},
                   {"id": "b", "name": "Bathroom Speaker (8642)", "active": True},
                   {"id": "c", "name": "Speakers (Realtek(R) Audio)", "active": True}]
        self.assertEqual(r.pick_output(devices, "8642")["id"], "b")
        self.assertIsNone(r.pick_output(devices, "speaker 1"))


if __name__ == "__main__":
    unittest.main()

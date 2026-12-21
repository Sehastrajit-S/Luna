"""Screens: what was said → a command (server/services/system_controls/pc_control.py), the PC-side helpers (scripts/pc_screens.py),
and screens off when you leave / on when you're back."""
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pc_screens  # noqa: E402

from server.services.system_controls import pc_control  # noqa: E402

P = pc_control.parse


class ParseTests(unittest.TestCase):
    def test_windows_to_screens(self):
        self.assertEqual(P("put chrome on the left monitor"),
                         {"action": "window_place", "target": "chrome", "monitor_ref": "left", "layout": "full"})
        self.assertEqual(P("Luna, move Spotify to the TV")["monitor_ref"], "tv")
        self.assertEqual(P("throw this on the other screen")["target"], "this")
        self.assertEqual(P("send VS Code to the right screen")["target"], "vs code")
        self.assertEqual(P("move discord to the odyssey")["monitor_ref"], "odyssey")

    def test_layouts(self):
        self.assertEqual(P("make chrome full screen"), {"action": "window_place", "target": "chrome", "monitor_ref": None, "layout": "full"})
        self.assertEqual(P("snap this to the left"), {"action": "window_place", "target": "this", "monitor_ref": None, "layout": "left"})
        self.assertEqual(P("put spotify on the right half")["layout"], "right")
        self.assertEqual(P("put spotify on the right half")["monitor_ref"], None)
        self.assertEqual(P("put chrome on the left half of the right monitor"),
                         {"action": "window_place", "target": "chrome", "monitor_ref": "right", "layout": "left"})

    def test_pages_and_sites(self):
        news = P("put the news on the left monitor")
        self.assertEqual((news["action"], news["page"], news["monitor_ref"]), ("open_on", "news", "left"))
        self.assertEqual(P("put the live news on the TV")["page"], "live")
        self.assertEqual(P("put the dashboard on the side screen")["page"], "news,music,day")
        self.assertEqual(P("show my day on the second monitor")["page"], "day")
        yt = P("open youtube on the right screen")
        self.assertEqual((yt["action"], yt["url"]), ("open_on", "https://www.youtube.com"))

    def test_screens_power(self):
        self.assertEqual(P("turn off the screens"), {"action": "screens_off"})
        self.assertEqual(P("monitors off"), {"action": "screens_off"})
        self.assertEqual(P("turn the screens on"), {"action": "screens_on"})
        self.assertEqual(P("don't turn the screens off when I leave"), {"action": "auto_screens", "on": False})
        self.assertEqual(P("turn the screens off when I leave"), {"action": "auto_screens", "on": True})

    def test_not_screen_commands(self):
        for text in ["put the news on", "what's on the left", "play hot hits tamil", "turn off the lights",
                     "open chrome", "show me the news", "what time is it", "I left my keys on the table"]:
            self.assertIsNone(P(text), text)


class ResultTests(unittest.TestCase):
    def test_round_trip_and_words(self):
        cmd = P("put chrome on the left monitor")
        pc_control.screens = [{"name": "Odyssey G40B", "position": "left"}, {"name": "LS32AG55x", "position": "right"}]
        answer = {}

        def pc():                                     # the reporter: takes the command, answers
            for _ in range(50):
                todo = pc_control.take()
                if todo:
                    pc_control.done([{"id": todo[0]["id"], "ok": True, "app": "chrome.exe", "monitor": "Odyssey G40B",
                                      "position": "left", "layout": "full"}])
                    return
                threading.Event().wait(0.02)

        t = threading.Thread(target=pc)
        t.start()
        with mock.patch.object(pc_control, "_audit"):
            answer["text"] = pc_control.run(cmd)
        t.join()
        self.assertEqual(answer["text"], "Chrome is on the left screen (Odyssey G40B), full screen.")

    def test_no_reporter(self):
        cmd = P("turn off the screens")
        with mock.patch.object(pc_control, "WAIT_FOR_PC", 0.05), mock.patch.object(pc_control, "_audit"):
            sent = pc_control.send("screens_off")
            self.assertIsNone(pc_control.wait(sent["id"], timeout=0.05))
        self.assertEqual(pc_control.take(), [])          # dropped, so it can't fire later out of the blue
        self.assertIn("isn't running", pc_control.describe(cmd, None))

    def test_errors_name_the_screens(self):
        text = pc_control.describe(P("move spotify to the TV"),
                                   {"ok": False, "error": "no screen called “tv”", "monitors": ["Odyssey G40B"]})
        self.assertEqual(text, "I couldn't do that: no screen called “tv”. Connected: Odyssey G40B.")


class AutoScreensTests(unittest.TestCase):
    NOW = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)

    def setUp(self):
        pc_control._auto.update(off_by_us=False, off_at=None)
        pc_control.take()
        self.prefs = mock.patch.object(pc_control, "PREFS_PATH", Path(tempfile.mkdtemp()) / "p.json")
        self.prefs.start()

    def tearDown(self):
        self.prefs.stop()

    def run_with(self, present, away_s, state, idle, call=False, sample_age=2):
        body = {"state": state, "last_sample": (self.NOW - timedelta(seconds=sample_age)).isoformat()}
        pres = {"present": present, "away_seconds": away_s}
        with mock.patch("server.services.activity.body_state.tracker") as tr, \
                mock.patch("server.services.perception.presence.status", return_value=pres), \
                mock.patch.object(pc_control, "_audit"):
            tr.snapshot.return_value = body
            return pc_control.auto_screens({"idle_seconds": idle, "call": call}, now=self.NOW)

    def test_off_when_gone_then_on_when_back(self):
        self.assertEqual(self.run_with(False, 180, "away", idle=200), "screens_off")
        self.assertEqual([c["action"] for c in pc_control.take()], ["screens_off"])
        self.assertIsNone(self.run_with(False, 400, "away", idle=500))           # stays off, once
        self.assertEqual(self.run_with(True, 0, "present", idle=0), "screens_on")
        self.assertEqual([c["action"] for c in pc_control.take()], ["screens_on"])

    def test_asleep_in_bed_also_turns_them_off(self):
        self.assertEqual(self.run_with(False, 600, "sleeping", idle=600), "screens_off")

    def test_not_while_typing_on_a_call_too_soon_or_camera_off(self):
        self.assertIsNone(self.run_with(False, 180, "away", idle=5))             # someone's using the PC
        self.assertIsNone(self.run_with(False, 180, "away", idle=200, call=True))
        self.assertIsNone(self.run_with(False, 60, "away", idle=200))            # only a minute
        self.assertIsNone(self.run_with(False, 180, "away", idle=200, sample_age=300))   # camera page closed
        self.assertIsNone(self.run_with(True, 0, "present", idle=900))           # still here, just reading

    def test_switched_off(self):
        pc_control.set_pref(auto_screens=False)
        self.assertIsNone(self.run_with(False, 600, "away", idle=600))


class HelperTests(unittest.TestCase):
    MONS = pc_screens.name_positions([
        {"name": "LS32AG55x", "primary": False, "rect": [1920, 0, 4480, 1440], "work": [1920, 0, 4480, 1400]},
        {"name": "Odyssey G40B", "primary": True, "rect": [0, 0, 1920, 1080], "work": [0, 0, 1920, 1032]},
        {"name": "LG TV SSCR2", "primary": False, "rect": [4480, 0, 8320, 2160], "work": [4480, 0, 8320, 2160]},
    ])

    def test_positions(self):
        self.assertEqual([(m["name"], m["position"]) for m in self.MONS],
                         [("Odyssey G40B", "left"), ("LS32AG55x", "middle"), ("LG TV SSCR2", "right")])

    def test_pick(self):
        pick = lambda ref: (pc_screens.pick_monitor(self.MONS, ref)[0] or {}).get("name")
        self.assertEqual(pick("left"), "Odyssey G40B")
        self.assertEqual(pick("middle"), "LS32AG55x")
        self.assertEqual(pick("tv"), "LG TV SSCR2")
        self.assertEqual(pick("main"), "Odyssey G40B")
        self.assertEqual(pick("other"), "LS32AG55x")
        self.assertEqual(pick("2"), "LS32AG55x")
        self.assertEqual(pick("ls32ag55x"), "LS32AG55x")
        one = pc_screens.name_positions([{"name": "Odyssey G40B", "primary": True, "rect": [0, 0, 1920, 1080]}])
        self.assertEqual(pc_screens.pick_monitor(one, "left"), (None, "there's only one screen"))
        self.assertEqual(pc_screens.pick_monitor(one, "tv")[1], "no screen called “tv”")

    def test_layout_rect(self):
        work = [0, 0, 1920, 1040]
        self.assertEqual(pc_screens.layout_rect(work, "left"), [0, 0, 960, 1040])
        self.assertEqual(pc_screens.layout_rect(work, "bottom-right"), [960, 520, 1920, 1040])
        self.assertEqual(pc_screens.layout_rect(work, "full"), work)

    def test_match_window(self):
        wins = [{"title": "◐ setup", "exe": "windowsterminal.exe"}, {"title": "Luna - Google Chrome", "exe": "chrome.exe"},
                {"title": "Spotify Premium", "exe": "spotify.exe"}, {"title": "Base repo - Visual Studio Code", "exe": "code.exe"}]
        m = lambda t: (pc_screens.match_window(wins, t) or {}).get("exe")
        self.assertEqual(m("chrome"), "chrome.exe")
        self.assertEqual(m("the spotify window"), "spotify.exe")
        self.assertEqual(m("vs code"), "code.exe")
        self.assertEqual(m("this"), "windowsterminal.exe")
        self.assertEqual(m("luna"), "chrome.exe")
        self.assertIsNone(m("photoshop"))


if __name__ == "__main__":
    unittest.main()

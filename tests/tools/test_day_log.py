"""My day: half-hour slots of what the user was doing."""
import sys
import tempfile
import unittest
from unittest import mock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from server.services.activity import day_log  # noqa: E402

TZ = "America/Denver"        # UTC-7 in November
DAY = date(2026, 11, 29)


def utc(h, m=0):
    """Local (Denver) wall time on DAY, as a UTC ISO string."""
    return (datetime(2026, 11, 29, h, m, tzinfo=timezone.utc) + timedelta(hours=7)).isoformat()


class BuildTests(unittest.TestCase):
    def build(self, now_h=16, **kw):
        args = {"body": [], "trips": [], "pc": [], "activities": []}
        args.update(kw)
        now = datetime.fromisoformat(utc(now_h))
        return day_log.build(DAY, TZ, now, **args)

    def test_nap_in_bed_then_asleep(self):
        d = self.build(body=[{"state": "sitting", "start": utc(14, 0), "end": utc(14, 50)},
                             {"state": "in_bed", "start": utc(14, 50), "end": utc(14, 58)},
                             {"state": "sleeping", "start": utc(14, 58), "end": utc(15, 8)},
                             {"state": "present", "start": utc(15, 8), "end": utc(15, 17)}])
        by_start = {s["start"]: s for s in d["slots"]}
        slot = by_start[utc(14, 30)]
        self.assertEqual([(x["what"], x["minutes"]) for x in slot["doing"]],
                         [("Sitting", 20), ("In bed", 8), ("Asleep", 2)])
        self.assertEqual(by_start[utc(15, 0)]["doing"][0], {"what": "In the room", "minutes": 9})

    def test_priority_trip_over_away_and_pc_over_sitting(self):
        d = self.build(body=[{"state": "sitting", "start": utc(10, 0), "end": utc(10, 30)},
                             {"state": "away", "start": utc(10, 30), "end": utc(11, 0)}],
                       pc=[{"app": "Terminal", "call": False, "idle": False, "start": utc(10, 0), "end": utc(10, 20)}],
                       trips=[{"activity": "bath", "left": utc(10, 35), "back": utc(11, 0)}])
        by_start = {s["start"]: s for s in d["slots"]}
        self.assertEqual([x["what"] for x in by_start[utc(10, 0)]["doing"]], ["On the PC: Terminal", "Sitting"])
        self.assertEqual([(x["what"], x["minutes"]) for x in by_start[utc(10, 30)]["doing"]],
                         [("Bath", 25), ("Out of the room", 5)])

    def test_call_beats_pc_and_idle_pc_is_ignored(self):
        d = self.build(pc=[{"app": "WhatsApp", "call": True, "idle": False, "start": utc(9, 0), "end": utc(9, 20)},
                           {"app": "Chrome", "call": False, "idle": True, "start": utc(9, 20), "end": utc(9, 30)}])
        self.assertEqual(d["slots"][0]["doing"], [])          # nothing tracked before 9:00: one empty row
        slot = {s["start"]: s for s in d["slots"]}[utc(9, 0)]
        self.assertEqual([x["what"] for x in slot["doing"]], ["On a call"])

    def test_using_the_pc_beats_a_camera_in_bed_guess(self):
        d = self.build(body=[{"state": "in_bed", "start": utc(9, 0), "end": utc(10, 0)}],
                       pc=[{"app": "Chrome", "call": False, "idle": False, "start": utc(9, 0), "end": utc(9, 40)},
                           {"app": "Chrome", "call": False, "idle": True, "start": utc(9, 40), "end": utc(10, 0)}])
        totals = {t["what"]: t["minutes"] for t in d["totals"]}
        self.assertEqual(totals, {"On the PC: Chrome": 40, "In bed": 20})

    def test_same_thing_merges_and_music_is_listed(self):
        d = self.build(now_h=3, body=[{"state": "sleeping", "start": utc(0, 0), "end": utc(3, 0)}],
                       activities=[{"title": "Beast Mode by Anirudh", "start": datetime.fromisoformat(utc(2, 40)),
                                    "end": datetime.fromisoformat(utc(2, 44)), "music": True}])
        self.assertEqual(len(d["slots"]), 2)          # 0:00–2:30 asleep as one row, then the slot with music
        self.assertEqual((d["slots"][0]["start"], d["slots"][0]["end"]), (utc(0, 0), utc(2, 30)))
        self.assertEqual(d["slots"][1]["music"], ["Beast Mode by Anirudh"])
        self.assertEqual(d["totals"], [{"what": "Asleep", "minutes": 180}])

    def test_open_trip_runs_to_now(self):
        d = self.build(now_h=12, trips=[{"activity": "shower", "left": utc(11, 50), "back": None}])
        self.assertEqual(d["slots"][-1]["doing"], [{"what": "Shower", "minutes": 10}])


class PcHistoryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "pc.json"
        day_log._pc_open = None
        day_log._pc_saved = None

    def test_segments(self):
        t0 = datetime(2026, 11, 29, 17, 0, tzinfo=timezone.utc)
        for i in range(5):
            day_log.pc_seen({"app": "Terminal", "idle_seconds": 3}, at=t0 + timedelta(seconds=3 * i), path=self.path)
        day_log.pc_seen({"app": "Chrome", "idle_seconds": 1}, at=t0 + timedelta(seconds=15), path=self.path)
        day_log.pc_seen({"app": "Chrome", "idle_seconds": 1}, at=t0 + timedelta(minutes=5), path=self.path)  # gap
        segs = day_log.pc_segments(self.path)
        self.assertEqual([(s["app"], s["start"][-14:-6], s["end"][-14:-6]) for s in segs],
                         [("Terminal", "17:00:00", "17:00:15"), ("Chrome", "17:00:15", "17:00:15"),
                          ("Chrome", "17:05:00", "17:05:00")])

    def test_a_disk_that_cant_save_doesnt_fail_the_report(self):
        # The server's NTFS data disk once refused the rename (Errno 22) and every PC report became a 500.
        t0 = datetime(2026, 11, 29, 17, 0, tzinfo=timezone.utc)
        with mock.patch.object(day_log, "_pc_write", side_effect=OSError(22, "Invalid argument")), \
                self.assertLogs("server.services.activity.day_log", "WARNING"):
            day_log.pc_seen({"app": "Terminal", "idle_seconds": 3}, at=t0, path=self.path)
            day_log.pc_seen({"app": "Chrome", "idle_seconds": 3}, at=t0 + timedelta(seconds=5), path=self.path)
        self.assertEqual(day_log.pc_segments(self.path)[-1]["app"], "Chrome")    # still known, in memory
        day_log.pc_seen({"app": "Chrome", "idle_seconds": 3}, at=t0 + timedelta(minutes=2), path=self.path)
        self.assertEqual(day_log.pc_segments(self.path)[-1]["end"][-14:-6], "17:02:00")   # saved once it works



class DescribeTests(unittest.TestCase):
    def test_summary_groups_pc_apps(self):
        day = {"totals": [{"what": "Out of the room", "minutes": 248}, {"what": "On the PC: chrome.exe", "minutes": 168},
                          {"what": "On the PC: discord.exe", "minutes": 11}, {"what": "Bath", "minutes": 38},
                          {"what": "Sitting", "minutes": 3}],
               "slots": [{"activities": ["Taking a bath"]}]}
        self.assertEqual(day_log.describe(day),
                         "So far today: out of the room 4h 8m, on the PC (chrome, discord) 2h 59m and bath 38m. Also: Taking a bath.")
        self.assertIn("haven't tracked", day_log.describe({"totals": []}))

    def test_questions(self):
        for q in ["what did I do today", "What have I been doing today?", "how was my day", "summarize my day",
                  "what have I done so far today"]:
            self.assertTrue(day_log._DAY_RE.match(q), q)
        for q in ["what did I do wrong", "what should I do today", "what's on my calendar today"]:
            self.assertFalse(day_log._DAY_RE.match(q), q)


if __name__ == "__main__":
    unittest.main()

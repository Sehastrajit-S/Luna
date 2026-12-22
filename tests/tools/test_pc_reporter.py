"""PC activity reporter (scripts/pc_activity_reporter.py) and the server side that keeps its last report."""
import importlib.util
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == "win32", "the reporter runs on the Windows PC")
class CallDetectionTests(unittest.TestCase):
    def setUp(self) -> None:
        spec = importlib.util.spec_from_file_location("pc_reporter", ROOT / "scripts" / "pc_activity_reporter.py")
        self.r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.r)

    def test_another_app_on_the_mic_is_a_call(self) -> None:
        self.assertEqual(self.r.on_call("code.exe", "main.py", ["discord.exe"]),
                         (True, "microphone in use by discord.exe"))

    def test_browser_calls_are_found_by_window_title(self) -> None:
        for title in ("Meet - abc-defg-hij - Google Chrome", "Zoom Meeting", "Calling Mum - WhatsApp",
                      "Microsoft Teams - Meeting with Sam"):
            self.assertTrue(self.r.on_call("chrome.exe", title, [])[0], title)
        for title in ("YouTube - Google Chrome", "Recalling memories - Docs", "Meetup ideas - Notes"):
            self.assertFalse(self.r.on_call("chrome.exe", title, [])[0], title)

    def test_luna_and_browsers_holding_the_mic_are_not_calls(self) -> None:
        for exe in ("chrome.exe", "electron.exe", "luna-backend.exe"):
            self.assertIn(exe, self.r.NOT_A_CALL)

    def test_reads_this_pc(self) -> None:
        app, _title = self.r.foreground()
        self.assertIsInstance(app, str)
        self.assertGreaterEqual(self.r.idle_seconds(), 0)
        self.assertIsInstance(self.r.mic_users(), list)


class ServerSideTests(unittest.TestCase):
    def test_a_report_is_kept_while_fresh(self) -> None:
        from server.services.training import dataset_recorder as d

        with mock.patch.object(d, "_pc", None):
            self.assertIsNone(d.pc_state())
            d.report_pc({"app": "discord.exe", "title": "x", "idle_seconds": 3, "call": True,
                         "call_reason": "microphone in use by discord.exe", "mic_apps": ["discord.exe"]})
            state = d.pc_state()
            self.assertEqual((state["app"], state["call"], state["mic_apps"]), ("discord.exe", True, ["discord.exe"]))
            later = d._now() + timedelta(seconds=40)
            with mock.patch.object(d, "_now", return_value=later):
                self.assertIsNone(d.pc_state())        # the reporter stopped: no stale "on a call"



@unittest.skipUnless(sys.platform == "win32", "the reporter runs on the Windows PC")
class StaleMicTests(unittest.TestCase):
    def test_old_in_use_mark_is_stale(self):
        spec = importlib.util.spec_from_file_location("pc_reporter", ROOT / "scripts" / "pc_activity_reporter.py")
        r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r)
        _stale = r._stale
        now = 1_800_000_000.0
        ft = lambda unix: int((unix + 11644473600) * 1e7)
        self.assertFalse(_stale(ft(now - 3600), now))           # an hour-long call: real
        self.assertTrue(_stale(ft(now - 3 * 86400), now))       # "in use" since three days ago: a leftover


class SwitchOutputTests(unittest.TestCase):
    """Luna's server has no speakers: "switch to the bathroom speaker" is done by the PC."""

    def switch(self, answer):
        from server.services.system_controls import pc_control
        with mock.patch.object(pc_control, "wait", return_value=answer), mock.patch.object(pc_control, "_audit") as audit:
            said = pc_control.switch_output("8642", "bathroom")
        self.assertEqual(pc_control.take()[-1], {**audit.call_args.args[0]})
        return said, audit.call_args.args[0]

    def test_it_says_what_the_pc_did(self) -> None:
        said, cmd = self.switch({"ok": True, "device": "Headphones (8642)"})
        self.assertEqual((said, cmd["action"], cmd["device"]), ("switched to Headphones (8642)", "audio_to", "8642"))
        self.assertTrue(self.switch({"ok": False, "error": "no connected output matching '8642'"})[0].startswith("error: not switched to 'bathroom'"))
        self.assertIn("didn't answer", self.switch(None)[0])


class GameTests(unittest.TestCase):
    def test_unasked_for_work_waits_while_something_is_full_screen(self) -> None:
        from server.services.training import dataset_recorder
        from server.services.scheduler import jobs

        work = (jobs.vision_aware_checkin, jobs.companion_check_in, jobs.learn_quiet_conversations,
                jobs.proactive_commitment_followup)
        with mock.patch.object(jobs, "SessionLocal", side_effect=RuntimeError("ran")):
            with mock.patch.object(dataset_recorder, "pc_state", return_value={"full_screen": True}):
                for job in work:
                    job()
            for state in ({"full_screen": False}, {}, None):          # an older reporter, or none: as before
                with mock.patch.object(dataset_recorder, "pc_state", return_value=state):
                    with self.assertRaises(RuntimeError):
                        jobs.vision_aware_checkin()


if __name__ == "__main__":
    unittest.main()

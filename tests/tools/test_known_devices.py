"""\"What devices can you see?\" (server/services/perception/known_devices.py), the PC's device list, and emojis left out of speech."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.training import dataset_recorder
from server.services.perception import known_devices
from server.services.system_controls import pc_control

ROOT = Path(__file__).resolve().parents[2]
DEVICES = [{"name": "DESK", "os": "windows", "online": True, "self": True}, {"name": "iphone181", "os": "iOS", "online": True},
           {"name": "server", "os": "linux", "online": False}]


class AskedTests(unittest.TestCase):
    def test_phrases(self) -> None:
        for text in ("what devices can you see", "can i ask what devices can u see", "Luna, what devices are connected right now?",
                     "which devices do you have access to", "list my devices", "show me the devices on my network",
                     "tell me what devices you can see", "what devices do I have"):
            self.assertTrue(known_devices.asked(text), text)
        for text in ("what devices should I buy", "what audio devices do you have", "how do medical devices work", "what can you see"):
            self.assertFalse(known_devices.asked(text), text)


class AnswerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spotify = mock.MagicMock(is_connected=True)
        self.spotify._client.return_value.devices.return_value = {"devices": [{"name": "Fire TV"}]}
        for p in (mock.patch.object(dataset_recorder, "_pc", None), mock.patch("server.plugins.spotify.client.spotify_service", self.spotify),
                  mock.patch("server.services.away.mode._camera_on", return_value=False), mock.patch.object(pc_control, "screens", [{"name": "LG"}])):
            p.start()
            self.addCleanup(p.stop)

    def test_live_list(self) -> None:
        dataset_recorder.report_pc({"app": "x", "devices": DEVICES})
        self.assertEqual(known_devices.read()[0], "I can see 2 devices online on your network: DESK (this PC) and iphone181 (Apple). "
                         "Offline: server. Your PC's screen: LG. Spotify can play on Fire TV. The camera is off.")

    def test_unreadable_is_not_no_devices(self) -> None:
        self.assertIn("isn't reporting", known_devices.answer())
        dataset_recorder.report_pc({"app": "x", "devices": None})
        self.assertIn("can't read your Tailscale network", known_devices.answer())
        self.spotify._client.return_value.devices.side_effect = RuntimeError("down")
        self.assertIn("couldn't check Spotify", known_devices.answer())


@unittest.skipUnless(sys.platform == "win32", "the reporter runs on the Windows PC")
class ReporterTests(unittest.TestCase):
    def test_names_from_tailscale(self) -> None:
        spec = importlib.util.spec_from_file_location("pc_reporter", ROOT / "scripts" / "pc_activity_reporter.py")
        r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r)
        got = r.devices_of({"Self": {"HostName": "DESK", "OS": "windows"},
                            "Peer": {"a": {"HostName": "localhost", "DNSName": "ipad.tail.ts.net.", "OS": "iOS", "Online": True}}})
        self.assertEqual([(d["name"], d["online"], d["self"]) for d in got], [("DESK", True, True), ("ipad", True, False)])


class SpeechTests(unittest.TestCase):
    def test_emojis_are_not_spoken(self) -> None:
        from server.services.voice.service import VoiceService

        say = lambda text: VoiceService._tts_normalize(VoiceService.__new__(VoiceService), text)      # noqa: E731
        self.assertEqual(say("Done \U0001F389! At 3 PM ⏰."), "Done! At 3 PM.")
        self.assertEqual(say("❤️"), "")
        self.assertEqual(say("5°C, naïve"), "5°C, naïve")


if __name__ == "__main__":
    unittest.main()

"""'Open Slack on my PC', 'pull up live news on the computer' (server/services/system_controls/pc_control.py parse_open)."""
import unittest

from tests.tools import _bootstrap  # noqa: F401

from server.services.system_controls import pc_control  # noqa: E402


class PcOpenTests(unittest.TestCase):
    def test_on_my_pc(self):
        self.assertEqual(pc_control.parse_open("open chrome on my pc"), {"action": "launch", "target": "chrome", "label": "chrome"})
        self.assertEqual(pc_control.parse_open("open discord on pc")["target"], "discord")
        self.assertEqual(pc_control.parse_open("pull up live news on pc")["page"], "live")
        self.assertEqual(pc_control.parse_open("put live news on my pc")["page"], "live")
        self.assertEqual(pc_control.parse_open("pull up the latest news on the computer")["page"], "news")
        self.assertEqual(pc_control.parse_open("open youtube on my pc")["url"], "https://www.youtube.com")

    def test_plain_open_is_for_the_pc_only_when_asked(self):
        self.assertIsNone(pc_control.parse_open("open slack"))
        self.assertEqual(pc_control.parse_open("open slack", pc_only=True)["target"], "slack")

    def test_not_for_the_pc(self):
        for q in ["show me the news", "pull up live news", "play some jazz", "open the door", "open it on my pc"]:
            self.assertIsNone(pc_control.parse_open(q, pc_only=True), q)


if __name__ == "__main__":
    unittest.main()

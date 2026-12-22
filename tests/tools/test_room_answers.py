"""Room answers from the camera memory: the chat tools and the instant answers (server/services/perception/room_answers.py)."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401


class RoomAnswerTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception import presence, scene_memory

        self.m = scene_memory
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for target, value in ((scene_memory, Path(self.dir.name) / "scene.json"), (presence, Path(self.dir.name) / "p.json")):
            patcher = mock.patch.object(target, "_PATH", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("PROBATION_ROUNDS", 1), ("PROBATION_SPAN", timedelta(0))):
            patcher = mock.patch.object(scene_memory, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        now = datetime.now(timezone.utc)
        self.now = now
        scene_memory.observe([{"label": "desk", "box": [0.0, 0.6, 0.4, 1.0]}, {"label": "keys", "box": [0.1, 0.7, 0.2, 0.8]},
                              {"label": "lamp", "box": [0.7, 0.1, 0.8, 0.3]}], now - timedelta(minutes=30), scene_memory._PATH)
        scene_memory.observe([{"label": "keys", "box": [0.72, 0.32, 0.8, 0.4]}], now - timedelta(minutes=10),
                             scene_memory._PATH)

    def test_where_is(self) -> None:
        from server.services.perception.room_answers import where_is

        text = where_is("my keys")
        self.assertTrue(text.startswith("The key: "), text)
        self.assertIn("10 minutes ago", text)
        self.assertEqual(where_is("passport"), "I haven't seen a passport on the camera.")

    def test_what_changed_and_near(self) -> None:
        from server.services.perception.room_answers import what_changed, whats_near

        changed = what_changed(60)
        self.assertIn("the key moved from", changed.lower())
        self.assertEqual(what_changed(5), "Nothing has changed in the last 5 minutes.")
        self.assertIn("lamp", whats_near("keys"))

    def test_inventory_now_usual_and_earlier(self) -> None:
        from server.services.perception import room_answers

        objects = [
            {"id": "a", "label": "bed", "seen": 466, "minutes_ago": 300},
            {"id": "a2", "label": "bed", "seen": 394, "minutes_ago": 200},              # same bed, another angle
            {"id": "b", "label": "box", "seen": 445, "minutes_ago": 1},
            {"id": "c", "label": "box", "seen": 363, "minutes_ago": 1},
            {"id": "d", "label": "watch", "seen": 3, "minutes_ago": 600},
            {"id": "e", "label": "pillow", "seen": 2, "minutes_ago": 120},
            {"id": "f", "label": "exercise bike", "seen": 1, "minutes_ago": 200},     # one sighting: left out
            {"id": "g", "label": "shelf", "seen": 391, "minutes_ago": 2},
            {"id": "h", "label": "shelf", "seen": 96, "minutes_ago": 30},
        ]
        with mock.patch.object(room_answers, "_snap", return_value={"objects": objects, "events": []}):
            text = room_answers.inventory()
        self.assertTrue(text.startswith("In view now: 2 boxes, shelf."), text)       # one shelf in view now
        self.assertIn("Usually here: bed.", text)
        self.assertIn("Seen earlier: pillow (2 hours ago), watch (10 hours ago).", text)
        self.assertNotIn("exercise bike", text)

    def test_inventory_questions(self) -> None:
        from server.services.perception import room_answers

        with mock.patch.object(room_answers, "inventory", return_value="LIST"):
            for q in ["list everything in my room", "what's in my room?", "what do I have in my room",
                      "list all the things in my room", "what's in here right now", "Luna, what is in the room"]:
                self.assertEqual(room_answers.fast_answer(q), "LIST", q)
            self.assertIsNone(room_answers.fast_answer("what's in the news"))

    def test_instant_answers(self) -> None:
        from server.services.perception.room_answers import fast_answer

        self.assertIn("The key:", fast_answer("Where are my keys?"))
        self.assertIn("The key:", fast_answer("Luna, where did I leave my keys"))
        self.assertIn("moved", fast_answer("what changed?"))
        # Not in memory, or not a room question: the chat model handles it (with the tools)
        self.assertIsNone(fast_answer("where is my passport"))
        self.assertIsNone(fast_answer("where is the nearest costco"))
        self.assertIsNone(fast_answer("tell me a joke"))
        self.assertIsNone(fast_answer("how long have I been here"))     # no presence recorded: nothing to say

    def test_time_here(self) -> None:
        from server.services.perception import presence
        from server.services.perception.room_answers import fast_answer

        presence.record("arrive", self.now - timedelta(minutes=75), presence._PATH)
        self.assertEqual(fast_answer("how long have I been here?"), "You've been here 1 hour 15 minutes.")

    def test_chat_tools_run_through_the_executor(self) -> None:
        import asyncio

        from server.services.tool_runner.executor import execute_tool_call

        run = lambda tool, args: asyncio.run(execute_tool_call({"tool": tool, "args": args}, None, 0))   # noqa: E731
        self.assertTrue(run("room_where_is", {"thing": "keys"}).startswith("The key: "))
        self.assertIn("moved", run("room_changes", {"minutes": 60}))
        self.assertIn("lamp", run("room_near", {"thing": "keys"}))


if __name__ == "__main__":
    unittest.main()

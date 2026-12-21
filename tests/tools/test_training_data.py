"""Training data for the future unified model (server/services/training/training_data.py)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.training import training_data as td  # noqa: E402


class CleanAndScoreTests(unittest.TestCase):
    def test_cleaning(self):
        self.assertEqual(td.clean_user("how to reach union station\n\n[Deskspace: answer in one or two…]"), "how to reach union station")
        self.assertEqual(td.clean_user("where are my keys\n\n[Background from the live camera …]"), "where are my keys")
        self.assertEqual(td.clean_reply("Paris (vision-123.jpg, a city) [SILENT:]"), "Paris")

    def test_scores(self):
        good, why = td.score({"kind": "trace", "user": "how far is the airport", "answer": "14 minutes drive.",
                              "route": "shortcut:travel", "next_signal": "positive"})
        self.assertGreater(good, 0.8)
        bad, why = td.score({"kind": "chat", "user": "what did I do today", "answer": "You had your dentist appointment at 2 PM.",
                             "next_signal": "correction"})
        self.assertLess(bad, td.AUTO_LOW)
        self.assertIn("you corrected it next", why)
        self.assertIn("mentions appointments with no tool looked at", why)
        marker, why = td.score({"kind": "chat", "user": "how long have I been sitting", "answer": "I'll check. [SEARCH:conversation]"})
        self.assertIn("stray command marker", why)


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for name, value in (("ROOT", self.dir), ("REVIEW_PATH", self.dir / "review.json"), ("EXPORT_DIR", self.dir / "export"),
                            ("DATASETS", self.dir / "datasets")):
            p = mock.patch.object(td, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(td, "_from_database", return_value=[])
        p.start()
        self.addCleanup(p.stop)
        td._cache.update(at=0.0, items=[])

    def test_trace_review_export(self):
        ctx = SimpleNamespace(temporary=False, is_business=False, conv=SimpleNamespace(id=7), user_message="add milk to my list",
                              history=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hey."}],
                              route="agent_loop", tool_trace=[{"tool": "create_task", "args": {"title": "Milk"}, "result": "Added", "error": False}],
                              tools_used=["create_task"], tool_errors=0, full_response="Added milk.", attachment_ids=[], voice=False)
        td.record_trace(ctx, 501)
        items = td.candidates(force=True)
        self.assertEqual(len(items), 1)
        c = items[0]
        self.assertEqual((c["kind"], c["status"], c["user"]), ("trace", "pending", "add milk to my list"))
        td.review(c["id"], "approved", "Added milk to your list.")
        out = td.export()
        self.assertEqual(out["examples"], 1)
        ex = json.loads((self.dir / "export" / "luna-sft.jsonl").read_text(encoding="utf-8"))
        roles = [m["role"] for m in ex["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "user", "assistant", "tool", "assistant"])
        self.assertEqual(ex["messages"][4]["tool_calls"][0]["function"]["name"], "create_task")
        self.assertEqual(ex["messages"][-1]["content"], "Added milk to your list.")

    def test_temporary_chats_are_never_recorded(self):
        td.record_trace(SimpleNamespace(temporary=True), 1)
        self.assertEqual(td.candidates(force=True), [])


if __name__ == "__main__":
    unittest.main()

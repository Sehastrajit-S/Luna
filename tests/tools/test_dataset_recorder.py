"""Training-data recording for Visual intelligence (server/services/training/dataset_recorder.py)."""
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401


class DescriptionTests(unittest.TestCase):
    def test_parse_description(self) -> None:
        from server.services.training.dataset_recorder import parse_description

        text = """```json
        {"summary": "A bedroom with a desk.", "activity": "sitting at the desk, typing",
         "objects": [{"name": "Coffee mugs", "bbox_2d": [100, 50, 200, 150], "color": "white", "material": "ceramic",
                      "state": "empty"},
                     {"name": "", "bbox_2d": [0, 0, 1, 1]}, {"name": "laptop", "state": "open"}],
         "relations": [{"subject": "mug", "relation": "on", "object": "desk"}, {"subject": "lamp"}],
         "qa": [{"q": "Is the laptop open?", "a": "Yes"}, {"q": "", "a": "x"}]}
        ```"""
        d = parse_description(text, 1000, 500)
        self.assertEqual(d["summary"], "A bedroom with a desk.")
        self.assertEqual(d["activity"], "sitting at the desk, typing")
        mug = d["objects"][0]
        self.assertEqual((mug["name"], mug["canonical"], mug["state"]), ("Coffee mugs", "mug", "empty"))
        self.assertEqual(mug["box"], [0.1, 0.1, 0.2, 0.3])
        self.assertEqual([o["name"] for o in d["objects"]], ["Coffee mugs", "laptop"])   # nameless dropped
        self.assertEqual(d["relations"], [{"subject": "mug", "relation": "on", "object": "desk"}])
        self.assertEqual(d["qa"], [{"q": "Is the laptop open?", "a": "Yes"}])

    def test_a_reply_cut_off_by_the_length_limit_is_salvaged(self) -> None:
        from server.services.training.dataset_recorder import parse_description

        text = (
            '```json\n{\n  "summary": "A person wearing headphones in a \\"cluttered\\" room.",\n'
            '  "activity": "listening",\n  "objects": [\n'
            '    {"name": "headphones", "bbox_2d": [378, 242, 737, 643], "color": "black", "state": "on"},\n'
            '    {"name": "red chair", "bbox_2d": [765, 322, 1174, 728], "color": "red"},\n'
            '    {"name": "clothing", "bbox_2d": [0, 293, 2'                      # cut off here
        )
        d = parse_description(text, 1280, 720)
        self.assertEqual(d["summary"], 'A person wearing headphones in a "cluttered" room.')
        self.assertEqual(d["activity"], "listening")
        self.assertEqual([o["name"] for o in d["objects"]], ["headphones", "red chair"])

    def test_unparseable_reply_is_empty(self) -> None:
        from server.services.training.dataset_recorder import parse_description

        self.assertEqual(parse_description("I can't see anything.", 10, 10)["objects"], [])


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.training import dataset_recorder

        self.r = dataset_recorder
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = mock.patch.object(dataset_recorder, "ROOT", Path(self.dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(dataset_recorder.stop)

    def test_nothing_is_saved_without_a_session(self) -> None:
        self.r.stop()
        self.assertFalse(self.r.status()["active"])
        self.assertIsNone(self.r.save(b"jpg", {}, {}))

    def test_a_snapshot_is_stored_with_its_notes(self) -> None:
        s = self.r.start(60)
        self.assertTrue(s["active"])
        saved = self.r.save(b"\xff\xd8jpeg", {"posture": "sitting", "track": [{"t": 1}]}, {"presence": {"present": True}})
        self.assertEqual(saved["n"], 1)
        folder = saved["folder"]
        self.assertEqual((folder / "frames" / "000001.jpg").read_bytes(), b"\xff\xd8jpeg")
        record = json.loads((folder / "records" / "000001.json").read_text(encoding="utf-8"))
        self.assertEqual(record["page"]["posture"], "sitting")
        self.assertEqual(record["context"]["presence"], {"present": True})
        self.assertIsNone(record["description"])
        self.r._update_record(folder, 1, description={"summary": "x"})       # enrichments add to the record
        record = json.loads((folder / "records" / "000001.json").read_text(encoding="utf-8"))
        self.assertEqual((record["description"], record["page"]["posture"]), ({"summary": "x"}, "sitting"))
        self.assertEqual(json.loads((folder / "session.json").read_text(encoding="utf-8"))["snapshots"], 1)

    def test_sound_is_stored_with_its_snapshot(self) -> None:
        self.r.start(60)
        saved = self.r.save(b"jpg", {"audio_level": {"mean": 0.02, "peak": 0.3}}, {}, audio=b"webm-bytes")
        folder = saved["folder"]
        self.assertEqual((folder / "audio" / "000001.webm").read_bytes(), b"webm-bytes")
        record = json.loads((folder / "records" / "000001.json").read_text(encoding="utf-8"))
        self.assertEqual(record["audio"]["level"], {"mean": 0.02, "peak": 0.3})
        self.assertEqual(self.r.status()["audio"], 1)
        no_sound = self.r.save(b"jpg", {}, {})
        record = json.loads((folder / "records" / f"{no_sound['n']:06d}.json").read_text(encoding="utf-8"))
        self.assertIsNone(record["audio"])

    def test_a_session_survives_a_server_restart(self) -> None:
        s = self.r.start(60)
        self.r.save(b"jpg", {}, {})
        with mock.patch.object(self.r, "_session", None), mock.patch.object(self.r, "_resumed", False):
            status = self.r.status()                   # as after a restart: nothing in memory
            self.assertTrue(status["active"])
            self.assertEqual((status["id"], status["snapshots"]), (s["id"], 1))
        self.r.stop()
        with mock.patch.object(self.r, "_session", None), mock.patch.object(self.r, "_resumed", False):
            self.assertFalse(self.r.status()["active"])   # a stopped session stays stopped

    def test_a_session_ends_by_itself(self) -> None:
        self.r.start(1)
        later = self.r._now() + timedelta(minutes=2)
        with mock.patch.object(self.r, "_now", return_value=later):
            self.assertFalse(self.r.status()["active"])

    def test_depth_on_a_real_frame(self) -> None:
        if not self.r.DEPTH_MODEL.exists():
            self.skipTest("Depth Anything model not downloaded here (it lives on the server)")
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (640, 360), "gray").save(buf, "JPEG")
        self.assertEqual(self.r.depth_map(buf.getvalue()).shape, (364, 644))


if __name__ == "__main__":
    unittest.main()

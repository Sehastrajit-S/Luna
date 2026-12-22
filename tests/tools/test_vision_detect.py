"""Visual Intelligence: live object labels (server/services/perception/vision_detect.py, server/routers/vision.py)."""
import io
import unittest
from unittest import mock

import httpx

from tests.tools import _bootstrap  # noqa: F401


def jpeg(width: int, height: int) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (40, 90, 160)).save(out, "JPEG")
    return out.getvalue()


class PrepareFrameTests(unittest.TestCase):
    def test_resizes_to_patch_multiples_near_target(self) -> None:
        from server.services.perception.vision_detect import PATCH, TARGET_PIXELS, prepare_frame

        for size in ((1920, 1080), (360, 640), (4000, 3000)):
            data, w, h = prepare_frame(jpeg(*size))
            self.assertEqual((w % PATCH, h % PATCH), (0, 0))
            self.assertLess(abs(w * h - TARGET_PIXELS) / TARGET_PIXELS, 0.1)
            self.assertAlmostEqual(w / h, size[0] / size[1], delta=0.05)
            self.assertTrue(data.startswith(b"\xff\xd8"))

    def test_rejects_garbage(self) -> None:
        from server.services.perception.vision_detect import VisionError, prepare_frame

        with self.assertRaises(VisionError) as ctx:
            prepare_frame(b"not an image")
        self.assertEqual(ctx.exception.kind, "bad_image")


class ParseTests(unittest.TestCase):
    def test_normalizes_and_clamps(self) -> None:
        from server.services.perception.vision_detect import parse_detections

        text = '```json\n[{"bbox_2d": [100, 50, 300, 250], "label": "mug"}, {"bbox_2d": [900, -5, 1100, 400], "label": "lamp"}]\n```'
        found = parse_detections(text, 1000, 500)
        self.assertEqual([d.label for d in found], ["mug", "lamp"])
        self.assertEqual(found[0].box, (0.1, 0.1, 0.3, 0.5))
        self.assertEqual(found[1].box, (0.9, 0.0, 1.0, 0.8))

    def test_skips_malformed_and_tiny_items(self) -> None:
        from server.services.perception.vision_detect import parse_detections

        text = ('[{"bbox_2d": [1, 2, 3], "label": "x"}, {"bbox_2d": [0, 0, 500, 500], "label": ""}, '
                '{"bbox_2d": [10, 10, 12, 12], "label": "speck"}, "junk", {"bbox": [300, 400, 100, 200], "label": "book"}]')
        found = parse_detections(text, 1000, 1000)
        self.assertEqual([d.label for d in found], ["book"])
        self.assertEqual(found[0].box, (0.1, 0.2, 0.3, 0.4))   # corners given in the wrong order get sorted

    def test_drops_prompt_placeholders(self) -> None:
        from server.services.perception.vision_detect import parse_detections

        text = '[{"bbox_2d": [0, 0, 50, 50], "label": "short name"}, {"bbox_2d": [0, 0, 50, 50], "label": "mug"}]'
        self.assertEqual([d.label for d in parse_detections(text, 100, 100)], ["mug"])

    def test_non_json_reply_is_empty(self) -> None:
        from server.services.perception.vision_detect import parse_detections

        self.assertEqual(parse_detections("I see a cat on a sofa.", 100, 100), [])
        self.assertEqual(parse_detections("[not json]", 100, 100), [])

    def test_caps_object_count(self) -> None:
        from server.services.perception.vision_detect import MAX_OBJECTS, parse_detections

        items = ",".join(f'{{"bbox_2d": [0, 0, 50, 50], "label": "o{i}"}}' for i in range(20))
        self.assertEqual(len(parse_detections(f"[{items}]", 100, 100)), MAX_OBJECTS)


class EndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from server.routers.vision import router

        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)

    def post(self, data: bytes):
        return self.client.post("/api/vision/detect", files={"frame": ("f.jpg", data, "image/jpeg")})

    def test_returns_normalized_objects(self) -> None:
        reply = httpx.Response(200, json={"response": '[{"bbox_2d": [0, 0, 100, 100], "label": "cup"}]'},
                               request=httpx.Request("POST", "http://ollama/api/generate"))
        with mock.patch("server.services.perception.vision_detect.pick_vision_model", mock.AsyncMock(return_value="qwen2.5vl:7b")), \
             mock.patch("httpx.AsyncClient.post", mock.AsyncMock(return_value=reply)),              mock.patch("server.services.perception.scene_memory.observe", return_value=[]) as observe:
            from server.services.perception.object_tracks import tracker
            tracker.reset()
            first = self.post(jpeg(1280, 720))
            r = self.post(jpeg(1280, 720))
        self.assertEqual(first.json()["objects"], [])          # seen once: not confirmed yet
        self.assertEqual(first.json()["raw_objects"][0]["label"], "cup")
        self.assertEqual(observe.call_count, 2)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["model"], "qwen2.5vl:7b")
        self.assertEqual(body["objects"][0]["label"], "cup")
        self.assertTrue(all(0 <= v <= 1 for v in body["objects"][0]["box"]))

    def test_stats_lists_models_memory_and_times_each_step(self) -> None:
        reply = httpx.Response(200, json={"response": "[]"}, request=httpx.Request("POST", "http://ollama/api/generate"))
        with mock.patch("server.services.perception.vision_detect.pick_vision_model", mock.AsyncMock(return_value="qwen2.5vl:7b")), \
             mock.patch("httpx.AsyncClient.post", mock.AsyncMock(return_value=reply)), \
             mock.patch("server.services.perception.scene_memory.observe", return_value=[]):
            self.post(jpeg(640, 480))
        stats = self.client.get("/api/vision/stats").json()
        self.assertEqual({m["id"] for m in stats["models"]}, {"vlm", "faces", "pose", "trackers", "rules", "chat", "stt", "tts"})
        self.assertTrue({"people", "room", "presence", "body", "tracks", "awareness_last"} <= set(stats["memory"]))
        self.assertGreaterEqual(stats["metrics"]["detect"]["count"], 1)
        self.assertIn("last_ms", stats["metrics"]["detect"])

    def test_no_vision_model_is_503(self) -> None:
        with mock.patch("server.services.perception.vision_detect.pick_vision_model", mock.AsyncMock(return_value=None)):
            r = self.post(jpeg(640, 480))
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "not_configured")

    def test_model_error_is_502(self) -> None:
        failed = httpx.Response(500, request=httpx.Request("POST", "http://ollama/api/generate"))
        with mock.patch("server.services.perception.vision_detect.pick_vision_model", mock.AsyncMock(return_value="qwen2.5vl:7b")), \
             mock.patch("httpx.AsyncClient.post", mock.AsyncMock(return_value=failed)):
            r = self.post(jpeg(640, 480))
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["code"], "upstream")

    def test_unreachable_model_is_502(self) -> None:
        with mock.patch("server.services.perception.vision_detect.pick_vision_model", mock.AsyncMock(return_value="qwen2.5vl:7b")), \
             mock.patch("httpx.AsyncClient.post", mock.AsyncMock(side_effect=httpx.ConnectError("down"))):
            r = self.post(jpeg(640, 480))
        self.assertEqual(r.status_code, 502)

    def test_bad_and_empty_frames_are_400(self) -> None:
        self.assertEqual(self.post(b"").status_code, 400)
        r = self.post(b"garbage")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "bad_image")

    def test_oversized_frame_is_413(self) -> None:
        from server.routers.vision import MAX_FRAME_BYTES

        self.assertEqual(self.post(b"\0" * (MAX_FRAME_BYTES + 1)).status_code, 413)


class PresenceTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from pathlib import Path

        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "presence.json"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def at(self, minutes: int):
        from datetime import datetime, timedelta, timezone

        return datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)

    def test_tracks_sessions_and_ignores_repeats(self) -> None:
        from server.services.perception import presence

        presence.record("arrive", self.at(0), self.path)
        presence.record("arrive", self.at(5), self.path)       # still here: no new session
        here = presence.status(self.path, now=self.at(30))
        self.assertTrue(here["present"])
        self.assertEqual(here["here_seconds"], 30 * 60)

        presence.record("leave", self.at(40), self.path)
        presence.record("leave", self.at(41), self.path)       # already gone: ignored
        away = presence.status(self.path, now=self.at(55))
        self.assertFalse(away["present"])
        self.assertEqual(away["away_seconds"], 15 * 60)
        self.assertEqual([s["seconds"] for s in away["recent"]], [40 * 60])

    def test_leave_without_arrive_and_bad_event(self) -> None:
        from server.services.perception import presence

        self.assertFalse(presence.record("leave", self.at(0), self.path)["present"])
        with self.assertRaises(ValueError):
            presence.record("dance", self.at(0), self.path)

    def test_corrupt_file_starts_fresh(self) -> None:
        from server.services.perception import presence

        self.path.write_text("{not json", encoding="utf-8")
        self.assertTrue(presence.record("arrive", self.at(0), self.path)["present"])


    def test_pose_assets_are_whitelisted(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from server.routers.vision import router

        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.assertEqual(self.client.get("/api/vision/assets/../../luna.db").status_code, 404)
        self.assertEqual(self.client.get("/api/vision/assets/secret.txt").status_code, 404)


class SceneMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from pathlib import Path

        from datetime import timedelta
        from unittest import mock

        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "scene.json"
        # These tests are about places and moves: things join the memory on their first round (no probation).
        for name, value in (("PROBATION_ROUNDS", 1), ("PROBATION_SPAN", timedelta(0))):
            patcher = mock.patch(f"server.services.perception.scene_memory.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def at(self, minutes: int):
        from datetime import datetime, timedelta, timezone

        return datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)

    def test_remembers_place_and_notices_moves(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "Desk", "box": [0.0, 0.6, 0.4, 1.0]}, {"label": "keys", "box": [0.1, 0.7, 0.2, 0.8]}],
                   self.at(0), self.path)
        self.assertEqual(sm.observe([{"label": "keys", "box": [0.12, 0.7, 0.22, 0.8]}], self.at(1), self.path), [])
        moved = sm.observe([{"label": "Keys", "box": [0.8, 0.1, 0.9, 0.2]}], self.at(5), self.path)
        self.assertEqual(len(moved), 1)
        self.assertIn("near the desk", moved[0]["from"])          # names are normalized
        self.assertIn("top right", moved[0]["to"])
        snap = sm.snapshot(self.path, now=self.at(10))
        keys = next(o for o in snap["objects"] if o["label"] == "key")   # singular, like every name
        self.assertEqual((keys["seen"], keys["minutes_ago"]), (3, 5.0))
        self.assertEqual(snap["events"][0]["kind"], "moved")

    def test_jitter_and_people_are_not_remembered_as_moves(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "shelf", "box": [0.5, 0.0, 1.0, 1.0]}, {"label": "person", "box": [0.2, 0.0, 0.6, 1.0]}],
                   self.at(0), self.path)
        # someone stands in front: the shelf's box shrinks to its visible part, but it hasn't moved
        self.assertEqual(sm.observe([{"label": "shelf", "box": [0.75, 0.0, 1.0, 1.0]}], self.at(1), self.path), [])
        self.assertEqual([o["label"] for o in sm.snapshot(self.path)["objects"]], ["shelf"])

    def test_camera_moving_is_not_everything_moving(self) -> None:
        from server.services.perception import scene_memory as sm

        things = [("tree", [0.4, 0.2, 0.6, 0.8]), ("chair", [0.7, 0.5, 0.9, 0.9]), ("lamp", [0.1, 0.1, 0.2, 0.4])]
        sm.observe([{"label": l, "box": b} for l, b in things], self.at(0), self.path)
        panned = [{"label": l, "box": [b[0] - 0.3, b[1], b[2] - 0.3, b[3]]} for l, b in things]   # webcam turned
        self.assertEqual(sm.observe(panned, self.at(1), self.path), [])
        self.assertEqual([e["kind"] for e in sm.snapshot(self.path)["events"]], ["camera_moved"])   # no "X moved"
        one = [{"label": "lamp", "box": [0.75, 0.1, 0.85, 0.4]}] + panned[:2]                  # then only the lamp moves
        self.assertEqual([e["label"] for e in sm.observe(one, self.at(2), self.path)], ["lamp"])

    def test_body_parts_are_not_things_in_the_room(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "hand holding paper", "box": [0.1, 0.1, 0.2, 0.2]}, {"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]}],
                   self.at(0), self.path)
        self.assertEqual([o["label"] for o in sm.snapshot(self.path)["objects"]], ["mug"])

    def test_relabel_fixes_memory_and_past_events(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "hat", "box": [0.1, 0.2, 0.3, 0.5]}], self.at(0), self.path)
        sm.interaction("touch", "hat", self.at(1), self.path)
        self.assertTrue(sm.relabel("hat", "black bag", self.at(2), self.path))
        snap = sm.snapshot(self.path, now=self.at(3))
        self.assertEqual([o["label"] for o in snap["objects"]], ["black bag"])
        self.assertEqual({k: v for k, v in snap["events"][0].items() if k != "id"},
                         {"at": self.at(2).isoformat(), "kind": "relabeled", "label": "black bag", "from_label": "hat"})
        self.assertEqual(snap["events"][1]["label"], "black bag")          # the touch now names the right thing
        self.assertFalse(sm.relabel("hat", "black bag", self.at(4), self.path))   # nothing left to fix

    def test_relabel_merges_into_an_existing_entry(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "black bag", "box": [0.1, 0.2, 0.3, 0.5]}], self.at(0), self.path)
        sm.observe([{"label": "hat", "box": [0.1, 0.2, 0.3, 0.5]}], self.at(1), self.path)
        sm.relabel("hat", "black bag", self.at(2), self.path)
        objs = sm.snapshot(self.path, now=self.at(3))["objects"]
        self.assertEqual([(o["label"], o["seen"]) for o in objs], [("black bag", 2)])

    def test_interactions_and_validation(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "jacket", "box": [0.7, 0.2, 0.9, 0.6]}], self.at(0), self.path)
        event = sm.interaction("touch", "jacket", self.at(1), self.path)
        self.assertIn("right side", event["where"])
        with self.assertRaises(ValueError):
            sm.interaction("dance", "jacket", self.at(1), self.path)
        with self.assertRaises(ValueError):
            sm.interaction("touch", "  ", self.at(1), self.path)

    def test_old_things_are_forgotten(self) -> None:
        from server.services.perception import scene_memory as sm

        sm.observe([{"label": "mug", "box": [0.4, 0.4, 0.5, 0.5]}], self.at(0), self.path)
        sm.observe([{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.2]}], self.at(60 * 24 * (sm.FORGET_DAYS + 1)), self.path)
        self.assertEqual([o["label"] for o in sm.snapshot(self.path)["objects"]], ["lamp"])
        sm.forget_all(self.path)
        self.assertEqual(sm.snapshot(self.path)["objects"], [])

    def test_where_in_words(self) -> None:
        from server.services.perception.scene_memory import where

        self.assertEqual(where([0.4, 0.4, 0.6, 0.6]), "the center of the view")
        self.assertEqual(where([0.0, 0.4, 0.2, 0.6]), "the left side of the view")
        self.assertEqual(where([0.8, 0.8, 1.0, 1.0]), "the bottom right of the view")


if __name__ == "__main__":
    unittest.main()

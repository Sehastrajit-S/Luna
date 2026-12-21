"""Room memory verification: is the remembered thing really at its spot? (scene_memory + vision_detect)."""
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.tools import _bootstrap  # noqa: F401


def no_probation(case: unittest.TestCase) -> None:
    """Things join the memory on their first detection round (these tests aren't about probation)."""
    from unittest import mock

    for name, value in (("PROBATION_ROUNDS", 1), ("PROBATION_SPAN", timedelta(0))):
        patcher = mock.patch(f"server.services.perception.scene_memory.{name}", value)
        patcher.start()
        case.addCleanup(patcher.stop)

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def at(minutes: float):
    return T0 + timedelta(minutes=minutes)


class VerifyMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception import scene_memory

        no_probation(self)
        self.m = scene_memory
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "scene.json"
        self.m.observe([{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.3]}, {"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]}],
                       at(0), self.path)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def obj(self, label):
        return next(o for o in self.m.snapshot(self.path, at(100))["objects"] if o["label"] == label)

    def check(self, label, verdict, seen_as="", minutes=1):
        return self.m.record_verification(label, verdict, seen_as, at(minutes), self.path)

    def test_never_checked_first_and_not_rechecked_too_soon(self) -> None:
        self.assertEqual(self.obj("lamp")["status"], "unverified")
        first = self.m.to_verify(at(1), path=self.path, limit=5)
        self.assertEqual({o["label"] for o in first}, {"lamp", "mug"})
        self.check("lamp", "yes", minutes=1)
        self.assertEqual([o["label"] for o in self.m.to_verify(at(2), path=self.path, limit=5)], ["mug"])
        self.assertIn("lamp", [o["label"] for o in self.m.to_verify(at(15), path=self.path, limit=5)])

    def test_skips_what_the_camera_is_tracking(self) -> None:
        self.assertEqual([o["label"] for o in self.m.to_verify(at(1), {"Lamp"}, 5, self.path)], ["mug"])

    def test_things_behind_a_person_are_not_checked(self) -> None:
        due = self.m.to_verify(at(1), limit=5, path=self.path, blocked=[[0.4, 0.3, 0.8, 1.0]])
        self.assertEqual([o["label"] for o in due], ["lamp"])
        # an arm reaching over the lamp covers it too
        due = self.m.to_verify(at(1), limit=5, path=self.path, blocked=[[0.4, 0.3, 0.8, 1.0], [0.05, 0.05, 0.25, 0.2]])
        self.assertEqual(due, [])

    def test_yes_confirms(self) -> None:
        self.check("lamp", "yes")
        o = self.obj("lamp")
        self.assertEqual((o["status"], o["verified_at"]), ("here", at(1).isoformat()))

    def test_removed_only_after_three_misses_over_twenty_minutes(self) -> None:
        self.assertIsNone(self.check("mug", "no", minutes=1))
        self.assertIsNone(self.check("mug", "no", minutes=12))
        self.assertEqual(self.obj("mug")["status"], "missing")      # still remembered
        event = self.check("mug", "no", minutes=23)
        self.assertEqual(event["kind"], "missing")
        labels = [o["label"] for o in self.m.snapshot(self.path, at(30))["objects"]]
        self.assertNotIn("mug", labels)                              # forgotten
        self.m.observe([{"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]}], at(40), self.path)
        self.assertEqual(self.obj("mug")["status"], "unverified")    # a new detection remembers it again

    def test_three_quick_misses_are_not_enough(self) -> None:
        for minute in (1, 3, 5):
            self.assertIsNone(self.check("mug", "no", minutes=minute))
        self.assertIn("mug", [o["label"] for o in self.m.snapshot(self.path, at(6))["objects"]])

    def test_a_yes_or_a_detection_resets_the_count(self) -> None:
        self.check("mug", "no", minutes=1)
        self.check("mug", "no", minutes=12)
        self.check("mug", "yes", minutes=23)
        self.assertIsNone(self.check("mug", "no", minutes=34))
        self.check("mug", "no", minutes=45)
        self.m.observe([{"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]}], at(50), self.path)
        self.assertIsNone(self.check("mug", "no", minutes=56))
        self.assertEqual(self.obj("mug")["status"], "missing")

    def test_covered_never_counts(self) -> None:
        for minute in (1, 12, 23, 34, 45):
            self.assertIsNone(self.check("mug", "hidden", minutes=minute))
        for minute, seen in ((56, "hand"), (67, "person"), (78, "arm"), (89, "tank top"), (100, "headphones")):
            self.assertIsNone(self.check("mug", "no", seen, minutes=minute))   # a "no" showing a person is "hidden"
        self.assertEqual(self.obj("mug")["status"], "unverified")

    def test_covered_things_are_rechecked_soon(self) -> None:
        self.check("mug", "hidden", minutes=1)
        self.check("lamp", "yes", minutes=1)
        self.assertEqual([o["label"] for o in self.m.to_verify(at(4), path=self.path, limit=5)], ["mug"])

    def test_unsure_changes_nothing_but_the_check_time(self) -> None:
        self.assertIsNone(self.check("mug", "unsure"))
        self.assertEqual(self.obj("mug")["status"], "unverified")
        self.assertEqual([o["label"] for o in self.m.to_verify(at(2), path=self.path, limit=5)], ["lamp"])

    def test_same_other_name_every_time_renames_it(self) -> None:
        self.check("mug", "no", "candle", minutes=1)
        self.assertEqual((self.obj("mug")["status"], self.obj("mug")["seen_as"]), ("other", "candle"))
        self.check("mug", "no", "candle", minutes=12)
        event = self.check("mug", "no", "Candle", minutes=23)
        self.assertEqual((event["kind"], event["from_label"], event["label"]), ("relabeled", "mug", "candle"))
        self.assertEqual(self.obj("candle")["status"], "here")


class CameraMovedTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception import scene_memory

        no_probation(self)
        self.m = scene_memory
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "scene.json"
        self.m.observe([{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.3]}, {"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]},
                        {"label": "book", "box": [0.85, 0.4, 0.95, 0.5]}], at(0), self.path)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def objs(self):
        return {o["label"]: o for o in self.m.snapshot(self.path, at(100))["objects"]}

    def test_a_pan_moves_every_spot_and_things_off_screen_are_left_alone(self) -> None:
        self.m.camera_moved("shift", -0.3, 0.0, at(1), self.path)
        o = self.objs()
        self.assertAlmostEqual(o["mug"]["box"][0], 0.2)
        self.assertEqual(o["lamp"]["view"], "out")                 # now left of the frame
        self.assertEqual(o["lamp"]["where"], "out of the camera's view right now")
        self.assertEqual([x["label"] for x in self.m.to_verify(at(2), limit=5, path=self.path)], ["mug", "book"])
        self.m.camera_moved("shift", 0.3, 0.0, at(3), self.path)  # panned back: it's in view again
        self.assertIsNone(self.objs()["lamp"]["view"])

    def test_pointed_somewhere_new_means_nothing_is_checked_or_removed_until_found_again(self) -> None:
        self.m.camera_moved("changed", at=at(1), path=self.path)
        self.assertEqual(self.m.to_verify(at(2), limit=5, path=self.path), [])
        self.assertEqual({o["view"] for o in self.objs().values()}, {"unplaced"})
        moved = self.m.observe([{"label": "mug", "box": [0.1, 0.8, 0.2, 0.9]}], at(3), self.path)
        self.assertEqual(moved, [])                                  # finding it isn't "the mug moved"
        self.assertIsNone(self.objs()["mug"]["view"])
        self.assertEqual([x["label"] for x in self.m.to_verify(at(4), limit=5, path=self.path)], ["mug"])

    def test_detection_sees_a_pan_and_moves_the_unseen_too(self) -> None:
        moved = self.m.observe([{"label": "lamp", "box": [0.4, 0.1, 0.5, 0.3]}, {"label": "mug", "box": [0.8, 0.5, 0.9, 0.6]}],
                               at(1), self.path)
        self.assertEqual(moved, [])                                  # nothing "moved" by itself
        self.assertEqual(self.m.snapshot(self.path, at(2))["events"][0]["kind"], "camera_moved")
        o = self.objs()
        self.assertAlmostEqual(o["book"]["box"][0], 1.15)          # moved with the picture, now off to the right
        self.assertEqual(o["book"]["view"], "out")

    def test_one_thing_moving_is_still_a_move(self) -> None:
        moved = self.m.observe([{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.3]}, {"label": "mug", "box": [0.1, 0.7, 0.2, 0.8]},
                                {"label": "book", "box": [0.85, 0.4, 0.95, 0.5]}], at(1), self.path)
        self.assertEqual([e["kind"] for e in moved], ["moved"])

    def test_heat_and_tracks_follow_the_camera(self) -> None:
        from server.services.activity.body_state import BodyTracker
        from server.services.perception.object_tracks import ObjectTracker

        tracker = BodyTracker(path=Path(self.dir.name) / "b.json",
                              sleep_store=type("S", (), {"start": lambda *a: 1, "end": lambda *a: None})())
        tracker.heat["presence"][5][10] = 7.0
        tracker.camera_moved("shift", 0.25, 0.0)
        self.assertEqual(tracker.heat["presence"][5][18], 7.0)
        tracker.camera_moved("changed")
        self.assertEqual(sum(map(sum, tracker.heat["presence"])), 0)
        tracks = ObjectTracker()
        tracks.tracks = [type("T", (), {"box": [0.1, 0.1, 0.2, 0.2]})()]
        tracks.camera_moved("shift", 0.1, 0.0)
        self.assertAlmostEqual(tracks.tracks[0].box[0], 0.2)
        tracks.camera_moved("changed")
        self.assertEqual(tracks.tracks, [])


class VerifyModelTests(unittest.TestCase):
    def test_parse_verdict(self) -> None:
        from server.services.perception.vision_detect import parse_verdict as p

        self.assertEqual(p('{"present": "yes", "is_actually": ""}'), ("yes", ""))
        self.assertEqual(p('{"present": "hidden", "is_actually": "hand"}'), ("hidden", ""))
        self.assertEqual(p('```json\n{"present": "no", "is_actually": "candle"}\n```'), ("no", "candle"))
        self.assertEqual(p('{"present": "yes", "is_actually": "candle"}'), ("yes", ""))     # only a "no" renames
        self.assertEqual(p('{"present": "no", "is_actually": "nothing"}'), ("no", ""))
        self.assertEqual(p("No, I don't see one."), ("no", ""))
        self.assertEqual(p("hmm"), ("unsure", ""))

    def test_crop_covers_the_spot_with_context(self) -> None:
        from PIL import Image

        from server.services.perception.vision_detect import crop_for_verify

        buf = io.BytesIO()
        Image.new("RGB", (1600, 900), "white").save(buf, "JPEG")
        crop = Image.open(io.BytesIO(crop_for_verify(buf.getvalue(), [0.45, 0.45, 0.5, 0.5])))
        self.assertLessEqual(max(crop.size), 448)
        # a tiny box still yields a crop of about a quarter of the frame's width (min size + padding)
        big = Image.open(io.BytesIO(crop_for_verify(buf.getvalue(), [0.0, 0.0, 1.0, 1.0])))
        self.assertAlmostEqual(big.size[0] / big.size[1], 16 / 9, places=1)


if __name__ == "__main__":
    unittest.main()

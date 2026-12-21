"""Stable object tracks: identity across frames, label voting, false positives, occlusion (server/services/perception/object_tracks.py)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.tools import _bootstrap  # noqa: F401

T0 = datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc)


def at(s: float):
    return T0 + timedelta(seconds=s)


class TrackTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception.object_tracks import ObjectTracker

        self.t = ObjectTracker()

    def test_one_frame_false_positive_never_shows(self) -> None:
        self.assertEqual(self.t.update([{"label": "cat", "box": [0.1, 0.1, 0.2, 0.2]}], at(0)), [])
        self.assertEqual(self.t.update([], at(2)), [])
        self.assertEqual(self.t.update([], at(10)), [])     # and it's gone, not lingering
        self.assertEqual(self.t.tracks, [])

    def test_confirmed_after_two_sightings_with_jitter(self) -> None:
        self.t.update([{"label": "mug", "box": [0.40, 0.40, 0.50, 0.50]}], at(0))
        out = self.t.update([{"label": "mug", "box": [0.41, 0.41, 0.51, 0.51]}], at(2))
        self.assertEqual([o["label"] for o in out], ["mug"])
        self.assertFalse(out[0]["occluded"])

    def test_majority_label_wins_over_a_wrong_one(self) -> None:
        box = [0.6, 0.5, 0.9, 0.95]
        for i, label in enumerate(["red chair", "red chair", "chair", "bag", "red chair"]):
            out = self.t.update([{"label": label, "box": box}], at(i * 2))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["label"], "red chair")
        self.assertEqual(out[0]["confidence"], 0.6)

    def test_occluded_item_is_remembered_then_dropped(self) -> None:
        from server.services.perception.object_tracks import HOLD

        shelf = {"label": "shelf", "box": [0.7, 0.0, 1.0, 1.0]}
        self.t.update([shelf], at(0))
        self.t.update([shelf], at(2))
        blocked = self.t.update([], at(10))                   # user stands in front of it
        self.assertEqual(blocked[0]["label"], "shelf")
        self.assertTrue(blocked[0]["occluded"])
        self.assertEqual(self.t.update([], at(2 + HOLD.total_seconds() + 1)), [])

    def test_partly_blocked_box_keeps_identity(self) -> None:
        self.t.update([{"label": "shelf", "box": [0.6, 0.0, 1.0, 1.0]}], at(0))
        self.t.update([{"label": "shelf", "box": [0.6, 0.0, 1.0, 1.0]}], at(2))
        out = self.t.update([{"label": "bookcase", "box": [0.8, 0.0, 1.0, 1.0]}], at(4))   # only the visible half
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["label"], "shelf")             # two votes to one

    def test_two_nearby_things_stay_separate(self) -> None:
        objs = [{"label": "keys", "box": [0.30, 0.60, 0.36, 0.66]}, {"label": "phone", "box": [0.50, 0.60, 0.58, 0.70]}]
        self.t.update(objs, at(0))
        out = self.t.update(objs, at(2))
        self.assertEqual(sorted(o["label"] for o in out), ["key", "phone"])   # names are singular
        self.assertEqual(len({o["id"] for o in out}), 2)

    def test_a_person_never_merges_with_an_object(self) -> None:
        self.t.update([{"label": "chair", "box": [0.3, 0.3, 0.7, 0.9]}], at(0))
        self.t.update([{"label": "chair", "box": [0.3, 0.3, 0.7, 0.9]}], at(2))
        out = self.t.update([{"label": "person", "box": [0.3, 0.3, 0.7, 0.9]}], at(4))
        chair = next(o for o in out if o["label"] == "chair")
        self.assertTrue(chair["occluded"])                     # the person is a new, tentative track

    def test_wrong_name_is_corrected_once_more_detections_disagree(self) -> None:
        box = [0.1, 0.2, 0.3, 0.5]
        self.t.update([{"label": "hat", "box": box}], at(0))
        out = self.t.update([{"label": "hat", "box": box}], at(2))
        self.assertEqual(out[0]["label"], "hat")
        corrected = None
        for i in range(3, 9):
            out = self.t.update([{"label": "black bag", "box": box}], at(i * 2))
            corrected = corrected or out[0].get("corrected_from")
        self.assertEqual(out[0]["label"], "black bag")
        self.assertEqual(corrected, ["hat"])                  # reported once, when the name flipped
        self.assertNotIn("corrected_from", out[0])

    def test_one_thing_tracked_twice_is_merged(self) -> None:
        self.t.update([{"label": "hat", "box": [0.10, 0.20, 0.30, 0.50]}], at(0))
        self.t.update([{"label": "hat", "box": [0.10, 0.20, 0.30, 0.50]}], at(2))
        # the detector shifts the box enough to start a second track, under another name
        for s in (4, 6, 8, 10):
            self.t.update([{"label": "black bag", "box": [0.10 + 0.09, 0.20, 0.30 + 0.09, 0.50]}], at(s))
        # both tracks now sit on the same thing
        out = self.t.update([{"label": "black bag", "box": [0.12, 0.20, 0.32, 0.50]}], at(12))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["label"], "black bag")

    def test_malformed_detections_are_ignored(self) -> None:
        self.assertEqual(self.t.update([{"label": "", "box": [0, 0, 1, 1]}, {"label": "x", "box": [0, 0]}, {}], at(0)), [])

    def test_iou(self) -> None:
        from server.services.perception.object_tracks import iou

        self.assertEqual(iou([0, 0, 1, 1], [0, 0, 1, 1]), 1.0)
        self.assertEqual(iou([0, 0, 0.5, 0.5], [0.5, 0.5, 1, 1]), 0.0)
        self.assertAlmostEqual(iou([0, 0, 1, 1], [0, 0, 0.5, 1]), 0.5)


if __name__ == "__main__":
    unittest.main()

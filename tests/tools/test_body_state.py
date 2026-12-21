"""Spatial awareness from body keypoints (server/services/activity/body_state.py).

Synthetic MediaPipe skeletons in known poses: posture, stillness, hands on
objects, seats, away/return, sleep (including under a blanket), time totals.
"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.tools import _bootstrap  # noqa: F401

T0 = datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc)


def skeleton(kind: str = "standing", dx: float = 0.0, dy: float = 0.0, hand=None) -> list[list[float]]:
    """33 [x, y, visibility] points; unlisted landmarks are invisible."""
    pts = [[0.0, 0.0, 0.0] for _ in range(33)]

    def put(i, x, y):
        pts[i] = [x + dx, y + dy, 0.99]

    if kind == "standing":
        put(0, 0.5, 0.15); put(11, 0.42, 0.3); put(12, 0.58, 0.3); put(23, 0.44, 0.55); put(24, 0.56, 0.55)
        put(25, 0.44, 0.75); put(26, 0.56, 0.75); put(15, 0.38, 0.55); put(16, 0.62, 0.55)
    elif kind == "sitting":
        put(0, 0.5, 0.2); put(11, 0.42, 0.35); put(12, 0.58, 0.35); put(23, 0.44, 0.6); put(24, 0.56, 0.6)
        put(25, 0.44, 0.64); put(26, 0.56, 0.64); put(15, 0.38, 0.6); put(16, 0.62, 0.6)
    elif kind == "lying":                      # head to the left, body horizontal
        put(0, 0.2, 0.6); put(11, 0.3, 0.57); put(12, 0.3, 0.63); put(23, 0.55, 0.57); put(24, 0.55, 0.63)
        put(25, 0.75, 0.57); put(26, 0.75, 0.63)
    elif kind == "desk":                       # close desk webcam: hips at the bottom edge, no knees
        put(0, 0.5, 0.3); put(11, 0.38, 0.6); put(12, 0.62, 0.6); put(23, 0.42, 0.93); put(24, 0.58, 0.93)
    elif kind == "standing_close":             # standing right in front of the camera: torso fills the frame
        put(0, 0.5, 0.05); put(11, 0.3, 0.2); put(12, 0.7, 0.2); put(23, 0.38, 0.95); put(24, 0.62, 0.95)
    elif kind == "cut_off":                    # head and shoulders above the frame: MediaPipe guesses them at the edge
        put(11, 0.45, 0.0); put(12, 0.95, 0.3); put(23, 0.3, 0.8); put(24, 0.62, 0.8)
    elif kind == "head_only":
        put(0, 0.5, 0.4)
    if hand:
        pts[19] = [hand[0], hand[1], 0.99]
    return pts


def tilted(angle_deg: float) -> list[list[float]]:
    """A torso of length 0.25 tilted from vertical by angle_deg, legs out of view."""
    import math

    pts = [[0.0, 0.0, 0.0] for _ in range(33)]
    hx, hy = 0.5, 0.6
    sx, sy = hx + 0.25 * math.sin(math.radians(angle_deg)), hy - 0.25 * math.cos(math.radians(angle_deg))
    for i, (x, y) in {11: (sx - 0.01, sy), 12: (sx + 0.01, sy), 23: (hx - 0.01, hy), 24: (hx + 0.01, hy)}.items():
        pts[i] = [x, y, 0.99]
    nx, ny = hx + 0.33 * math.sin(math.radians(angle_deg)), hy - 0.33 * math.cos(math.radians(angle_deg))
    pts[0] = [nx, ny, 0.99]                     # head out past the shoulders
    return pts


def points(raw):
    from server.services.activity.body_state import parse

    return parse(raw)


class FakeSleepStore:
    def __init__(self):
        self.started, self.ended = [], []

    def start(self, at):
        self.started.append(at)
        return len(self.started)

    def end(self, log_id, at):
        self.ended.append((log_id, at))


class PostureTests(unittest.TestCase):
    def test_basic_postures(self) -> None:
        from server.services.activity.body_state import posture

        self.assertEqual(posture(points(skeleton("standing"))), "standing")
        self.assertEqual(posture(points(skeleton("sitting"))), "sitting")
        self.assertEqual(posture(points(skeleton("lying"))), "lying")
        self.assertEqual(posture(points(skeleton("desk"))), "sitting")
        self.assertEqual(posture(points(skeleton("head_only"))), "unknown")
        self.assertEqual(posture(points(skeleton("standing_close"))), "unknown")   # not "sitting at the desk"
        self.assertEqual(posture(points(skeleton("cut_off"))), "unknown")          # not "lying"

    def test_lying_threshold_is_torso_angle(self) -> None:
        from server.services.activity.body_state import LYING_ANGLE, posture

        self.assertNotEqual(posture(points(tilted(LYING_ANGLE - 15))), "lying")   # leaning back in a chair
        self.assertEqual(posture(points(tilted(LYING_ANGLE + 10))), "lying")
        self.assertEqual(posture(points(tilted(-(LYING_ANGLE + 10)))), "lying")  # either side

    def test_hips_in_a_seat_box_count_as_sitting(self) -> None:
        from server.services.activity.body_state import posture, seat_under

        chair = [{"label": "red chair", "box": [0.35, 0.45, 0.65, 0.9]}]
        body = points(skeleton("standing"))      # legs look straight (e.g. stretched out), but the hips are in the chair
        self.assertEqual(seat_under(body, chair), "red chair")
        self.assertEqual(posture(body, chair), "sitting")
        self.assertEqual(seat_under(body, [{"label": "desk", "box": [0.35, 0.45, 0.65, 0.9]}]), "")

    def test_position_in_frame_does_not_change_posture(self) -> None:
        from server.services.activity.body_state import posture

        for dx, dy in ((-0.3, 0), (0.3, 0), (0, -0.1), (0.2, 0.1)):
            self.assertEqual(posture(points(skeleton("standing", dx, dy))), "standing")
            self.assertEqual(posture(points(skeleton("lying", dx / 2, dy))), "lying")


class SpatialTests(unittest.TestCase):
    def test_motion_is_relative_to_body_size(self) -> None:
        from server.services.activity.body_state import motion

        a = points(skeleton("standing"))
        self.assertEqual(motion(a, a), 0.0)
        self.assertIsNone(motion(None, a))
        moved = motion(a, points(skeleton("standing", dx=0.05)))
        self.assertAlmostEqual(moved, 0.05 / 0.25, delta=0.02)   # torso is 0.25 long

    def test_hand_picks_the_smallest_object_it_is_in(self) -> None:
        from server.services.activity.body_state import touching

        objects = [
            {"label": "desk", "box": [0.2, 0.5, 0.9, 0.9]},
            {"label": "mug", "box": [0.7, 0.7, 0.8, 0.8]},
            {"label": "person", "box": [0.0, 0.0, 1.0, 1.0]},
            {"label": "chair", "box": [0.7, 0.7, 0.8, 0.8]},
        ]
        self.assertEqual(touching(points(skeleton("sitting", hand=(0.75, 0.75))), objects), "mug")   # mug on the desk
        self.assertEqual(touching(points(skeleton("sitting")), objects), "desk")       # wrists resting on the desk
        self.assertEqual(touching(points(skeleton("sitting", hand=(0.81, 0.81))), objects[1:2]), "mug")  # edge padding
        self.assertEqual(touching(points(skeleton("sitting", hand=(0.05, 0.05))), objects[1:]), "")   # people, seats ignored

    def test_malformed_input(self) -> None:
        from server.services.activity.body_state import parse

        self.assertIsNone(parse([[0.1, 0.2]] * 5))
        self.assertIsNone(parse("nope"))
        self.assertIsNone(parse([["a", "b", "c"]] * 33))


class TrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.activity.body_state import BodyTracker

        self.dir = tempfile.TemporaryDirectory()
        self.store = FakeSleepStore()
        self.t = BodyTracker(path=Path(self.dir.name) / "timeline.json", sleep_store=self.store)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def feed(self, kind, start_s, end_s, step_s=1, **kw):
        out = None
        for s in range(start_s, end_s, step_s):
            out = self.t.update(skeleton(kind, **kw) if kind else None, T0 + timedelta(seconds=s))
        return out

    def test_state_follows_posture_and_one_bad_frame_does_not_flip_it(self) -> None:
        self.assertEqual(self.feed("standing", 0, 5)["state"], "standing")
        self.assertEqual(self.feed("sitting", 5, 10)["state"], "sitting")
        self.assertEqual(self.t.update(skeleton("lying"), T0 + timedelta(seconds=10))["state"], "sitting")

    def test_close_up_with_no_torso_counts_as_present(self) -> None:
        self.assertEqual(self.feed("head_only", 0, 3)["state"], "present")
        self.assertEqual(self.feed("sitting", 3, 8)["state"], "sitting")
        self.assertEqual(self.feed("head_only", 8, 10)["state"], "sitting")     # leaning in keeps the last posture

    def test_flat_torso_needs_confidence_and_a_head_in_line(self) -> None:
        from server.services.activity.body_state import posture

        guessed = skeleton("lying")
        for i in (11, 12, 23, 24):
            guessed[i][2] = 0.6                        # MediaPipe isn't sure where the torso is
        self.assertEqual(posture(points(guessed)), "unknown")
        backwards = skeleton("lying")
        backwards[0] = [0.7, 0.6, 0.99]                # "head" on the hip side: not a real body line
        self.assertEqual(posture(points(backwards)), "unknown")

    def test_a_stale_posture_gives_way_to_present(self) -> None:
        self.feed("lying", 0, 5)
        self.assertEqual(self.feed("head_only", 5, 8)["state"], "lying")       # a moment of doubt keeps it
        self.assertEqual(self.feed("head_only", 8, 20)["state"], "present")    # a while of doubt doesn't

    def test_standing_at_the_camera_is_never_a_fall(self) -> None:
        self.feed("standing", 0, 5)
        r = self.feed("cut_off", 5, 15)
        self.assertNotEqual(r["state"], "lying")

    def test_lying_then_vanishing_without_a_bed_box_is_in_bed(self) -> None:
        # The detector never found the bed: lying down then disappearing (blanket, dark) isn't leaving.
        self.feed("standing", 0, 5)
        self.assertEqual(self.feed("lying", 5, 15)["state"], "lying")
        self.assertEqual(self.feed(None, 15, 120)["state"], "in_bed")
        self.assertEqual(self.feed("sitting", 120, 126)["state"], "sitting")     # sits up: in view again

    def test_away_after_30s_but_not_for_a_brief_dropout(self) -> None:
        self.feed("sitting", 0, 5)
        self.assertEqual(self.feed(None, 5, 20)["state"], "sitting")       # turned away for a moment
        self.assertEqual(self.feed(None, 20, 40)["state"], "away")
        self.assertEqual(self.feed("standing", 40, 45)["state"], "standing")

    def test_falls_asleep_when_lying_still_and_sleep_starts_when_still(self) -> None:
        from server.services.activity.body_state import SLEEP_AFTER

        self.feed("lying", 0, 5)
        still_from = T0 + timedelta(seconds=5)
        end = int(SLEEP_AFTER.total_seconds()) + 20
        r = self.feed("lying", 5, end, step_s=5)
        self.assertEqual(r["state"], "sleeping")
        self.assertLessEqual(abs((self.store.started[0] - still_from).total_seconds()), 5)

    def test_sleep_survives_blanket_and_ends_on_sitting_up(self) -> None:
        from server.services.activity.body_state import SLEEP_AFTER

        self.feed("lying", 0, int(SLEEP_AFTER.total_seconds()) + 30, step_s=5)
        self.assertEqual(self.feed(None, 600, 4000, step_s=60)["state"], "sleeping")   # covered / lights off
        r = None
        for s in range(4000, 4006):
            r = self.t.update(skeleton("sitting"), T0 + timedelta(seconds=s))
            if r["events"]:
                break
        self.assertEqual(r["state"], "sitting")
        woke = next(e for e in r["events"] if e["kind"] == "state")
        self.assertEqual(woke["from"], "sleeping")
        self.assertGreater(woke["slept_minutes"], 60)
        self.assertEqual(len(self.store.ended), 1)

    def test_tossing_and_turning_ends_sleep(self) -> None:
        from server.services.activity.body_state import SLEEP_AFTER, WAKE_STIRS

        self.feed("lying", 0, int(SLEEP_AFTER.total_seconds()) + 30, step_s=5)
        base = int(SLEEP_AFTER.total_seconds()) + 30
        r = None
        for i in range(WAKE_STIRS + 1):
            r = self.t.update(skeleton("lying", dx=0.12 * (i % 2), dy=0.05 * (i % 2)), T0 + timedelta(seconds=base + i))
        self.assertEqual(r["state"], "lying")

    def test_moving_while_lying_is_not_sleep(self) -> None:
        from server.services.activity.body_state import SLEEP_AFTER

        r = None
        for i, s in enumerate(range(0, int(SLEEP_AFTER.total_seconds()) + 60, 5)):
            r = self.t.update(skeleton("lying", dx=0.03 * (i % 2)), T0 + timedelta(seconds=s))   # reading on the bed
        self.assertEqual(r["state"], "lying")
        self.assertEqual(self.store.started, [])

    def test_sitting_too_long_nudges_once(self) -> None:
        from server.services.activity.body_state import SIT_NUDGE_AFTER

        self.feed("sitting", 0, 3)
        mins = int(SIT_NUDGE_AFTER.total_seconds())
        nudges = []
        for s in range(3, mins + 600, 60):
            nudges += [e for e in self.t.update(skeleton("sitting"), T0 + timedelta(seconds=s))["events"] if e["kind"] == "sit_long"]
        self.assertEqual(len(nudges), 1)
        self.assertGreaterEqual(nudges[0]["minutes"], 60)

    def test_touch_needs_a_dwell_and_is_not_repeated(self) -> None:
        self.t.set_objects([{"label": "keys", "box": [0.7, 0.7, 0.8, 0.8]}])
        first = self.t.update(skeleton("sitting", hand=(0.75, 0.75)), T0)
        self.assertFalse([e for e in first["events"] if e["kind"] == "touch"])   # just passing through
        second = self.t.update(skeleton("sitting", hand=(0.75, 0.75)), T0 + timedelta(seconds=1))
        self.assertIn({"kind": "touch", "label": "keys"}, second["events"])
        again = [self.t.update(skeleton("sitting", hand=(0.75, 0.75)), T0 + timedelta(seconds=s))["events"] for s in range(2, 10)]
        self.assertFalse(any(e["kind"] == "touch" for ev in again for e in ev))
        self.t.update(skeleton("sitting"), T0 + timedelta(seconds=40))
        self.t.update(skeleton("sitting", hand=(0.75, 0.75)), T0 + timedelta(seconds=41))
        later = self.t.update(skeleton("sitting", hand=(0.75, 0.75)), T0 + timedelta(seconds=42))
        self.assertIn({"kind": "touch", "label": "keys"}, later["events"])

    def test_sitting_on_a_seat_is_reported(self) -> None:
        self.t.set_objects([{"label": "sofa", "box": [0.3, 0.5, 0.7, 0.8]}])
        events = []
        for s in range(5):
            events += self.t.update(skeleton("sitting"), T0 + timedelta(seconds=s))["events"]
        self.assertIn({"kind": "sit", "label": "sofa"}, events)
        self.assertEqual(self.t.update(skeleton("sitting"), T0 + timedelta(seconds=6))["seat"], "sofa")

    def test_thermal_map_heats_where_the_body_is_and_moves(self) -> None:
        from server.services.activity.body_state import HEAT_H, HEAT_W

        self.feed("sitting", 0, 20)                                # still, centered around x 0.5, y ~0.47
        heat = self.t.heatmap()
        self.assertEqual((heat["width"], heat["height"]), (HEAT_W, HEAT_H))
        row, col = int(0.475 * HEAT_H), int(0.5 * HEAT_W)
        self.assertGreaterEqual(heat["presence"][row][col], 19)
        self.assertEqual(sum(map(sum, heat["motion"])), 0)         # sitting still: no movement heat
        for i in range(10):
            self.t.update(skeleton("sitting", dx=0.05 * (i % 2)), T0 + timedelta(seconds=30 + i))
        self.assertGreater(sum(map(sum, self.t.heatmap()["motion"])), 0)

    def test_thermal_map_persists(self) -> None:
        from server.services.activity.body_state import BodyTracker

        self.feed("standing", 0, 5)
        self.t.update(skeleton("standing"), T0 + timedelta(minutes=2))     # triggers the periodic save
        again = BodyTracker(path=self.t.path, sleep_store=self.store)
        self.assertGreater(sum(map(sum, again.heatmap()["presence"])), 0)

    def test_time_totals(self) -> None:
        self.feed("sitting", 0, 1800, step_s=30)          # 30 min sitting
        self.feed("standing", 1800, 2400, step_s=30)      # 10 min standing
        summary = self.t.summary(now=T0 + timedelta(seconds=2400), day_start=T0)
        self.assertAlmostEqual(summary["minutes"]["sitting"], 30, delta=1)
        self.assertAlmostEqual(summary["minutes"]["standing"], 10, delta=1)
        self.assertEqual(summary["state"], "standing")

    def test_sleep_shows_in_summary(self) -> None:
        from server.services.activity.body_state import SLEEP_AFTER

        self.feed("lying", 0, int(SLEEP_AFTER.total_seconds()) + 30, step_s=5)
        self.feed(None, 600, 7200, step_s=300)
        self.feed("standing", 7200, 7210)
        summary = self.t.summary(now=T0 + timedelta(seconds=7300), day_start=T0)
        self.assertGreater(summary["minutes"]["sleeping"], 100)
        self.assertGreater(summary["last_sleep"]["minutes"], 100)


if __name__ == "__main__":
    unittest.main()


class InBedTests(unittest.TestCase):
    """Under a blanket the pose model sees nobody: "in bed" comes from getting there, sleep from a still bed."""

    BED = [{"label": "bed", "box": [0.3, 0.45, 0.9, 0.9]}]

    def setUp(self) -> None:
        from server.services.activity.body_state import BodyTracker

        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = FakeSleepStore()
        self.t = BodyTracker(path=Path(self.dir.name) / "timeline.json", sleep_store=self.store)
        self.t.set_objects(self.BED)

    def feed(self, kind, start_s, end_s, bed=None, step_s=1, **kw):
        out = None
        for s in range(start_s, end_s, step_s):
            out = self.t.update(skeleton(kind, **kw) if kind else None, T0 + timedelta(seconds=s), bed_motion=bed)
        return out

    def test_vanishing_into_the_bed_is_in_bed_not_away(self) -> None:
        self.feed("standing", 0, 5, bed=0.0)
        self.feed("sitting", 5, 10, bed=0.0, dx=0.1)       # sits on the bed (hips inside its box)
        self.assertEqual(self.feed(None, 10, 60, bed=0.05)["state"], "in_bed")   # pulls the blanket up: gone

    def test_camera_off_does_not_stretch_in_bed(self) -> None:
        import json
        self.feed("standing", 0, 5, bed=0.0)
        self.feed("sitting", 5, 10, bed=0.0, dx=0.1)
        self.feed(None, 10, 20, bed=0.05)                      # in bed, out of sight
        self.feed("sitting", 7200, 7205, bed=0.0)              # the camera page reopens two hours later
        segs = json.loads((Path(self.dir.name) / "timeline.json").read_text())
        in_bed = [x for x in segs if x["state"] == "in_bed"]
        self.assertTrue(in_bed)
        self.assertLessEqual(datetime.fromisoformat(in_bed[-1]["end"]), T0 + timedelta(seconds=20))

    def test_walking_out_of_the_frame_is_still_away(self) -> None:
        self.feed("standing", 0, 5, bed=0.0)
        self.feed("standing", 5, 8, bed=0.0, dx=0.45)      # at the right edge of the frame, not on the bed
        self.assertEqual(self.feed(None, 8, 60, bed=0.0)["state"], "away")

    def test_a_still_bed_becomes_sleep_from_when_it_went_still(self) -> None:
        self.feed("sitting", 0, 5, bed=0.0, dx=0.1)
        self.feed(None, 5, 120, bed=0.1)                    # settling in: moving under the blanket
        out = self.feed(None, 120, 120 + 9 * 60, bed=0.005, step_s=5)   # then still for 9 minutes
        self.assertEqual(out["state"], "sleeping")
        self.assertEqual(self.store.started[0], T0 + timedelta(seconds=120))   # asleep since it went still

    def test_tossing_and_turning_ends_sleep_but_not_bed(self) -> None:
        self.feed("sitting", 0, 5, bed=0.0, dx=0.1)
        self.feed(None, 5, 5 + 9 * 60, bed=0.005, step_s=5)
        self.assertEqual(self.t.s.state, "sleeping")
        out = self.feed(None, 600, 604, bed=0.2)            # turning over for a few seconds
        self.assertEqual(out["state"], "in_bed")
        self.assertEqual(self.feed("standing", 604, 610, bed=0.2, dx=-0.3)["state"], "standing")   # got up, beside the bed

    def test_movement_in_the_bed_while_nobody_is_visible_means_someone_is_in_it(self) -> None:
        self.assertEqual(self.feed(None, 0, 60, bed=0.0)["state"], "away")        # an empty, still bed
        self.assertEqual(self.feed(None, 60, 61, bed=0.15)["state"], "away")      # one flicker isn't enough
        self.assertEqual(self.feed(None, 61, 64, bed=0.15)["state"], "in_bed")    # keeps moving: someone's in it

    def test_a_real_turn_under_the_blanket_counts(self) -> None:
        # Measured in the user's bed: still (0.0), then turning over: 0.0229, 0.0232, 0.0362, 0.2161 over 8 s.
        self.feed(None, 0, 30, bed=0.0)
        out = None
        for s, v in ((30, 0.0229), (34, 0.0232), (36, 0.0362), (38, 0.2161)):
            out = self.t.update(None, T0 + timedelta(seconds=s), bed_motion=v)
        self.assertEqual(out["state"], "in_bed")

    def test_camera_noise_alone_is_not_someone_in_bed(self) -> None:
        for s in range(0, 120, 2):
            out = self.t.update(None, T0 + timedelta(seconds=s), bed_motion=0.01 if s % 10 == 0 else 0.0)
        self.assertEqual(out["state"], "away")

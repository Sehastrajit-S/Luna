"""The growing 3D map (server/services/perception/scene3d.py): views matched by features, placed by the turn between them."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from tests.tools import _bootstrap  # noqa: F401

from server.services.perception import scene3d  # noqa: E402


def room(seed=3, w=3600, h=1100):
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), 40, np.uint8)
    for _ in range(900):                       # lots of corners and blobs to match on
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        color = tuple(int(c) for c in rng.integers(30, 255, 3))
        if rng.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + int(rng.integers(8, 60)), y + int(rng.integers(8, 60))), color, -1)
        else:
            cv2.circle(img, (x, y), int(rng.integers(5, 30)), color, -1)
    return img


def jpeg(img):
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


class MapTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        for target, value in ((scene3d, "MAP_DIR"),):
            p = mock.patch.object(scene3d, value, tmp)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("server.services.training.dataset_recorder.depth_map", side_effect=lambda f: np.full((364, 644), 0.5, np.float32))
        p.start()
        self.addCleanup(p.stop)
        self.mug_x = 0.45                      # where the mug's centre is in the picture (moves as the camera turns)
        p = mock.patch("server.services.perception.scene_memory.snapshot", side_effect=lambda **_: {"objects": [
            {"label": "mug", "box": [self.mug_x - 0.05, 0.4, self.mug_x + 0.05, 0.5], "seen": 9, "status": "here", "view": None}]})
        p.start()
        self.addCleanup(p.stop)
        self.room = room()

    def view(self, yaw_deg):
        """What a 1280×720 camera sees after turning yaw_deg to the right, rendered with a true rotation."""
        W, H = 1280, 720
        fx = scene3d.F_NORM * W
        big_h, big_w = self.room.shape[:2]
        K = np.array([[fx, 0, W / 2], [0, fx, H / 2], [0, 0, 1]])
        K_big = np.array([[fx, 0, big_w / 2], [0, fx, big_h / 2], [0, 0, 1]])
        t = math.radians(yaw_deg)
        R = np.array([[math.cos(t), 0, math.sin(t)], [0, 1, 0], [-math.sin(t), 0, math.cos(t)]])   # OpenCV axes
        Hm = K @ R.T @ np.linalg.inv(K_big)
        return jpeg(cv2.warpPerspective(self.room, Hm, (W, H)))

    def test_turning_adds_views_with_the_right_angle_and_only_new_area(self):
        self.assertEqual(scene3d.observe(self.view(0)), "first")
        self.assertEqual(scene3d.observe(self.view(1)), "same")            # a nudge: same direction
        u = 0.5 + (self.mug_x - 0.5)
        x = (u - 0.5) / scene3d.F_NORM
        self.mug_x = 0.5 + math.tan(math.atan(x) - math.radians(22)) * scene3d.F_NORM   # the mug after a 22° turn right
        self.assertEqual(scene3d.observe(self.view(22)), "new")            # turned right
        index = scene3d._index()
        self.assertEqual(len(index["views"]), 2)
        R = scene3d._load_view(index["views"][1]["id"])["R"]
        self.assertAlmostEqual(scene3d._angle_deg(R), 22, delta=2.0)
        self.assertLess(R[0, 2], 0)                                          # turned right: its -Z axis points toward +x
        m = scene3d.build()
        first, second = m["views"]
        self.assertLess(second["new_points"], first["new_points"] * 0.6)    # mostly already covered
        self.assertGreater(second["new_points"], 0)
        self.assertEqual([o["label"] for o in m["objects"]], ["mug"])        # the same mug from both views, once

    def test_a_view_with_nothing_in_common_is_not_placed(self):
        scene3d.observe(self.view(0))
        other = jpeg(room(seed=99)[:, :1280])
        self.assertEqual(scene3d.observe(other), "lost")
        self.assertEqual(len(scene3d._index()["views"]), 1)
        scene3d.reset()
        self.assertEqual(scene3d._index()["views"], [])


if __name__ == "__main__":
    unittest.main()

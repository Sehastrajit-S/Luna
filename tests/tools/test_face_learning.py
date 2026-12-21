"""Faces keep learning new views (server/services/perception/faces.py _learn / prune_outliers)."""
import unittest

import numpy as np

from tests.tools import _bootstrap  # noqa: F401

from server.services.perception import faces  # noqa: E402


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


class LearnTests(unittest.TestCase):
    def setUp(self):
        self.book = faces.FaceBook.__new__(faces.FaceBook)

    def test_keeps_learning_when_full_by_replacing_the_most_redundant_view(self):
        rng = np.random.default_rng(1)
        base = unit(rng.normal(size=128))
        stored = [list(unit(base + 0.05 * rng.normal(size=128))) for _ in range(faces.MAX_EMBEDDINGS)]   # all near-identical
        person = {"embeddings": stored}
        new_angle = unit(base + 0.9 * unit(rng.normal(size=128)))
        sim = float(np.max(np.asarray(stored) @ new_angle))
        self.assertTrue(faces.LEARN_MIN <= sim < faces.DISTINCT)
        self.assertTrue(self.book._learn(person, new_angle, sim))
        self.assertEqual(len(person["embeddings"]), faces.MAX_EMBEDDINGS)                      # replaced, not grown
        self.assertTrue(any(np.allclose(e, new_angle, atol=1e-4) for e in person["embeddings"]))

    def test_unsure_matches_are_not_learned(self):
        person = {"embeddings": [list(unit(np.ones(128)))]}
        self.assertFalse(self.book._learn(person, unit(np.arange(128.0)), 0.42))                # recognised, not surely

    def test_outlier_view_is_dropped(self):
        rng = np.random.default_rng(2)
        base = unit(rng.normal(size=128))
        good = [list(unit(base + 0.05 * rng.normal(size=128))) for _ in range(8)]
        person = {"embeddings": good + [list(unit(rng.normal(size=128)))]}                      # someone else
        self.assertEqual(faces.FaceBook.prune_outliers(person), 1)
        self.assertEqual(len(person["embeddings"]), 8)


if __name__ == "__main__":
    unittest.main()

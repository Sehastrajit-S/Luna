"""Visual intelligence → People: grouping, naming, merging and forgetting faces (server/services/perception/faces.py)."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from tests.tools import _bootstrap  # noqa: F401


def unit(seed: int) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=128).astype(np.float32)
    return v / np.linalg.norm(v)


class FaceBookTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception.faces import FaceBook

        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.book = FaceBook(store_dir=self.root / "faces", detector_model=self.root / "none.onnx",
                             recognizer_model=self.root / "none.onnx")
        self.book._people = {}

    def tearDown(self) -> None:
        self.dir.cleanup()

    def add(self, pid: str, number: int, name=None, seed=0, days_ago=0) -> None:
        seen = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
        self.book._people[pid] = {"id": pid, "name": name, "number": number, "seen": 3, "first_seen": seen,
                                  "last_seen": seen, "embeddings": [unit(seed).tolist()]}
        (self.root / "faces").mkdir(exist_ok=True)
        (self.root / "faces" / f"{pid}.jpg").write_bytes(b"jpg")

    def test_matching_prefers_the_closest_person(self) -> None:
        from server.services.perception.faces import MATCH

        self.add("a", 1, seed=1)
        self.add("b", 2, seed=2)
        person, sim = self.book._match(unit(2))
        self.assertEqual(person["id"], "b")
        self.assertGreater(sim, 0.99)
        _, stranger = self.book._match(unit(99))
        self.assertLess(stranger, MATCH)

    def test_unnamed_people_get_numbers_and_names_sort_first(self) -> None:
        self.add("a", 1)
        self.add("b", 2, name="Taylor")
        listing = self.book.people()
        self.assertEqual([p["label"] for p in listing], ["Taylor", "Person 1"])

    def test_naming_the_same_as_someone_merges(self) -> None:
        self.add("a", 1, name="Taylor", seed=1)
        self.add("b", 2, seed=2)
        result = self.book.rename("b", "  taylor ")
        self.assertEqual(result["id"], "a")
        self.assertEqual(result["merged_from"], "b")
        self.assertEqual(len(self.book._people["a"]["embeddings"]), 2)
        self.assertNotIn("b", self.book._people)
        self.assertFalse((self.root / "faces" / "b.jpg").exists())

    def test_rename_clear_and_forget(self) -> None:
        from server.services.perception.faces import FacesError

        self.add("a", 1)
        self.assertEqual(self.book.rename("a", "Mum")["label"], "Mum")
        self.assertEqual(self.book.rename("a", "")["label"], "Person 1")
        self.book.forget("a")
        self.assertEqual(self.book.people(), [])
        with self.assertRaises(FacesError) as ctx:
            self.book.forget("a")
        self.assertEqual(ctx.exception.kind, "not_found")

    def test_old_unnamed_groups_expire_but_named_stay(self) -> None:
        from server.services.perception.faces import FaceBook, UNNAMED_TTL_DAYS

        self.add("old", 1, days_ago=UNNAMED_TTL_DAYS + 1)
        self.add("named", 2, name="Taylor", days_ago=UNNAMED_TTL_DAYS + 1)
        self.add("fresh", 3)
        self.book._save()
        reloaded = FaceBook(store_dir=self.root / "faces")
        self.assertEqual({p["id"] for p in reloaded.people()}, {"named", "fresh"})

    def test_missing_models_is_not_configured(self) -> None:
        from server.services.perception.faces import FacesError

        with self.assertRaises(FacesError) as ctx:
            self.book._models()
        self.assertEqual(ctx.exception.kind, "not_configured")

    def test_bad_frame(self) -> None:
        from server.services.perception.faces import FacesError

        with self.assertRaises(FacesError) as ctx:
            self.book.analyze(b"not an image")
        self.assertEqual(ctx.exception.kind, "bad_image")


class OwnerTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception.faces import FaceBook

        self.dir = tempfile.TemporaryDirectory()
        self.book = FaceBook(store_dir=Path(self.dir.name))
        now = datetime.now(timezone.utc).isoformat()
        self.book._people = {
            pid: {"id": pid, "name": name, "number": i, "seen": seen, "first_seen": now, "last_seen": now, "embeddings": []}
            for i, (pid, name, seen) in enumerate((("a", "Taylor", 90), ("b", "Mum", 10), ("c", None, 500)))
        }

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_most_seen_named_person_is_the_owner_until_marked(self) -> None:
        self.assertEqual(self.book.owner_name(), "Taylor")          # the unnamed, most-seen face doesn't count
        self.book.set_owner("b")
        self.assertEqual(self.book.owner_name(), "Mum")
        self.assertEqual([p["owner"] for p in self.book.people() if p["name"]], [True, False])

    def test_owner_needs_a_name(self) -> None:
        from server.services.perception.faces import FacesError

        with self.assertRaises(FacesError) as ctx:
            self.book.set_owner("c")
        self.assertEqual(ctx.exception.kind, "bad_name")


class BrightenTests(unittest.TestCase):
    def test_lifts_dark_frames_and_leaves_bright_ones(self) -> None:
        from server.services.perception.faces import DARK_MEAN, brighten

        dark = np.full((60, 80, 3), 12, np.uint8)
        dark[20:40, 30:50] = 30                      # a dim "face" in a dark room
        lifted = brighten(dark)
        self.assertGreater(lifted.mean(), 60)
        self.assertGreater(int(lifted[30, 40, 0]), int(lifted[5, 5, 0]))   # contrast is kept
        bright = np.full((60, 80, 3), DARK_MEAN + 40, np.uint8)
        self.assertIs(brighten(bright), bright)


if __name__ == "__main__":
    unittest.main()

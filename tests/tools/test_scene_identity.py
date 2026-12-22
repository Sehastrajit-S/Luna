"""Room memory quality: one entry per thing, one name per thing, probation, cleanup migration.
(server/services/perception/scene_memory.py, server/services/perception/object_names.py)"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.tools import _bootstrap  # noqa: F401

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def at(seconds: float):
    return T0 + timedelta(seconds=seconds)


class NameTests(unittest.TestCase):
    def test_canonical_names(self) -> None:
        from server.services.perception.object_names import canonical as c

        cases = {"Pair of Eyeglasses": "glasses", "small Christmas trees": "christmas tree", "Trash-can": "trash can",
                 "coffee mugs": "mug", "boxes": "box", "shelves": "shelf", "T-shirt": "t-shirt", "keys": "key",
                 "Headphones": "headphones", "cell phone": "phone", "batteries": "battery", "clothes": "clothes",
                 "bed with black comforter": "bed", "jar with red label": "jar", "can of nuts": "nut can",
                 "pile of papers": "paper pile", "reese's peanut butter cups": "reese's peanut butter cup",
                 "microphone with green light": "microphone", "white shelf with clothes": "white shelf"}
        for raw, want in cases.items():
            self.assertEqual(c(raw), want, raw)

    def test_vague_and_people(self) -> None:
        from server.services.perception.object_names import is_vague

        for name in ("object", "white object", "text", "sand", "man", "wall", "black", "something"):
            self.assertTrue(is_vague(name), name)
        for name in ("black bag", "lamp", "trash can", "green fabric"):
            self.assertFalse(is_vague(name), name)

    def test_compatible_names(self) -> None:
        from server.services.perception.object_names import compatible

        self.assertTrue(compatible("bag", "black bag"))
        self.assertTrue(compatible("glasses", "eyeglasses"))
        self.assertTrue(compatible("device", "speaker"))            # a vague stand-in
        self.assertFalse(compatible("trash can", "black box"))       # the over-merge this fixes
        self.assertFalse(compatible("white shelf", "black box"))
        self.assertFalse(compatible("plastic container", "black box"))


class MemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.perception import scene_memory

        self.m = scene_memory
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "scene.json"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def labels(self):
        return sorted(o["label"] for o in self.m.snapshot(self.path, at(10_000))["objects"])

    def rounds(self, objects, times=(0, 30, 61), **kw):
        out = []
        for t in times:
            out = self.m.observe(objects, at(t), self.path, **kw)
        return out

    def test_probation_needs_three_rounds_over_a_minute(self) -> None:
        lamp = [{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.3]}]
        self.m.observe(lamp, at(0), self.path)
        self.m.observe(lamp, at(5), self.path)
        self.m.observe(lamp, at(10), self.path)          # 3 rounds, but only 10 s
        self.assertEqual(self.labels(), [])
        self.assertEqual(self.m.snapshot(self.path, at(11))["on_probation"], 1)
        self.m.observe(lamp, at(61), self.path)
        self.assertEqual(self.labels(), ["lamp"])

    def test_one_frame_mistakes_never_get_in(self) -> None:
        self.m.observe([{"label": "sand", "box": [0.5, 0.5, 0.6, 0.6]}], at(0), self.path)
        self.m.observe([{"label": "teapot", "box": [0.5, 0.5, 0.6, 0.6]}], at(0), self.path)
        self.m.observe([], at(700), self.path)            # 10+ minutes later: candidates expire
        self.assertEqual(self.labels(), [])
        self.assertEqual(self.m.snapshot(self.path, at(701))["on_probation"], 0)

    def test_name_must_mostly_agree(self) -> None:
        box = [0.5, 0.5, 0.6, 0.6]
        for t, name in ((0, "bag"), (30, "black bag"), (45, "bag"), (61, "bag")):
            self.m.observe([{"label": name, "box": box}], at(t), self.path)
        self.assertEqual(self.labels(), ["bag"])

    def test_vague_and_people_are_never_remembered(self) -> None:
        self.rounds([{"label": "white object", "box": [0.1, 0.1, 0.2, 0.2]}, {"label": "man", "box": [0.3, 0.1, 0.6, 0.9]},
                     {"label": "text", "box": [0.7, 0.1, 0.8, 0.2]}])
        self.assertEqual(self.labels(), [])

    def test_two_of_the_same_thing_are_two_entries(self) -> None:
        mugs = [{"label": "mug", "box": [0.1, 0.5, 0.2, 0.6]}, {"label": "mug", "box": [0.7, 0.5, 0.8, 0.6]}]
        self.rounds(mugs)
        self.assertEqual(self.labels(), ["mug", "mug"])
        self.assertEqual(self.m.observe(mugs, at(120), self.path), [])     # both where they were: no moves

    def test_a_second_one_while_the_first_is_still_tracked(self) -> None:
        self.rounds([{"label": "mug", "box": [0.1, 0.5, 0.2, 0.6], "track": 1}])
        # The detector missed the first mug this round, but the live tracker still holds it (track 1):
        # a mug elsewhere is a second mug, not the first one moving.
        moved = self.rounds([{"label": "mug", "box": [0.7, 0.5, 0.8, 0.6], "track": 2}], times=(100, 130, 161),
                            live_tracks={1, 2})
        self.assertEqual(moved, [])
        self.assertEqual(self.labels(), ["mug", "mug"])

    def test_it_moved_when_the_old_track_is_gone(self) -> None:
        self.rounds([{"label": "mug", "box": [0.1, 0.5, 0.2, 0.6], "track": 1}])
        moved = self.m.observe([{"label": "mug", "box": [0.7, 0.5, 0.8, 0.6], "track": 2}], at(100), self.path,
                               live_tracks={2})
        self.assertEqual([e["kind"] for e in moved], ["moved"])
        self.assertEqual(self.labels(), ["mug"])

    def test_renaming_one_thing_leaves_others_with_that_name_alone(self) -> None:
        self.rounds([{"label": "black box", "box": [0.1, 0.1, 0.2, 0.2]}, {"label": "black box", "box": [0.7, 0.7, 0.8, 0.8]}])
        self.assertTrue(self.m.relabel("black box", "trash can", at(100), self.path, box=[0.7, 0.7, 0.8, 0.8]))
        self.assertEqual(self.labels(), ["black box", "trash can"])

    def test_a_relabel_far_from_any_such_thing_does_nothing(self) -> None:
        self.rounds([{"label": "black box", "box": [0.1, 0.1, 0.2, 0.2]}])
        self.assertFalse(self.m.relabel("black box", "trash can", at(100), self.path, box=[0.8, 0.8, 0.9, 0.9]))
        self.assertEqual(self.labels(), ["black box"])

    def test_synonyms_are_one_thing(self) -> None:
        box = [0.4, 0.4, 0.5, 0.5]
        self.rounds([{"label": "glasses", "box": box}])
        self.m.observe([{"label": "Eyeglasses", "box": box}], at(100), self.path)
        self.assertEqual(self.labels(), ["glasses"])

    def test_a_vague_stand_in_name_is_the_thing_at_that_spot(self) -> None:
        self.rounds([{"label": "speaker", "box": [0.4, 0.4, 0.5, 0.5]}])
        self.m.observe([{"label": "device", "box": [0.41, 0.4, 0.5, 0.5]}], at(100), self.path)
        self.assertEqual(self.labels(), ["speaker"])

    def test_vocabulary_lists_names_in_view(self) -> None:
        self.rounds([{"label": "lamp", "box": [0.1, 0.1, 0.2, 0.3]}, {"label": "mug", "box": [0.5, 0.5, 0.6, 0.6]}])
        self.assertEqual(sorted(self.m.vocabulary(path=self.path)), ["lamp", "mug"])
        self.m.camera_moved("changed", at=at(200), path=self.path)
        self.assertEqual(self.m.vocabulary(path=self.path), [])


class MigrationTests(unittest.TestCase):
    def test_old_memory_is_cleaned_up_and_backed_up(self) -> None:
        from server.services.perception import scene_memory as m

        old = {
            "objects": {
                "glasses": {"label": "glasses", "box": [0.4, 0.4, 0.5, 0.5], "first_seen": at(0).isoformat(),
                            "last_seen": at(100).isoformat(), "seen": 5},
                "eyeglasses": {"label": "eyeglasses", "box": [0.41, 0.4, 0.5, 0.5], "first_seen": at(0).isoformat(),
                               "last_seen": at(50).isoformat(), "seen": 3},
                "man": {"label": "man", "box": [0.2, 0.1, 0.6, 0.9], "first_seen": at(0).isoformat(),
                        "last_seen": at(100).isoformat(), "seen": 9},
                "text": {"label": "text", "box": [0.8, 0.8, 0.9, 0.9], "first_seen": at(0).isoformat(),
                         "last_seen": at(100).isoformat(), "seen": 4},
                "teapot": {"label": "teapot", "box": [0.1, 0.1, 0.2, 0.2], "first_seen": (T0 - timedelta(days=3)).isoformat(),
                           "last_seen": (T0 - timedelta(days=3)).isoformat(), "seen": 1},
                "Black Bags": {"label": "Black Bags", "box": [0.7, 0.1, 0.9, 0.4], "first_seen": at(0).isoformat(),
                               "last_seen": at(90).isoformat(), "seen": 6, "status": "here"},
            },
            "events": [{"at": at(10).isoformat(), "kind": "moved", "label": "Eyeglasses", "from": "a", "to": "b"}],
        }
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "scene.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            snap = m.snapshot(path, at(200))
            self.assertEqual(sorted(o["label"] for o in snap["objects"]), ["black bag", "glasses"])
            glasses = next(o for o in snap["objects"] if o["label"] == "glasses")
            self.assertEqual(glasses["seen"], 8)
            self.assertEqual(next(o for o in snap["objects"] if o["label"] == "black bag")["status"], "here")
            self.assertEqual(snap["events"][0]["label"], "glasses")
            self.assertTrue((Path(d) / "scene.v1.bak.json").exists())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["format"], 2)


if __name__ == "__main__":
    unittest.main()

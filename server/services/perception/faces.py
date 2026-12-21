"""Faces for the Visual intelligence app: detect, group, and let the user name people.

Like a photo library's "People": every face the camera sees is matched
against the people Luna already knows. A new face starts a new unnamed group
("Person 3"); the user can name a group, give two groups the same name to
merge them, or forget one. Unnamed groups are forgotten after
UNNAMED_TTL_DAYS without being seen.

Runs on the server's CPU with OpenCV's YuNet detector and SFace recognizer
(models in data/models/faces). Nothing leaves the machine. Stored per person:
a name, a 112×112 face thumbnail, and up to MAX_EMBEDDINGS face embeddings.
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from server.config import DATA_DIR

logger = logging.getLogger("luna.faces")

MODEL_DIR = DATA_DIR / "models" / "faces"
DETECTOR_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER_MODEL = MODEL_DIR / "face_recognition_sface_2021dec.onnx"
STORE_DIR = DATA_DIR / "faces"

MAX_SIDE = 960               # frames are downscaled to this before detection
MIN_SCORE = 0.85             # detector confidence
MIN_FACE_PX = 36             # smaller faces are too blurry to recognize reliably
MATCH = 0.40                 # SFace cosine similarity: same person at or above this (OpenCV suggests 0.363)
DISTINCT = 0.80              # keep a new embedding only if it adds a new angle/lighting
MAX_EMBEDDINGS = 64
LEARN_MIN = 0.50             # only learn new views from confident matches (no drifting into someone else's face)
OUTLIER = 0.20               # a stored view this unlike all the others is a bad capture: dropped
UNNAMED_TTL_DAYS = 30


class FacesError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind   # bad_image | not_configured | not_found | bad_name


@dataclass
class Face:
    box: tuple[float, float, float, float]   # x1, y1, x2, y2 in 0..1
    person_id: str
    name: str | None
    label: str
    similarity: float
    new: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


DARK_MEAN = 70               # frames darker than this (0..255) are brightened before detection


def brighten(img: np.ndarray) -> np.ndarray:
    """Lift a dark camera frame (evening room, lamp off) so faces become detectable.

    Gamma first, scaled to how dark the frame is, then CLAHE on lightness for
    local contrast. Bright frames are returned unchanged.
    """
    import cv2

    mean = float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean())
    if mean >= DARK_MEAN:
        return img
    gamma = float(np.clip(np.log(110 / 255) / np.log(max(mean, 1.0) / 255), 0.25, 1.0))
    table = (np.linspace(0, 1, 256) ** gamma * 255).astype(np.uint8)
    lifted = cv2.LUT(img, table)
    lab = cv2.cvtColor(lifted, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def _unit(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n else v


class FaceBook:
    """The people store plus the OpenCV models. Thread-safe; OpenCV objects are not."""

    def __init__(self, store_dir: Path = STORE_DIR, detector_model: Path = DETECTOR_MODEL,
                 recognizer_model: Path = RECOGNIZER_MODEL):
        self.store_dir = store_dir
        self.detector_model = detector_model
        self.recognizer_model = recognizer_model
        self._lock = threading.Lock()
        self._detector = None
        self._recognizer = None
        self._people: dict[str, dict] | None = None
        self.in_view: list[dict] = []          # the latest frame's people, for the awareness rules
        self.in_view_at: datetime | None = None

    # ── Storage ──
    @property
    def _path(self) -> Path:
        return self.store_dir / "people.json"

    def _load(self) -> dict[str, dict]:
        if self._people is None:
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                self._people = {p["id"]: p for p in data.get("people", []) if p.get("id")}
            except (OSError, ValueError, KeyError, TypeError):
                self._people = {}
            self._expire()
            dropped = sum(self.prune_outliers(p) for p in self._people.values())
            if dropped:
                logger.info("Faces: dropped %d stored view(s) unlike the rest", dropped)
                self._save()
        return self._people

    def _save(self) -> None:
        self.store_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"people": list(self._people.values())}), encoding="utf-8")
        tmp.replace(self._path)

    def _expire(self) -> None:
        cutoff = _now() - timedelta(days=UNNAMED_TTL_DAYS)
        stale = [pid for pid, p in self._people.items()
                 if not p.get("name") and datetime.fromisoformat(p["last_seen"]) < cutoff]
        for pid in stale:
            self._drop(pid)
        if stale:
            self._save()

    def _drop(self, pid: str) -> None:
        self._people.pop(pid, None)
        (self.store_dir / f"{pid}.jpg").unlink(missing_ok=True)

    def _label(self, person: dict) -> str:
        return person.get("name") or f"Person {person['number']}"

    def _public(self, person: dict) -> dict:
        return {
            "id": person["id"], "name": person.get("name"), "label": self._label(person), "owner": bool(person.get("owner")),
            "seen": person.get("seen", 0), "first_seen": person["first_seen"], "last_seen": person["last_seen"],
        }

    # ── Models ──
    def _models(self):
        if self._detector is None:
            import cv2

            if not (self.detector_model.exists() and self.recognizer_model.exists()):
                raise FacesError("not_configured", f"Face models are missing from {self.detector_model.parent}.")
            self._detector = cv2.FaceDetectorYN.create(str(self.detector_model), "", (320, 320), MIN_SCORE, 0.3, 20)
            self._recognizer = cv2.FaceRecognizerSF.create(str(self.recognizer_model), "")
        return self._detector, self._recognizer

    # ── Recognition ──
    def _match(self, feature: np.ndarray) -> tuple[dict | None, float]:
        best, best_sim = None, -1.0
        for person in self._people.values():
            embeddings = np.asarray(person["embeddings"], dtype=np.float32)
            if embeddings.size == 0:
                continue
            sim = float(np.max(embeddings @ feature))
            if sim > best_sim:
                best, best_sim = person, sim
        return best, best_sim

    def _learn(self, person: dict, feature: np.ndarray, sim_to_best: float) -> bool:
        """Keep learning a person's look: every new angle, lighting or glasses-on/off view that's confidently them.
        Full: the new view replaces the most redundant stored one (the one most like the others), so the set keeps
        getting more varied instead of freezing on the first views it saw."""
        stored = person["embeddings"]
        if sim_to_best >= DISTINCT:
            return False                          # nothing new: it already knows this look
        if stored and sim_to_best < LEARN_MIN:
            return False                          # recognised, but not surely enough to learn from
        vec = [round(float(x), 5) for x in feature]
        if len(stored) < MAX_EMBEDDINGS:
            stored.append(vec)
            return True
        E = np.asarray(stored, dtype=np.float32)
        sims = E @ E.T
        np.fill_diagonal(sims, -1.0)
        redundancy = sims.max(axis=1)             # how close each view is to its nearest neighbour
        worst = int(np.argmax(redundancy))
        if float(np.max(E @ feature)) >= float(redundancy[worst]):
            return False                          # the new view would itself be the most redundant one
        stored[worst] = vec
        return True

    @staticmethod
    def prune_outliers(person: dict) -> int:
        """Drop stored views unlike all the others (a blurry frame, someone else's face mixed in early)."""
        E = np.asarray(person.get("embeddings") or [], dtype=np.float32)
        if len(E) < 6:
            return 0
        sims = E @ E.T
        np.fill_diagonal(sims, np.nan)
        typical = np.nanmedian(sims, axis=1)
        keep = typical >= OUTLIER
        dropped = int((~keep).sum())
        if dropped and keep.sum() >= 3:
            person["embeddings"] = [person["embeddings"][i] for i in range(len(E)) if keep[i]]
            return dropped
        return 0

    def coverage(self) -> list[dict]:
        """How varied each named person's stored views are (for the Stats page)."""
        with self._lock:
            people = self._load()
        out = []
        for p in people.values():
            E = np.asarray(p.get("embeddings") or [], dtype=np.float32)
            if not p.get("name") or not len(E):
                continue
            sims = E @ E.T
            spread = float(1 - sims[np.triu_indices(len(E), 1)].mean()) if len(E) > 1 else 0.0
            out.append({"name": p["name"], "views": len(E), "max_views": MAX_EMBEDDINGS, "seen": p.get("seen", 0),
                        "variety": round(spread, 2)})
        return out

    def analyze(self, data: bytes) -> list[Face]:
        """Detect faces in a JPEG/PNG frame and assign each to a person (creating new ones)."""
        import cv2

        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise FacesError("bad_image", "The camera frame couldn't be read.")
        h, w = img.shape[:2]
        scale = min(1.0, MAX_SIDE / max(w, h))
        if scale < 1.0:
            img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
            h, w = img.shape[:2]
        img = brighten(img)

        with self._lock:
            detector, recognizer = self._models()
            people = self._load()
            detector.setInputSize((w, h))
            _, found = detector.detect(img)
            faces: list[Face] = []
            claimed: set[str] = set()       # one person can't be two faces in the same frame
            changed = False
            now = _now().isoformat()
            for row in (found if found is not None else []):
                x, y, fw, fh = (float(v) for v in row[:4])
                if min(fw, fh) < MIN_FACE_PX:
                    continue
                aligned = recognizer.alignCrop(img, row)
                feature = _unit(recognizer.feature(aligned))
                person, sim = self._match(feature)
                new = person is None or sim < MATCH or person["id"] in claimed
                if new:
                    number = max((p.get("number", 0) for p in people.values()), default=0) + 1
                    person = {"id": uuid.uuid4().hex[:12], "name": None, "number": number, "seen": 0,
                              "first_seen": now, "last_seen": now, "embeddings": []}
                    people[person["id"]] = person
                    self._learn(person, feature, -1.0)
                    self.store_dir.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(self.store_dir / f"{person['id']}.jpg"), aligned)
                else:
                    self._learn(person, feature, sim)
                claimed.add(person["id"])
                person["seen"] = person.get("seen", 0) + 1
                person["last_seen"] = now
                changed = True
                box = (max(x / w, 0.0), max(y / h, 0.0), min((x + fw) / w, 1.0), min((y + fh) / h, 1.0))
                faces.append(Face(tuple(round(v, 4) for v in box), person["id"], person.get("name"),
                                  self._label(person), round(max(sim, 0.0), 3), new))
            if changed:
                self._save()
            self.in_view = [{"person_id": f.person_id, "name": f.name, "label": f.label,
                             "first_seen": people[f.person_id]["first_seen"]} for f in faces]
            self.in_view_at = _now()
            return faces

    # ── People ──
    def people(self) -> list[dict]:
        with self._lock:
            people = self._load().values()
            ordered = sorted(people, key=lambda p: (p.get("name") is None, p["last_seen"]), reverse=False)
            named = sorted((p for p in ordered if p.get("name")), key=lambda p: p["name"].lower())
            unnamed = sorted((p for p in ordered if not p.get("name")), key=lambda p: p["last_seen"], reverse=True)
            return [self._public(p) for p in named + unnamed]

    def thumb(self, pid: str) -> Path:
        with self._lock:
            if pid not in self._load():
                raise FacesError("not_found", "No such person.")
        path = self.store_dir / f"{pid}.jpg"
        if not path.exists():
            raise FacesError("not_found", "No photo for this person.")
        return path

    def rename(self, pid: str, name: str | None) -> dict:
        """Name a group. Naming it the same as another person merges the two."""
        name = (name or "").strip()[:60] or None
        with self._lock:
            people = self._load()
            person = people.get(pid)
            if person is None:
                raise FacesError("not_found", "No such person.")
            if name:
                twin = next((p for p in people.values()
                             if p["id"] != pid and (p.get("name") or "").lower() == name.lower()), None)
                if twin is not None:
                    twin["embeddings"] = (twin["embeddings"] + person["embeddings"])[-MAX_EMBEDDINGS:]
                    twin["seen"] = twin.get("seen", 0) + person.get("seen", 0)
                    twin["first_seen"] = min(twin["first_seen"], person["first_seen"])
                    twin["last_seen"] = max(twin["last_seen"], person["last_seen"])
                    self._drop(pid)
                    self._save()
                    return {**self._public(twin), "merged_from": pid}
            person["name"] = name
            self._save()
            return self._public(person)

    def set_owner(self, pid: str) -> dict:
        """Mark this person as the user (only one owner; they must have a name)."""
        with self._lock:
            people = self._load()
            person = people.get(pid)
            if person is None:
                raise FacesError("not_found", "No such person.")
            if not person.get("name"):
                raise FacesError("bad_name", "Give this person a name first.")
            for p in people.values():
                p["owner"] = p["id"] == pid
            self._save()
            return self._public(person)

    def owner_name(self) -> str:
        """The user's name as they named their own face: the marked owner, else the most-seen named person."""
        with self._lock:
            named = [p for p in self._load().values() if p.get("name")]
        marked = [p for p in named if p.get("owner")]
        pick = marked[0] if marked else max(named, key=lambda p: p.get("seen", 0), default=None)
        return pick["name"] if pick else ""

    def forget(self, pid: str) -> None:
        with self._lock:
            if pid not in self._load():
                raise FacesError("not_found", "No such person.")
            self._drop(pid)
            self._save()


facebook = FaceBook()

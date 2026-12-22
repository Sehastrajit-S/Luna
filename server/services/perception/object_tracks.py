"""Stable object tracks for the Visual intelligence app.

The vision model labels each frame on its own: a box can be called "chair"
once and "red chair" or "bag" the next time, a one-off false positive can
appear for a single frame, and anything the user stands in front of
vanishes. Tracks fix that:

- each detection is matched to an existing track by overlap (IoU) or a close
  center, so the same thing keeps one identity;
- a track's name is the majority of its labels (weighted toward recent
  ones), so a single wrong label can't rename it;
- a new track is shown only once it's been seen CONFIRM_HITS times, so a
  one-frame false positive never reaches the screen or the room memory;
- a confirmed track that isn't detected (blocked by the user, a hand, bad
  light) is kept for HOLD as "occluded" at its last place, and dropped after.

Boxes are normalized (x1, y1, x2, y2 in 0..1) and smoothed a little.
"""
from __future__ import annotations

import itertools
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MATCH_IOU = 0.3
MERGE_IOU = 0.6           # two tracks this overlapped are one thing seen under two names: merge them
MATCH_CENTER = 0.08          # or centers this close (fraction of the frame), for boxes that changed shape
CONFIRM_HITS = 2
HOLD = timedelta(seconds=20)
TENTATIVE_HOLD = timedelta(seconds=6)
LABEL_MEMORY = 12            # votes kept per track
SMOOTH = 0.5                 # new box weight
PEOPLE = {"person", "people", "man", "woman", "boy", "girl", "child", "kid", "guy", "lady", "human", "face", "user"}

_ids = itertools.count(1)


def iou(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _center_gap(a: list[float], b: list[float]) -> float:
    return (((a[0] + a[2]) - (b[0] + b[2])) ** 2 + ((a[1] + a[3]) - (b[1] + b[3])) ** 2) ** 0.5 / 2


def _norm(label: str) -> str:
    """One name per thing: 'Eyeglasses' and 'glasses' vote for the same name."""
    from server.services.perception.object_names import canonical

    return canonical(label) or " ".join(label.lower().split())


def _is_person(label: str) -> bool:
    return bool(set(_norm(label).split()) & PEOPLE)


@dataclass
class Track:
    id: int
    box: list[float]
    votes: list[str] = field(default_factory=list)
    hits: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    reported_label: str = ""          # the name last given out, to notice corrections

    @property
    def label(self) -> str:
        # recent labels count a little more, so a renamed-but-real change can win over time
        weights: Counter = Counter()
        for i, vote in enumerate(self.votes):
            weights[vote] += 1 + i / max(len(self.votes), 1)
        return weights.most_common(1)[0][0] if weights else ""

    @property
    def confidence(self) -> float:
        return round(self.votes.count(self.label) / len(self.votes), 2) if self.votes else 0.0

    @property
    def confirmed(self) -> bool:
        return self.hits >= CONFIRM_HITS


class ObjectTracker:
    def camera_moved(self, kind: str, dx: float = 0.0, dy: float = 0.0) -> None:
        """Shift every track with a pan; forget them all when the camera points somewhere new."""
        with self._lock:
            if kind == "shift":
                for t in self.tracks:
                    t.box = [t.box[0] + dx, t.box[1] + dy, t.box[2] + dx, t.box[3] + dy]
            else:
                self.tracks = []

    def __init__(self) -> None:
        self.tracks: list[Track] = []
        self._lock = threading.Lock()

    def update(self, detections: list[dict], at: datetime | None = None) -> list[dict]:
        """Feed one detection round; returns confirmed tracks (visible and occluded)."""
        at = at or datetime.now(timezone.utc)
        with self._lock:
            dets = [d for d in detections if d.get("label") and isinstance(d.get("box"), list) and len(d["box"]) == 4]
            # Greedy matching, best overlap first.
            pairs = []
            for ti, track in enumerate(self.tracks):
                for di, det in enumerate(dets):
                    overlap = iou(track.box, det["box"])
                    close = _center_gap(track.box, det["box"]) <= MATCH_CENTER
                    same_kind = _is_person(det["label"]) == _is_person(track.label)
                    if same_kind and (overlap >= MATCH_IOU or close):
                        pairs.append((overlap + (0.5 if close else 0), ti, di))
            used_t, used_d = set(), set()
            for _, ti, di in sorted(pairs, reverse=True):
                if ti in used_t or di in used_d:
                    continue
                used_t.add(ti)
                used_d.add(di)
                track, det = self.tracks[ti], dets[di]
                track.box = [round(o * (1 - SMOOTH) + n * SMOOTH, 4) for o, n in zip(track.box, det["box"])]
                track.votes = (track.votes + [_norm(det["label"])])[-LABEL_MEMORY:]
                track.hits += 1
                track.last_seen = at
            for di, det in enumerate(dets):
                if di not in used_d:
                    self.tracks.append(Track(next(_ids), list(det["box"]), [_norm(det["label"])], 1, at, at))
            self.tracks = [t for t in self.tracks
                           if at - t.last_seen <= (HOLD if t.confirmed else TENTATIVE_HOLD)]
            self._merge_duplicates()
            return [self._public(t, at) for t in self.tracks if t.confirmed]

    def _merge_duplicates(self) -> None:
        """One thing tracked twice (e.g. called "bag" in one frame and "black bag" in another): keep the older
        track and pool the votes, so the name most detections agree on wins. Only when the names could be the
        same thing: a trash can overlapping a black box is two things, not one."""
        from server.services.perception.object_names import compatible

        kept: list[Track] = []
        for track in sorted(self.tracks, key=lambda t: t.id):
            twin = next((k for k in kept if iou(k.box, track.box) >= MERGE_IOU
                         and _is_person(k.label) == _is_person(track.label)
                         and compatible(k.label, track.label)), None)
            if twin is None:
                kept.append(track)
                continue
            twin.votes = (twin.votes + track.votes)[-LABEL_MEMORY:]
            twin.hits += track.hits
            if track.last_seen > twin.last_seen:
                twin.box, twin.last_seen = track.box, track.last_seen
            twin.merged_from = getattr(twin, "merged_from", []) + [track.reported_label or track.label]
        self.tracks = kept

    def _public(self, t: Track, at: datetime) -> dict:
        unseen = (at - t.last_seen).total_seconds()
        # A name correction: more detections now agree on a different name than the one given out before.
        corrected = []
        if t.reported_label and t.reported_label != t.label:
            corrected.append(t.reported_label)
        corrected += [n for n in getattr(t, "merged_from", []) if n and n != t.label]
        t.merged_from = []
        t.reported_label = t.label
        out = {
            "id": t.id, "label": t.label, "box": t.box, "hits": t.hits, "confidence": t.confidence,
            "occluded": unseen > 0.5, "unseen_seconds": round(unseen, 1),
        }
        if corrected:
            out["corrected_from"] = sorted(set(corrected))
        return out

    def current(self, at: datetime | None = None) -> list[dict]:
        """Confirmed tracks right now, without feeding a new detection round."""
        at = at or datetime.now(timezone.utc)
        with self._lock:
            return [self._peek(t, at) for t in self.tracks if t.confirmed]

    def _peek(self, t: Track, at: datetime) -> dict:
        unseen = (at - t.last_seen).total_seconds()
        return {"id": t.id, "label": t.label, "box": t.box, "hits": t.hits, "confidence": t.confidence,
                "occluded": unseen > 0.5, "unseen_seconds": round(unseen, 1)}

    def reset(self) -> None:
        with self._lock:
            self.tracks = []


tracker = ObjectTracker()

"""Body awareness for the Visual intelligence app: posture, time, sleep, and hands on things.

The camera page runs MediaPipe Pose in the browser and posts the first
body's 33 keypoints a couple of times a second. From those this works out:

- posture: standing, sitting or lying (torso angle and how far the thighs
  drop below the hips; being inside a seat's box also counts as sitting),
- stillness: how much the keypoints move between samples,
- sleep: lying and still for SLEEP_AFTER starts a sleep record (written to
  the SleepLog table with label "camera"); it lasts through a blanket or the
  lights going off (no body visible) and ends when the user sits or stands,
- interactions with the room: a hand resting in an object's box, sitting on
  a seat (objects come from the latest vision detection),
- a timeline of away / standing / sitting / lying / sleeping with today's
  totals, and a nudge after sitting for SIT_NUDGE_AFTER.

All geometry works on normalized image coordinates (x right, y down, 0..1).
Pure functions are kept separate from the stateful tracker so the spatial
logic is easy to test.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.config import DATA_DIR

logger = logging.getLogger("luna.body")

# MediaPipe Pose landmark indices
NOSE, L_SHOULDER, R_SHOULDER, L_WRIST, R_WRIST = 0, 11, 12, 15, 16
L_INDEX, R_INDEX, L_HIP, R_HIP, L_KNEE, R_KNEE = 19, 20, 23, 24, 25, 26
HANDS = (L_INDEX, R_INDEX, L_WRIST, R_WRIST)

VISIBLE = 0.5
CONFIDENT = 0.8             # torso points must be this sure before a flat torso counts as lying
UNCLEAR_SAMPLES = 10        # visible but posture unclear this many samples in a row (~5 s): state becomes "present"
EDGE = 0.02                 # torso points closer than this to the frame edge are out-of-view guesses
LYING_ANGLE = 55            # torso this many degrees off vertical = lying
SITTING_THIGH = 0.45        # knees less than this × torso length below the hips = sitting
STILL = 0.02                # mean keypoint motion per sample (× torso length) below this = still
STIR = 0.12                 # motion above this while asleep counts as stirring
AWAY_AFTER = timedelta(seconds=30)
CAMERA_GAP = timedelta(minutes=6)    # no samples for this long = the camera was off (a hidden tab still sends ~1/min)
SLEEP_AFTER = timedelta(minutes=8)
WAKE_STIRS = 3              # stirring samples in a row (or sitting/standing) ends sleep
SIT_NUDGE_AFTER = timedelta(minutes=60)
TOUCH_SAMPLES = 2           # a hand in the same object's box this many samples in a row = touching it
TOUCH_REPEAT = timedelta(seconds=30)
POSTURE_WINDOW = 5          # posture is the majority of the last few samples (one bad frame doesn't flip it)
TIMELINE_DAYS = 7

SEATS = {"chair", "sofa", "couch", "bed", "bench", "stool", "seat", "armchair", "recliner"}
# In bed, out of sight. Under a blanket the pose model sees no body, so "in bed" comes from how you got there:
# last seen on the bed (hips or shoulders inside its box) and gone from there, not off the edge of the frame.
# Asleep vs awake then comes from movement inside the bed's box (the page sends the share of its pixels that
# changed since its last look, about once a second).
BEDS = {"bed", "mattress", "bunk"}
ON_BED_RECENT = timedelta(seconds=5)   # on the bed this close to the last sighting = disappeared into it
EDGE_EXIT = 0.08                       # last seen this close to the frame's side or bottom = walked out of view
BED_STILL = 0.02                       # changed share of the bed area below this = still
BED_STIR = 0.08                        # above this = turning over, getting up
BED_BURST = 0.15                       # one look above this = someone moved in the bed
BED_BURST_LOOKS = 3                    # …or this many looks above BED_STILL within BED_BURST_WINDOW
BED_BURST_WINDOW = timedelta(seconds=10)
PEOPLE = {"person", "people", "man", "woman", "boy", "girl", "child", "kid", "guy", "lady", "human", "face", "user"}
STATES = ("away", "present", "standing", "sitting", "lying", "in_bed", "sleeping")   # present: in view, posture unclear (close-up)

_PATH = DATA_DIR / "body_timeline.json"
_HEAT_PATH = DATA_DIR / "heatmap.json"
HEAT_W, HEAT_H = 32, 18          # thermal map grid over the camera view
HEAT_SAVE_EVERY = timedelta(minutes=1)
HEAT_DECAY = 0.995               # per save (~1/min): old habits fade over a few days, not instantly


# ── Geometry (pure) ──────────────────────────────────────────────────────────

@dataclass
class Point:
    x: float
    y: float
    v: float = 1.0

    @property
    def seen(self) -> bool:
        return self.v >= VISIBLE


def parse(landmarks: list) -> list[Point] | None:
    """[[x, y, visibility], …] × 33 → points, or None if malformed."""
    if not isinstance(landmarks, list) or len(landmarks) < 29:
        return None
    try:
        return [Point(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 1.0) for p in landmarks]
    except (TypeError, ValueError, IndexError):
        return None


def _mid(a: Point, b: Point) -> Point:
    return Point((a.x + b.x) / 2, (a.y + b.y) / 2, min(a.v, b.v))


def torso(body: list[Point]) -> tuple[Point, Point, float] | None:
    """(mid-shoulder, mid-hip, length) when both shoulders and hips are visible."""
    if not all(body[i].seen for i in (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP)):
        return None
    # Points at (or past) the frame edge are guesses for parts out of view (standing right at the camera):
    # judging posture from them made a close-up read as "lying".
    if any(not (EDGE < body[i].x < 1 - EDGE and EDGE < body[i].y < 1 - EDGE) for i in (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP)):
        return None
    shoulders, hips = _mid(body[L_SHOULDER], body[R_SHOULDER]), _mid(body[L_HIP], body[R_HIP])
    length = math.hypot(shoulders.x - hips.x, shoulders.y - hips.y)
    return (shoulders, hips, length) if length > 0.02 else None


def in_box(p: Point, box: list[float], pad: float = 0.0) -> bool:
    return box[0] - pad <= p.x <= box[2] + pad and box[1] - pad <= p.y <= box[3] + pad


def _is(label: str, words: set[str]) -> bool:
    return bool(set(label.lower().split()) & words)


def seat_under(body: list[Point], objects: list[dict]) -> str:
    """The seat whose box holds the hips, if any."""
    t = torso(body)
    if not t:
        return ""
    hips = t[1]
    for o in objects:
        if _is(o.get("label", ""), SEATS) and in_box(hips, o["box"], 0.02):
            return o["label"]
    return ""


def _lying_is_real(body: list[Point], shoulders: Point, hips: Point) -> bool:
    """A flat torso is only believed with confident torso points and the head out past the shoulders
    (hips → shoulders → head in a line). Close-ups make MediaPipe invent a tilted torso; this rejects it."""
    if any(body[i].v < CONFIDENT for i in (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP)) or not body[NOSE].seen:
        return False
    ax, ay = shoulders.x - hips.x, shoulders.y - hips.y
    hx, hy = body[NOSE].x - shoulders.x, body[NOSE].y - shoulders.y
    return ax * hx + ay * hy > 0


def posture(body: list[Point], objects: list[dict] | None = None) -> str:
    """'standing' | 'sitting' | 'lying' | 'unknown' from one body's keypoints."""
    t = torso(body)
    if not t:
        return "unknown"
    shoulders, hips, length = t
    # angle of the torso from vertical (0 = upright, 90 = flat)
    angle = math.degrees(math.atan2(abs(shoulders.x - hips.x), abs(hips.y - shoulders.y)))
    if angle >= LYING_ANGLE:
        return "lying" if _lying_is_real(body, shoulders, hips) else "unknown"
    if objects and seat_under(body, objects):
        return "sitting"
    knees = [body[i] for i in (L_KNEE, R_KNEE) if body[i].seen]
    if knees:
        drop = sum(k.y for k in knees) / len(knees) - hips.y
        return "sitting" if drop < SITTING_THIGH * length else "standing"
    # Desk camera: hips at the bottom edge with the shoulders low in the frame means sitting at the desk.
    # Standing close to the camera also puts the hips at the bottom, but the shoulders are near the top.
    return "sitting" if hips.y > 0.85 and shoulders.y > 0.45 else "unknown"


def motion(prev: list[Point] | None, cur: list[Point]) -> float | None:
    """Mean movement of keypoints seen in both samples, in torso lengths."""
    if not prev:
        return None
    t = torso(cur)
    scale = t[2] if t else 0.25
    moved = [math.hypot(a.x - b.x, a.y - b.y) for a, b in zip(prev, cur) if a.seen and b.seen]
    return (sum(moved) / len(moved)) / scale if moved else None


def touching(body: list[Point], objects: list[dict]) -> str:
    """The smallest non-person, non-seat object a visible hand is in."""
    best, best_area = "", math.inf
    for i in HANDS:
        hand = body[i]
        if not hand.seen:
            continue
        for o in objects:
            label = o.get("label", "")
            if not label or _is(label, PEOPLE) or _is(label, SEATS):
                continue
            box = o["box"]
            if in_box(hand, box, 0.03):
                area = (box[2] - box[0]) * (box[3] - box[1])
                if area < best_area:
                    best, best_area = label, area
    return best


# ── Tracker (stateful) ───────────────────────────────────────────────────────

@dataclass
class _State:
    posture_votes: list[str] = field(default_factory=list)
    state: str = "away"
    state_since: datetime | None = None
    last_body: list[Point] | None = None
    last_seen: datetime | None = None
    still_since: datetime | None = None
    stirs: int = 0
    sleep_log_id: int | None = None
    sleep_since: datetime | None = None
    sit_nudged: bool = False
    touch_label: str = ""
    unclear: int = 0
    touch_count: int = 0
    touched_at: dict[str, datetime] = field(default_factory=dict)
    seat: str = ""
    objects: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)   # recent events with times, for awareness rules
    dark: bool = False
    last_sample: datetime | None = None   # any sample, body or not: the camera page is running
    on_bed_at: datetime | None = None      # last time the body was on the bed
    left_by_edge: bool = False             # the last sighting was at the frame's edge (walking out of view)
    bed_still_since: datetime | None = None
    bed_stirs: int = 0
    sleep_from: datetime | None = None     # when sleep began, if not the body's own still_since
    bed_recent: list = field(default_factory=list)   # [(at, value)] bed motion over the last BED_BURST_WINDOW


class BodyTracker:
    def __init__(self, path: Path = _PATH, sleep_store=None, heat_path: Path | None = None):
        self.path = path
        self.s = _State()
        self._lock = threading.Lock()
        self.sleep_store = sleep_store or _SleepLogStore()
        self.heat_path = heat_path or (_HEAT_PATH if path == _PATH else path.with_name("heatmap.json"))
        self.heat = self._load_heat()
        self._heat_saved: datetime | None = None

    # objects from the latest vision detection (POST /api/vision/detect)
    def set_objects(self, objects: list[dict]) -> None:
        with self._lock:
            self.s.objects = [o for o in objects if isinstance(o.get("box"), list) and len(o["box"]) == 4]

    def update(self, landmarks: list | None, at: datetime | None = None, dark: bool = False,
               bed_motion: float | None = None) -> dict:
        """One sample from the camera page. Returns the current state and any new events.
        `bed_motion`: share of the bed's box that changed since the page's last look (None: no bed in view)."""
        at = at or datetime.now(timezone.utc)
        with self._lock:
            s = self.s
            if s.last_sample and s.state_since and at - s.last_sample > CAMERA_GAP and s.state != "sleeping":
                # The camera page was closed: the timeline doesn't know what happened in between, so the
                # last state ends when the camera stopped, not when it came back (a 2-hour "in bed" at the desk).
                self._record(s.state, s.state_since, max(s.last_sample, s.state_since))
                s.state_since = at
            s.last_sample = at
            self._bed_motion(bed_motion, at)
            events: list[dict] = []
            body = parse(landmarks) if landmarks else None
            if body and not torso(body) and not any(p.seen for p in body):
                body = None

            if body:
                s.last_seen = at
                self._where_seen(body, at)
                moved = motion(s.last_body, body)
                prev_body, s.last_body = s.last_body, body
                s.posture_votes = (s.posture_votes + [posture(body, s.objects)])[-POSTURE_WINDOW:]
                known = [p for p in s.posture_votes if p != "unknown"]
                current = max(set(known), key=known.count) if known else "unknown"
                s.unclear = s.unclear + 1 if s.posture_votes[-1] == "unknown" else 0
                if s.unclear >= UNCLEAR_SAMPLES:
                    current = "unknown"      # recent clear postures are stale now
                s.still_since = (s.still_since or at) if (moved is not None and moved < STILL) else None
                s.stirs = s.stirs + 1 if (moved is not None and moved > STIR) else 0
                self._add_heat(body, prev_body)
                self._interactions(body, at, events)
            else:
                current = "unknown"
                s.still_since = s.still_since if s.state == "sleeping" else None

            new_state = self._next_state(current, body is not None, at, dark)
            if new_state != s.state:
                events.append(self._transition(new_state, at))
            if s.state == "sitting" and not s.sit_nudged and s.state_since and at - s.state_since >= SIT_NUDGE_AFTER:
                s.sit_nudged = True
                events.append({"kind": "sit_long", "minutes": round((at - s.state_since).total_seconds() / 60)})
            s.dark = dark
            if not self._heat_saved or at - self._heat_saved >= HEAT_SAVE_EVERY:
                self._save_heat(at)
            for event in events:
                s.history.append({**event, "at": at.isoformat()})
            s.history = s.history[-50:]
            return {
                "state": s.state,
                "since": s.state_since.isoformat() if s.state_since else None,
                "still_seconds": round((at - s.still_since).total_seconds()) if s.still_since else 0,
                "seat": s.seat,
                "events": events,
            }

    def _where_seen(self, body: list[Point], at: datetime) -> None:
        """Remember whether this sighting is on the bed, or at the edge of the frame."""
        s = self.s
        t = torso(body)
        spots = [p for p in ((t[0], t[1]) if t else ()) if p.seen] or [p for p in body if p.seen]
        beds = [o["box"] for o in s.objects if _is(o.get("label", ""), BEDS)]
        if any(in_box(p, box, 0.02) for p in spots for box in beds):
            s.on_bed_at = at
        xs = [p.x for p in spots]
        s.left_by_edge = bool(xs) and (min(xs) < EDGE_EXIT or max(xs) > 1 - EDGE_EXIT)

    def _bed_motion(self, value: float | None, at: datetime) -> None:
        s = self.s
        if value is None:
            s.bed_still_since, s.bed_stirs = None, 0
            return
        s.bed_still_since = (s.bed_still_since or at) if value < BED_STILL else None
        s.bed_stirs = s.bed_stirs + 1 if value > BED_STIR else 0
        s.bed_recent = [(t, v) for t, v in s.bed_recent if at - t <= BED_BURST_WINDOW] + [(at, value)]

    def _moved_in_bed(self) -> bool:
        """A burst of movement in the bed: turning over under a blanket is a few seconds of small changes,
        maybe one big one (measured: 0.02, 0.02, 0.04, 0.22 over 8 s)."""
        recent = [v for _, v in self.s.bed_recent]
        return any(v > BED_BURST for v in recent) or sum(1 for v in recent if v > BED_STILL) >= BED_BURST_LOOKS

    def _went_to_bed(self) -> bool:
        s = self.s
        if s.on_bed_at and s.last_seen and s.last_seen - s.on_bed_at <= ON_BED_RECENT and not s.left_by_edge:
            return True
        # No bed box known (the detector often never finds the bed): lying down and then vanishing from view
        # without walking off the edge is pulling a blanket over, not leaving. "away" here was wrong.
        has_bed = any(_is(o.get("label", ""), BEDS) for o in s.objects)
        return not has_bed and s.state == "lying" and not s.left_by_edge

    def _next_state(self, current: str, visible: bool, at: datetime, dark: bool) -> str:
        s = self.s
        if s.state == "sleeping":
            # Under a blanket or with the lights off the body often isn't visible: still asleep.
            woke = current in ("sitting", "standing") or s.stirs >= WAKE_STIRS or s.bed_stirs >= WAKE_STIRS
            if not woke:
                return "sleeping"
            return current if current != "unknown" else ("lying" if visible else "in_bed")
        if not visible:
            # Nobody visible but the bed keeps moving: someone is in it (got in while the camera was off or
            # before it knew where the bed was).
            moving_in_bed = s.state == "away" and self._moved_in_bed()
            if s.state == "in_bed" or moving_in_bed or (s.state != "away" and self._went_to_bed()):
                # In bed, out of sight: asleep after SLEEP_AFTER of a still bed, from when it went still.
                if s.bed_still_since and at - s.bed_still_since >= SLEEP_AFTER:
                    s.sleep_from = s.bed_still_since
                    return "sleeping"
                return "in_bed"
            if s.last_seen and at - s.last_seen < AWAY_AFTER:
                return s.state
            return "away"
        if current == "lying" and s.still_since and at - s.still_since >= SLEEP_AFTER:
            return "sleeping"
        if current != "unknown":
            return current
        if s.state == "away" or s.unclear >= UNCLEAR_SAMPLES:
            return "present"
        return s.state

    def _transition(self, new_state: str, at: datetime) -> dict:
        s = self.s
        old, since = s.state, s.state_since
        if old == "sleeping" and s.sleep_log_id is not None:
            self.sleep_store.end(s.sleep_log_id, at)
            s.sleep_log_id = None
        if new_state == "sleeping":
            # asleep since the user went still, not since the threshold passed
            start = s.sleep_from or s.still_since or at
            s.sleep_from = None
            s.sleep_log_id = self.sleep_store.start(start)
            s.sleep_since = start
            at_effective = start
        else:
            at_effective = at
        self._record(old, since, at_effective)
        s.state, s.state_since = new_state, at_effective
        if new_state != "sitting":
            s.sit_nudged = False
            s.seat = ""
        event = {"kind": "state", "from": old, "to": new_state, "seat": s.seat,
                 "prev_seconds": round((at - since).total_seconds()) if since else None}
        if old == "sleeping" and s.sleep_since:
            event["slept_minutes"] = round((at - s.sleep_since).total_seconds() / 60)
            s.sleep_since = None
        return event

    # ── Thermal map: where the user spends time, and where they move ──
    def _load_heat(self) -> dict:
        empty = {"presence": [[0.0] * HEAT_W for _ in range(HEAT_H)], "motion": [[0.0] * HEAT_W for _ in range(HEAT_H)], "samples": 0}
        try:
            data = json.loads(self.heat_path.read_text(encoding="utf-8"))
            if len(data.get("presence", [])) == HEAT_H and len(data["presence"][0]) == HEAT_W:
                return data
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass
        return empty

    @staticmethod
    def _cell(p: Point) -> tuple[int, int] | None:
        if not (0 <= p.x < 1 and 0 <= p.y < 1):
            return None
        return int(p.y * HEAT_H), int(p.x * HEAT_W)

    def _add_heat(self, body: list[Point], prev: list[Point] | None) -> None:
        h = self.heat
        t = torso(body)
        center = Point((t[0].x + t[1].x) / 2, (t[0].y + t[1].y) / 2) if t else (body[NOSE] if body[NOSE].seen else None)
        cell = self._cell(center) if center else None
        if cell:
            h["presence"][cell[0]][cell[1]] += 1
        if prev:
            for a, b in zip(prev, body):
                if a.seen and b.seen:
                    d = math.hypot(a.x - b.x, a.y - b.y)
                    c = self._cell(b)
                    if c and d > 0.01:
                        h["motion"][c[0]][c[1]] += min(d * 20, 1.0)
        h["samples"] = h.get("samples", 0) + 1

    def _save_heat(self, at: datetime) -> None:
        for key in ("presence", "motion"):
            self.heat[key] = [[round(v * HEAT_DECAY, 3) for v in row] for row in self.heat[key]]
        try:
            tmp = self.heat_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.heat), encoding="utf-8")
            tmp.replace(self.heat_path)
        except OSError as e:
            logger.warning("Couldn't save the thermal map: %s", e)
        self._heat_saved = at

    def camera_moved(self, kind: str, dx: float = 0.0, dy: float = 0.0, at: datetime | None = None) -> None:
        """The heat grid is in picture coordinates: move it with a pan, start over when the view is new."""
        with self._lock:
            sx, sy = round(dx * HEAT_W), round(dy * HEAT_H)
            for key in ("presence", "motion"):
                old = self.heat[key]
                new = [[0.0] * HEAT_W for _ in range(HEAT_H)]
                if kind == "shift":
                    for y in range(HEAT_H):
                        for x in range(HEAT_W):
                            ny, nx = y + sy, x + sx
                            if 0 <= ny < HEAT_H and 0 <= nx < HEAT_W:
                                new[ny][nx] = old[y][x]
                self.heat[key] = new
            self._heat_saved = None          # save on the next sample

    def heatmap(self) -> dict:
        with self._lock:
            return {"width": HEAT_W, "height": HEAT_H, "samples": self.heat.get("samples", 0),
                    "presence": [row[:] for row in self.heat["presence"]], "motion": [row[:] for row in self.heat["motion"]]}

    def sleep_status(self, now: datetime | None = None) -> tuple[str, datetime | None, bool]:
        """(state, asleep since, whether the camera is watching right now) for the sleep timers."""
        now = now or datetime.now(timezone.utc)
        with self._lock:
            s = self.s
            watching = bool(s.last_sample) and now - s.last_sample <= timedelta(minutes=2)
            return s.state, s.sleep_since, watching

    def snapshot(self) -> dict:
        """Current state and recent events, for the awareness rules."""
        with self._lock:
            s = self.s
            return {"state": s.state, "since": s.state_since.isoformat() if s.state_since else None,
                    "last_sample": s.last_sample.isoformat() if s.last_sample else None,
                    "seat": s.seat, "dark": s.dark, "history": list(s.history)}

    def _interactions(self, body: list[Point], at: datetime, events: list[dict]) -> None:
        s = self.s
        label = touching(body, s.objects)
        if label and label == s.touch_label:
            s.touch_count += 1
        else:
            s.touch_label, s.touch_count = label, 1 if label else 0
        if label and s.touch_count == TOUCH_SAMPLES and at - s.touched_at.get(label, datetime.min.replace(tzinfo=timezone.utc)) > TOUCH_REPEAT:
            s.touched_at[label] = at
            events.append({"kind": "touch", "label": label})
        seat = seat_under(body, s.objects)
        if seat and seat != s.seat and s.posture_votes[-1:] == ["sitting"]:
            s.seat = seat
            events.append({"kind": "sit", "label": seat})

    # ── Timeline ──
    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _record(self, state: str, start: datetime | None, end: datetime) -> None:
        if not start or end <= start or state not in STATES:
            return
        segments = self._load()
        cutoff = (end - timedelta(days=TIMELINE_DAYS)).isoformat()
        segments = [x for x in segments if x["end"] >= cutoff]
        segments.append({"state": state, "start": start.isoformat(), "end": end.isoformat()})
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(segments), encoding="utf-8")
        tmp.replace(self.path)

    def summary(self, now: datetime | None = None, day_start: datetime | None = None) -> dict:
        """Totals per state since day_start (default: the last 24 hours), including the open segment."""
        now = now or datetime.now(timezone.utc)
        day_start = day_start or now - timedelta(hours=24)
        with self._lock:
            segments = self._load()
            if self.s.state_since:
                segments.append({"state": self.s.state, "start": self.s.state_since.isoformat(), "end": now.isoformat()})
            state = self.s.state
            since = self.s.state_since
        totals = {k: 0.0 for k in STATES}
        sleeps = []
        for seg in segments:
            start, end = datetime.fromisoformat(seg["start"]), datetime.fromisoformat(seg["end"])
            if seg["state"] == "sleeping":
                sleeps.append({"start": seg["start"], "end": seg["end"],
                               "minutes": round((end - start).total_seconds() / 60)})
            overlap = (min(end, now) - max(start, day_start)).total_seconds()
            if overlap > 0:
                totals[seg["state"]] += overlap / 60
        return {
            "state": state,
            "since": since.isoformat() if since else None,
            "minutes": {k: round(v) for k, v in totals.items()},
            "last_sleep": sleeps[-1] if sleeps else None,
        }


class _SleepLogStore:
    """Camera-detected sleep goes into the same SleepLog table as away/bedtime mode."""

    def start(self, at: datetime) -> int | None:
        try:
            from server.models.database import SessionLocal, SleepLog

            db = SessionLocal()
            try:
                log = SleepLog(sleep_start=at, label="camera")
                db.add(log)
                db.commit()
                db.refresh(log)
                return log.id
            finally:
                db.close()
        except Exception as e:
            logger.warning("Couldn't start a sleep log: %s", e)
            return None

    def end(self, log_id: int, at: datetime) -> None:
        try:
            from server.models.database import SessionLocal, SleepLog

            db = SessionLocal()
            try:
                log = db.query(SleepLog).filter_by(id=log_id).first()
                if log and not log.sleep_end:
                    start = log.sleep_start if log.sleep_start.tzinfo else log.sleep_start.replace(tzinfo=timezone.utc)
                    log.sleep_end = at
                    log.duration_minutes = (at - start).total_seconds() / 60
                    db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.warning("Couldn't end a sleep log: %s", e)


tracker = BodyTracker()

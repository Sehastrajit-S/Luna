"""Surroundings memory for the Visual intelligence app.

What the room camera has seen. Every thing is its own entry (an id, the names it has been called, where it
was in the frame, when it was first and last seen), so two mugs are two entries and renaming one never
touches the other. When a thing turns up somewhere else it is recorded as moved. The camera page also
reports what the user did with things, from body keypoints ("touched the jacket", "sat on the chair").

Getting in: a newly detected thing starts on probation and only joins the memory once it has been seen in
PROBATION_ROUNDS detection rounds over at least PROBATION_SPAN, with most of those rounds agreeing on its
name. Vague names ("object", "text", "white thing") and people never get in.

Staying in: each thing is re-checked at its spot (verification, below) and forgotten once it has clearly
gone. Things whose spot isn't in the current view (the camera moved) are never checked or removed.

Places are described in words relative to the camera view and the nearest other thing, since the camera
has no map of the room. Stored as JSON in the data directory; things not seen for FORGET_DAYS and old
events are dropped.
"""
from __future__ import annotations

import json
import shutil
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.config import DATA_DIR
from server.services.perception.object_names import PEOPLE, canonical, compatible, is_generic, is_person, is_vague

_PATH = DATA_DIR / "scene_memory.json"
FORMAT = 2
FORGET_DAYS = 14
MAX_OBJECTS = 300
MAX_EVENTS = 500
MAX_NAME_VOTES = 40
MOVED = 0.18          # center shift (fraction of the frame) that counts as "moved"…
MOVED_IOU = 0.2      # …and the old and new boxes barely overlap (big things jitter when someone stands in front)
SAME_SPOT = 0.15     # a same-named detection this close (center distance) is the same thing
SAME_BOX = 0.3       # …or boxes overlapping this much
GENERIC_SPOT = 0.5   # a generic name ("device") at a known thing's spot is that thing
CAMERA_MOVED = 0.5   # this share (or more) of things "moving" together in one round means the camera moved
# Probation: seen in this many rounds, over at least this long, with this share of rounds agreeing on the name.
PROBATION_ROUNDS = 3
PROBATION_SPAN = timedelta(seconds=60)
PROBATION_AGREE = 0.6
PROBATION_DROP = timedelta(minutes=10)   # a candidate not seen for this long is dropped
MAX_CANDIDATES = 100
# Where a thing is relative to the camera ("view"): None = placed in the current view; "out" = the camera turned
# away and its spot is outside the frame; "unplaced" = the camera was pointed somewhere new and its spot in this view
# is unknown. Things that aren't placed are never checked or removed; a detection places them again.
VIEW_OUT, VIEW_UNPLACED = "out", "unplaced"
INTERACTIONS = ("touch", "pick_up", "sit", "stand_up")
# Verification: the camera re-checks each remembered thing at its spot (a crop of the live frame, yes/no from the
# vision model). Removed after GONE_AFTER "no"s in a row over at least GONE_SPAN; never for being covered.
VERIFY_EVERY = timedelta(minutes=10)   # don't re-check the same thing more often than this
GONE_AFTER = 3                         # "no"s in a row before it's removed…
GONE_SPAN = timedelta(minutes=20)      # …spread over at least this long (not one bad moment)
HIDDEN_RETRY = timedelta(minutes=2)    # covered when checked: look again soon
COVERED = 0.3                          # this share of a box inside someone's body/arms/hands = covered
COVERING = {"hand", "hands", "arm", "arms", "finger", "fingers", "head", "hair", "shoulder", "body", "shirt",
            "t-shirt", "tank top", "headphones", "headset", "sleeve", "skin", "elbow", "torso", "blur", "blurry"}
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _key(label: str) -> str:
    """The comparable form of a name (see object_names.canonical)."""
    return canonical(label)


def _center(box: list[float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _dist(a: list[float], b: list[float]) -> float:
    (ax, ay), (bx, by) = _center(a), _center(b)
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def _iou(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


# ── Storage ──────────────────────────────────────────────────────────────────

def _empty() -> dict:
    return {"format": FORMAT, "next_id": 1, "objects": {}, "candidates": {}, "events": []}


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("objects"), dict) or not isinstance(data.get("events"), list):
        return _empty()
    if data.get("format") != FORMAT:
        data = _migrate(data, path)
    data.setdefault("candidates", {})
    data.setdefault("next_id", 1)
    return data


def _save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def _new_id(data: dict) -> str:
    n = data["next_id"]
    data["next_id"] = n + 1
    return f"t{n}"


def _migrate(old: dict, path: Path, now: datetime | None = None) -> dict:
    """Format 1 (one entry per name) → format 2 (one entry per thing). The old file is backed up first.
    Cleans up on the way: names normalized and synonyms merged, people and vague names dropped, and
    things seen only once more than a day ago dropped (likely one-frame mistakes)."""
    now = now or _now()
    backup = path.with_name(path.stem + ".v1.bak.json")
    if path.exists() and not backup.exists():
        shutil.copyfile(path, backup)
    data = _empty()
    stale = (now - timedelta(days=1)).isoformat()
    for o in sorted(old["objects"].values(), key=lambda o: o.get("last_seen", ""), reverse=True):
        name = canonical(o.get("label", ""))
        box = o.get("box")
        if not name or is_vague(name) or not isinstance(box, list) or len(box) != 4:
            continue
        if o.get("seen", 0) <= 1 and o.get("last_seen", "") < stale:
            continue
        twin = next((e for e in data["objects"].values()
                     if (_key(e["label"]) == name and _dist(e["box"], box) < 0.2)
                     or (compatible(e["label"], name) and not is_generic(name) and _iou(e["box"], box) >= 0.5)), None)
        if twin:                                  # "glasses" and "eyeglasses" at one spot: one thing
            twin["seen"] += o.get("seen", 0)
            twin["names"][name] = twin["names"].get(name, 0) + max(1, o.get("seen", 0))
            twin["first_seen"] = min(twin["first_seen"], o.get("first_seen", twin["first_seen"]))
            continue
        entry = {k: v for k, v in o.items() if k in ("first_seen", "last_seen", "seen", "status", "verified_at",
                                                      "misses", "first_miss", "seen_as", "view")}
        oid = _new_id(data)
        entry.update(id=oid, label=name, box=box, names={name: max(1, o.get("seen", 1))})
        data["objects"][oid] = entry
    for e in old["events"]:
        if e.get("label"):
            e["label"] = canonical(e["label"]) or e["label"]
        if e.get("from_label"):
            e["from_label"] = canonical(e["from_label"]) or e["from_label"]
            if e["from_label"] == e["label"]:
                continue                          # "bottles" → "bottle" was only a spelling change
        data["events"].append(e)
    _save(path, data)
    return data


def _prune(data: dict, now: datetime) -> None:
    cutoff = (now - timedelta(days=FORGET_DAYS)).isoformat()
    objects = {k: v for k, v in data["objects"].items() if v["last_seen"] >= cutoff}
    if len(objects) > MAX_OBJECTS:
        objects = dict(sorted(objects.items(), key=lambda kv: kv[1]["last_seen"], reverse=True)[:MAX_OBJECTS])
    data["objects"] = objects
    drop = (now - PROBATION_DROP).isoformat()
    cands = {k: v for k, v in data["candidates"].items() if v["last_seen"] >= drop}
    if len(cands) > MAX_CANDIDATES:
        cands = dict(sorted(cands.items(), key=lambda kv: kv[1]["last_seen"], reverse=True)[:MAX_CANDIDATES])
    data["candidates"] = cands
    data["events"] = [e for e in data["events"] if e["at"] >= cutoff][-MAX_EVENTS:]


def _vote(entry: dict, name: str, weight: int = 1) -> None:
    """Count one more round calling it `name`; its label is the name most rounds agree on."""
    names = entry.setdefault("names", {})
    names[name] = names.get(name, 0) + weight
    if sum(names.values()) > MAX_NAME_VOTES:          # old votes fade so a correction can win
        for k in list(names):
            names[k] = names[k] * 0.8
    entry["label"] = max(names.items(), key=lambda kv: kv[1])[0]


# ── Places in words ──────────────────────────────────────────────────────────

def where(box: list[float], others: dict[str, dict] | None = None, skip: str = "") -> str:
    """A box's place in words: 'bottom left of the view, near the desk'."""
    cx, cy = _center(box)
    horizontal = "left" if cx < 0.36 else "right" if cx > 0.64 else "center"
    vertical = "top" if cy < 0.36 else "bottom" if cy > 0.64 else "middle"
    spot = "the center of the view" if (horizontal, vertical) == ("center", "middle") else \
        f"the {vertical} {horizontal} of the view".replace("middle center", "middle").replace("top center", "top") \
        .replace("bottom center", "bottom").replace("middle left", "left side").replace("middle right", "right side")
    near = ""
    if others:
        best, best_d = None, 0.35
        for key, obj in others.items():
            if key == skip or obj.get("view"):
                continue
            ox, oy = _center(obj["box"])
            d = ((ox - cx) ** 2 + (oy - cy) ** 2) ** 0.5
            if d < best_d:
                best, best_d = obj["label"], d
        if best:
            near = f", near the {best}"
    return spot + near


# ── Detection rounds ─────────────────────────────────────────────────────────

def _named(o: dict, name: str) -> bool:
    return _key(o["label"]) == name or name in o.get("names", {})


def _find_here(known: dict[str, dict], name: str, box: list[float], track, taken: set[str]) -> str | None:
    """Pass 1: the remembered thing this detection is, at its own spot (same live track, or same name right there)."""
    if track is not None:
        for oid, o in known.items():
            if o.get("track") == track and oid not in taken:
                return oid
    same = [(oid, o) for oid, o in known.items() if oid not in taken and _named(o, name)]
    if same:
        oid, o = min(same, key=lambda kv: _dist(kv[1]["box"], box))
        if _dist(o["box"], box) < SAME_SPOT or _iou(o["box"], box) >= SAME_BOX:
            return oid
    # A vague stand-in name ("device") right on a known thing's spot is that thing.
    if is_generic(name):
        for oid, o in known.items():
            if oid not in taken and not o.get("view") and _iou(o["box"], box) >= GENERIC_SPOT:
                return oid
    return None


def _find_elsewhere(known: dict[str, dict], name: str, box: list[float], taken: set[str],
                    live_tracks: set | None) -> tuple[str | None, bool]:
    """Pass 2: a same-named thing remembered somewhere else → (id, it_moved). Its spot was only a guess after the
    camera moved: just place it. If the live tracker still follows the old one at its spot, this is a second one."""
    same = [(oid, o) for oid, o in known.items() if oid not in taken and _named(o, name)]
    if not same:
        return None, False
    oid, o = min(same, key=lambda kv: _dist(kv[1]["box"], box))
    if o.get("view"):
        return oid, False
    if live_tracks and o.get("track") in live_tracks:
        return None, False
    return oid, True


def _candidate(data: dict, name: str, box: list[float], track, at: datetime) -> dict | None:
    """Count a round for a thing on probation; returns it when it has earned a place in memory."""
    stamp = at.isoformat()
    cands = data["candidates"]
    match = None
    if track is not None:
        match = next((c for c in cands.values() if c.get("track") == track), None)
    if match is None:
        match = next((c for c in cands.values() if _iou(c["box"], box) >= SAME_BOX
                      and any(compatible(name, n) for n in c["names"])), None)
    if match is None:
        cid = _new_id(data)
        match = cands[cid] = {"id": cid, "names": {}, "box": box, "first_seen": stamp, "last_seen": stamp,
                              "rounds": 0, "track": track}
    if match["last_seen"] != stamp or match["rounds"] == 0:
        match["rounds"] += 1
    match["names"][name] = match["names"].get(name, 0) + 1
    match.update(box=box, last_seen=stamp, track=track if track is not None else match.get("track"))
    top, votes = max(match["names"].items(), key=lambda kv: kv[1])
    span = at - datetime.fromisoformat(match["first_seen"])
    if (match["rounds"] >= PROBATION_ROUNDS and span >= PROBATION_SPAN
            and votes / sum(match["names"].values()) >= PROBATION_AGREE and not is_vague(top)):
        del cands[match["id"]]
        return {"id": match["id"], "label": top, "names": dict(match["names"]), "box": box,
                "first_seen": match["first_seen"], "last_seen": stamp, "seen": match["rounds"], "track": match.get("track")}
    return None


def observe(objects: list[dict], at: datetime | None = None, path: Path = _PATH,
            live_tracks: set | None = None) -> list[dict]:
    """Remember one detection round (each {"label", "box", "track"?}). Returns the 'moved' events it created.
    `live_tracks` = ids of every track the live tracker still holds (seen or briefly hidden)."""
    at = at or _now()
    stamp = at.isoformat()
    created: list[dict] = []
    shifts: list[tuple[float, float]] = []
    taken: set[str] = set()
    matched = 0
    with _lock:
        data = _load(path)
        known = data["objects"]
        dets = []
        for obj in objects:
            name, box = canonical(str(obj.get("label", "")).strip()), obj.get("box")
            if not name or not isinstance(box, list) or len(box) != 4:
                continue
            if is_person(name) or is_vague(name):
                continue   # people are tracked by face and presence; vague names aren't things to remember
            dets.append({"name": name, "box": box, "track": obj.get("track"), "id": None, "moved": False})
        # Things at their own spot claim their entries first, so a second mug can't steal the first one's.
        for d in dets:
            d["id"] = _find_here(known, d["name"], d["box"], d["track"], taken)
            if d["id"]:
                taken.add(d["id"])
        for d in dets:
            if d["id"] is None:
                d["id"], d["moved"] = _find_elsewhere(known, d["name"], d["box"], taken, live_tracks)
                if d["id"]:
                    taken.add(d["id"])
        for d in dets:
            name, box, track, oid, moved = d["name"], d["box"], d["track"], d["id"], d["moved"]
            if oid is None:
                promoted = _candidate(data, name, box, track, at)
                if promoted:
                    known[promoted["id"]] = promoted
                    taken.add(promoted["id"])
                continue
            entry = known[oid]
            matched += 1
            if not entry.get("view"):
                (ox, oy), (nx, ny) = _center(entry["box"]), _center(box)
                shifts.append((nx - ox, ny - oy))
                if moved or (((ox - nx) ** 2 + (oy - ny) ** 2) ** 0.5 >= MOVED and _iou(entry["box"], box) < MOVED_IOU):
                    created.append({"at": stamp, "kind": "moved", "label": entry["label"], "id": oid,
                                    "from": where(entry["box"], known, oid), "to": where(box, known, oid)})
            _vote(entry, name)
            entry.update(box=box, last_seen=stamp, seen=entry.get("seen", 0) + 1, misses=0, first_miss=None,
                         seen_as=None, view=None)
            if track is not None:
                entry["track"] = track
            if entry.get("status") in ("missing", "other"):
                entry["status"] = "here"
        # Most things shifting together means the camera moved, not the things: log no "moved" events, and
        # move everything not seen this round by the same amount (their spots moved in the picture too).
        if matched >= 2 and created and len(created) / matched >= CAMERA_MOVED:
            created = []
            dx = sorted(s[0] for s in shifts)[len(shifts) // 2]
            dy = sorted(s[1] for s in shifts)[len(shifts) // 2]
            _shift_all(known, dx, dy, skip=taken)
            data["events"].append({"at": stamp, "kind": "camera_moved", "label": "", "how": "panned"})
        data["events"].extend(created)
        _prune(data, at)
        _save(path, data)
    return created


def vocabulary(limit: int = 40, path: Path = _PATH) -> list[str]:
    """Names of the things remembered in the current view, most seen first: the detector is asked to reuse
    them, so the same thing keeps the same name from round to round."""
    with _lock:
        known = _load(path)["objects"]
    placed = [o for o in known.values() if not o.get("view")]
    names = Counter()
    for o in placed:
        names[o["label"]] += o.get("seen", 1)
    return [n for n, _ in names.most_common(limit)]


# ── The camera moved ─────────────────────────────────────────────────────────

def _shift_all(known: dict[str, dict], dx: float, dy: float, skip: set[str] = frozenset()) -> None:
    """The camera panned: every remembered spot moved by (dx, dy) in the picture."""
    for key, o in known.items():
        if key in skip or o.get("view") == VIEW_UNPLACED:
            continue
        b = o["box"]
        o["box"] = [round(b[0] + dx, 4), round(b[1] + dy, 4), round(b[2] + dx, 4), round(b[3] + dy, 4)]
        cx, cy = _center(o["box"])
        o["view"] = None if 0 <= cx <= 1 and 0 <= cy <= 1 else VIEW_OUT


def camera_moved(kind: str, dx: float = 0.0, dy: float = 0.0, at: datetime | None = None,
                 path: Path = _PATH) -> dict:
    """The camera itself moved (seen by the camera page comparing frames).
    kind "shift": it panned/tilted and the picture moved by (dx, dy) (share of the frame): move every spot with it.
    kind "changed": it's pointed somewhere new: no spot is known in this view until things are detected again."""
    if kind not in ("shift", "changed"):
        raise ValueError("kind must be shift or changed")
    at = at or _now()
    with _lock:
        data = _load(path)
        known = data["objects"]
        if kind == "shift":
            _shift_all(known, dx, dy)
        else:
            for o in known.values():
                o["view"] = VIEW_UNPLACED
        data["candidates"] = {}        # on probation at spots that no longer mean anything
        for o in known.values():
            o.pop("track", None)       # live tracks restart after a move
        event = {"at": at.isoformat(), "kind": "camera_moved", "label": "",
                 "how": "panned" if kind == "shift" else "pointed somewhere new"}
        data["events"].append(event)
        _prune(data, at)
        _save(path, data)
    return event


# ── What the user did with things ────────────────────────────────────────────

def _by_name(known: dict[str, dict], label: str, box: list[float] | None = None, current_only: bool = False) -> str | None:
    """The remembered thing called `label`: the one nearest `box`, else the one seen most recently.
    `current_only`: only its current name counts, not names it was called before."""
    name = canonical(label)
    same = [(oid, o) for oid, o in known.items()
            if _key(o["label"]) == name or (not current_only and name in o.get("names", {}))]
    if not same:
        return None
    if box:
        return min(same, key=lambda kv: _dist(kv[1]["box"], box))[0]
    return max(same, key=lambda kv: kv[1]["last_seen"])[0]


def interaction(kind: str, label: str, at: datetime | None = None, path: Path = _PATH) -> dict:
    """The user did something with an object (from body keypoints on the camera page)."""
    if kind not in INTERACTIONS:
        raise ValueError(f"kind must be one of {', '.join(INTERACTIONS)}")
    label = str(label).strip()[:40]
    if not label:
        raise ValueError("label is required")
    at = at or _now()
    event = {"at": at.isoformat(), "kind": kind, "label": canonical(label) or label}
    with _lock:
        data = _load(path)
        oid = _by_name(data["objects"], label)
        if oid:
            event["where"] = where(data["objects"][oid]["box"], data["objects"], oid)
            event["id"] = oid
        data["events"].append(event)
        _prune(data, at)
        _save(path, data)
    return event


# ── Verification: is each remembered thing really still at its spot? ────────

def _share_inside(box: list[float], cover: list[float]) -> float:
    """How much of `box` lies inside `cover` (0..1)."""
    ix = max(0.0, min(box[2], cover[2]) - max(box[0], cover[0]))
    iy = max(0.0, min(box[3], cover[3]) - max(box[1], cover[1]))
    area = (box[2] - box[0]) * (box[3] - box[1])
    return ix * iy / area if area > 0 else 0.0


def to_verify(now: datetime | None = None, skip: set[str] | None = None, limit: int = 1,
              path: Path = _PATH, blocked: list[list[float]] | None = None) -> list[dict]:
    """The remembered things most in need of a check: never checked first, then the longest since a check.
    `skip` = names the camera is tracking right now (already confirmed by detection).
    `blocked` = boxes someone is in (body, arms, hands): things there are covered, so they aren't checked now."""
    now = now or _now()
    skip = {canonical(s) for s in (skip or set())}
    with _lock:
        known = _load(path)["objects"]
    due = []
    for oid, o in known.items():
        if _key(o["label"]) in skip or o.get("view"):
            continue
        if any(_share_inside(o["box"], b) > COVERED for b in blocked or []):
            continue
        checked = o.get("verified_at")
        wait = HIDDEN_RETRY if o.get("hidden") else VERIFY_EVERY
        if checked and now - datetime.fromisoformat(checked) < wait:
            continue
        due.append((checked or "", o["last_seen"], {"id": oid, "label": o["label"], "box": o["box"]}))
    due.sort(key=lambda d: (d[0], d[1]))           # never checked ("") first, then oldest check
    return [d[2] for d in due[:limit]]


def record_verification(ref: str, verdict: str, seen_as: str = "", at: datetime | None = None,
                        path: Path = _PATH) -> dict | None:
    """Store one check of thing `ref` (its id, or a name). verdict: "yes" (it's there) | "no" (not there) |
    "hidden" (something is in front of it) | "unsure". Returns the event it made, if any.

    Only "no" counts against a thing, and a "no" whose crop shows a person or a hand is really "hidden".
    It's removed from memory after GONE_AFTER "no"s in a row spread over at least GONE_SPAN; any "yes" or a
    fresh detection starts the count again. Covering it with your hand or body never removes it."""
    at = at or _now()
    stamp = at.isoformat()
    seen_as = canonical(seen_as)
    if verdict == "no" and (set(seen_as.split()) | {seen_as}) & (PEOPLE | COVERING):
        verdict = "hidden"
    event = None
    with _lock:
        data = _load(path)
        known = data["objects"]
        oid = ref if ref in known else _by_name(known, ref)
        if oid is None:
            return None
        o = known[oid]
        if seen_as == _key(o["label"]) or verdict != "no" or is_vague(seen_as):
            seen_as = ""
        o["verified_at"] = stamp
        o["hidden"] = verdict == "hidden"
        if verdict == "yes":
            o.update(status="here", misses=0, first_miss=None, seen_as=None, last_seen=stamp, seen=o.get("seen", 0) + 1)
        elif verdict == "no":
            same_other = bool(seen_as) and canonical(o.get("seen_as") or "") == seen_as
            o["misses"] = o.get("misses", 0) + 1
            o["first_miss"] = o.get("first_miss") or stamp
            sure = o["misses"] >= GONE_AFTER and at - datetime.fromisoformat(o["first_miss"]) >= GONE_SPAN
            if sure and same_other:
                # Checked again and again, and it's clearly the same other thing every time: it was misnamed.
                event = _rename(data, oid, seen_as, at)
            elif sure:
                event = {"at": stamp, "kind": "missing", "label": o["label"], "id": oid,
                         "where": where(o["box"], known, oid)}
                del known[oid]                  # verified gone: forget it (a later detection adds it back)
            else:
                o["seen_as"] = seen_as or None
                o["status"] = "other" if seen_as else "missing"
        if event and event.get("kind") != "relabeled":
            data["events"].append(event)
        _prune(data, at)
        _save(path, data)
    return event


# ── Renaming ─────────────────────────────────────────────────────────────────

def _rename(data: dict, oid: str, new: str, at: datetime) -> dict:
    """Thing `oid` is really a `new`. If another remembered thing of that name sits at the same spot, they are one
    thing: merge them. Logs and returns the "relabeled" event; only this thing's past events are renamed."""
    known = data["objects"]
    o = known[oid]
    old = o["label"]
    twin = next((tid for tid, t in known.items() if tid != oid and _key(t["label"]) == new
                 and (_iou(t["box"], o["box"]) >= SAME_BOX or _dist(t["box"], o["box"]) < SAME_SPOT)), None)
    if twin:
        t = known[twin]
        t["seen"] = t.get("seen", 0) + o.get("seen", 0)
        t["first_seen"] = min(t["first_seen"], o["first_seen"])
        if o["last_seen"] > t["last_seen"]:
            t["box"], t["last_seen"] = o["box"], o["last_seen"]
        del known[oid]
        keep = twin
    else:
        o["names"] = {new: max(o.get("names", {}).values() or [1]) + 1, **{k: v for k, v in o.get("names", {}).items() if k != new}}
        o.update(label=new, status="here", misses=0, first_miss=None, seen_as=None, verified_at=at.isoformat())
        keep = oid
    for event in data["events"]:
        if event.get("id") == oid:
            event["label"], event["id"] = new, keep
    event = {"at": at.isoformat(), "kind": "relabeled", "label": new, "from_label": old, "id": keep}
    data["events"].append(event)
    return event


def relabel(old: str, new: str, at: datetime | None = None, path: Path = _PATH, box: list[float] | None = None) -> bool:
    """A live track's name was corrected by more detections ("hat" → "black bag"). Renames only the remembered
    thing at that spot (nearest `box`), never every thing that ever had the old name."""
    at = at or _now()
    old_key, new_key = canonical(old), canonical(new)
    if not old_key or not new_key or old_key == new_key or is_vague(new_key):
        return False
    with _lock:
        data = _load(path)
        known = data["objects"]
        oid = _by_name(known, old_key, box, current_only=True)
        if oid is None or (box is not None and _dist(known[oid]["box"], box) > SAME_SPOT * 2):
            return False
        _rename(data, oid, new_key, at)
        _prune(data, at)
        _save(path, data)
    return True


# ── Reading the memory ───────────────────────────────────────────────────────

def snapshot(path: Path = _PATH, now: datetime | None = None, events: int = 30) -> dict:
    """Everything remembered: things (most recent first) with places in words, and recent events."""
    now = now or _now()
    with _lock:
        data = _load(path)
    known = data["objects"]
    placed = {k: o for k, o in known.items() if not o.get("view")}
    objects = [
        {"id": k, "label": o["label"], "box": o["box"], "view": o.get("view"),
         "names": sorted(o.get("names", {}), key=lambda n: -o["names"][n]),
         "where": where(o["box"], placed, k) if not o.get("view")
         else "out of the camera's view right now" if o["view"] == VIEW_OUT
         else "somewhere in the room (the camera was moved since)",
         "first_seen": o["first_seen"], "last_seen": o["last_seen"], "seen": o.get("seen", 0),
         "status": o.get("status", "unverified"), "verified_at": o.get("verified_at"), "seen_as": o.get("seen_as"),
         "minutes_ago": round((now - datetime.fromisoformat(o["last_seen"])).total_seconds() / 60, 1)}
        for k, o in sorted(known.items(), key=lambda kv: kv[1]["last_seen"], reverse=True)
    ]
    recent = data["events"][-events:][::-1] if events > 0 else []
    return {"objects": objects, "events": recent, "on_probation": len(data["candidates"])}


def forget_all(path: Path = _PATH) -> None:
    with _lock:
        _save(path, _empty())

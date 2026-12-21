"""The room in 3D, built up as the camera turns: a map of every direction the camera has looked.

How it grows
  Each direction the camera looks becomes a *view* (keyframe): its photo, its depth (Depth Anything V2 small,
  server CPU, ~2 s), and its visual features (ORB). When a new frame comes in it's matched against the views
  already known. The camera stays put and turns, so a match gives a homography H = K·R·K⁻¹ and from it the exact
  rotation R between the two directions (not the page's rough "it panned" guess). Turned far enough (> NEW_VIEW_DEG)
  → a new view, placed by that rotation; about the same direction → the view is refreshed now and then.
Depth agreeing across views
  Depth from one photo is only relative. The features both views see are the same points in the room, at the same
  distance from the camera, so the new view's depth is scaled by the median ratio at those points.
Covering what wasn't seen
  When views are merged, the parts of a later view that an earlier view already covers are left out: each view
  adds only the new area it saw.
Objects
  What the room memory places in the current view is placed in the map with the view it was seen in.

No overlap with anything known (the camera was moved, or turned to a completely new part): the frame can't be
placed, and the map says so until the camera sees a known part again — or the map is started over.
Depth is relative (no metres): shapes and what's in front of what are right, absolute sizes are not.
"""
from __future__ import annotations

import io
import json
import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

MAP_DIR = DATA_DIR / "map3d"
GRID_W, GRID_H = 144, 81              # points per view (about 11.7k)
FEAT_W = 640                          # frames are matched at this width
FOV_DEG = 70.0                        # horizontal field of view assumed for the webcam
NEW_VIEW_DEG = 12.0                   # turned at least this much → a new view
SAME_VIEW_DEG = 5.0                   # within this → the same view (refreshed now and then)
REFRESH_AFTER = timedelta(minutes=10)
MIN_INLIERS = 30
MAX_VIEWS = 18
OBSERVE_EVERY = 5.0                   # seconds between frames looked at
FRAME_FRESH = timedelta(minutes=10)

_lock = threading.RLock()
_busy = threading.Lock()
_last: dict = {"frame": None, "at": None, "observed": 0.0}
_state: dict = {"status": "empty", "detail": "", "lost_since": None}
_cache: dict = {"key": None, "data": None}


# ── Camera model ─────────────────────────────────────────────────────────────

F_NORM = 0.5 / math.tan(math.radians(FOV_DEG / 2))     # focal length in image widths


def _rays(aspect: float):
    """Unit-depth ray for every grid cell, camera looking down -Z (Y up)."""
    import numpy as np

    us = (np.arange(GRID_W) + 0.5) / GRID_W
    vs = (np.arange(GRID_H) + 0.5) / GRID_H
    U, V = np.meshgrid(us, vs)
    return np.stack([(U - 0.5) / F_NORM, -(V - 0.5) * aspect / F_NORM, -np.ones_like(U)], axis=-1)


def _rotation_from_homography(H, w: int, h: int):
    """Rotation (OpenGL camera axes) taking points in the first view's camera to the second's, or None."""
    import numpy as np

    fx = F_NORM * w
    K = np.array([[fx, 0, w / 2], [0, fx, h / 2], [0, 0, 1]], dtype=np.float64)
    M = np.linalg.inv(K) @ H @ K
    det = np.linalg.det(M)
    if det <= 0:
        return None
    M = M / np.cbrt(det)
    U, _, Vt = np.linalg.svd(M)
    R = U @ Vt
    if np.linalg.det(R) < 0 or np.linalg.norm(M - R) > 0.35:     # not a turn of a fixed camera
        return None
    C = np.diag([1.0, -1.0, -1.0])                                  # OpenCV (y down, z forward) → OpenGL axes
    return C @ R @ C


def _angle_deg(R) -> float:
    import numpy as np

    return float(np.degrees(np.arccos(np.clip((np.trace(R) - 1) / 2, -1.0, 1.0))))


# ── Views on disk ────────────────────────────────────────────────────────────

def _index() -> dict:
    try:
        return json.loads((MAP_DIR / "map.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"views": [], "current": None, "next_id": 1}


def _save_index(index: dict) -> None:
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MAP_DIR / "map.tmp"
    tmp.write_text(json.dumps(index), encoding="utf-8")
    tmp.replace(MAP_DIR / "map.json")
    with _lock:
        _cache.update(key=None, data=None)


def _load_view(vid: int) -> dict:
    import numpy as np

    with np.load(MAP_DIR / f"view_{vid}.npz") as z:
        return {k: z[k] for k in z.files}


def reset() -> dict:
    """Start the map over (the camera was moved to a new spot)."""
    with _lock:
        for p in MAP_DIR.glob("view_*.npz"):
            p.unlink(missing_ok=True)
        _save_index({"views": [], "current": None, "next_id": 1})
        _state.update(status="empty", detail="Map cleared: it starts again from the next frame.", lost_since=None)
    return {"ok": True}


# ── Looking at a frame ───────────────────────────────────────────────────────

def _features(frame: bytes):
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    small = cv2.resize(img, (FEAT_W, max(1, round(h * FEAT_W / w))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    orb = cv2.ORB_create(nfeatures=1500, fastThreshold=12)
    kp, des = orb.detectAndCompute(gray, None)
    if des is None or len(kp) < MIN_INLIERS:
        return {"img": img, "small": small, "pts": np.zeros((0, 2), np.float32), "des": None}
    return {"img": img, "small": small, "pts": np.float32([k.pt for k in kp]), "des": des}


def _match(a_pts, a_des, b_pts, b_des):
    """Homography from view a to frame b and the inlier pairs, or None."""
    import cv2
    import numpy as np

    if a_des is None or b_des is None or len(a_des) < MIN_INLIERS or len(b_des) < MIN_INLIERS:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(a_des, b_des, k=2)
    good = [m for m, *rest in pairs if rest and m.distance < 0.78 * rest[0].distance]
    if len(good) < MIN_INLIERS:
        return None
    src = np.float32([a_pts[m.queryIdx] for m in good])
    dst = np.float32([b_pts[m.trainIdx] for m in good])
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
    if H is None or mask is None or int(mask.sum()) < MIN_INLIERS:
        return None
    keep = mask.ravel().astype(bool)
    return H, src[keep], dst[keep]


def _depth_grid(frame: bytes, aspect: float):
    """Relative distance along each grid ray (unscaled) and the colours, for one photo."""
    import numpy as np
    from PIL import Image, ImageOps

    from server.services.training.dataset_recorder import depth_map

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(frame))).convert("RGB")
    d = depth_map(frame).astype(np.float32)
    lo, hi = float(np.percentile(d, 1)), float(np.percentile(d, 99))
    near = np.clip((d - lo) / (hi - lo or 1.0), 0.0, 1.0)
    near = np.asarray(Image.fromarray(near).resize((GRID_W, GRID_H), Image.Resampling.BILINEAR), dtype=np.float32)
    rgb = np.asarray(img.resize((GRID_W, GRID_H), Image.Resampling.BILINEAR), dtype=np.uint8)
    return (1.0 / (0.28 + near)).astype(np.float32), rgb       # inverse depth → distance along -Z


def _scale_between(z_a, pts_a, scale_a: float, z_b, pts_b, small_w: int, small_h: int) -> float:
    """How much to scale view b's depth so the shared points sit as far from the camera as in view a."""
    import numpy as np

    def at(z, pts):
        gx = np.clip((pts[:, 0] / small_w * GRID_W).astype(int), 0, GRID_W - 1)
        gy = np.clip((pts[:, 1] / small_h * GRID_H).astype(int), 0, GRID_H - 1)
        u, v = (gx + 0.5) / GRID_W, (gy + 0.5) / GRID_H
        ray = np.sqrt(1 + ((u - 0.5) / F_NORM) ** 2 + ((v - 0.5) * (small_h / small_w) / F_NORM) ** 2)
        return z[gy, gx] * ray

    ratio = (at(z_a, pts_a) * scale_a) / np.maximum(at(z_b, pts_b), 1e-6)
    ratio = ratio[np.isfinite(ratio)]
    return float(np.clip(np.median(ratio), 0.2, 5.0)) if len(ratio) else scale_a


def _objects_now(z, scale: float, R, aspect: float) -> list[dict]:
    """What the room memory places in the current view, as boxes in the map."""
    import numpy as np

    from server.services.perception import scene_memory

    out = []
    for o in scene_memory.snapshot(events=0)["objects"]:
        if o.get("view") or o.get("status") == "missing":
            continue
        x1, y1, x2, y2 = o["box"]
        gx1, gy1 = int(x1 * GRID_W), int(y1 * GRID_H)
        gx2, gy2 = max(gx1 + 1, int(math.ceil(x2 * GRID_W))), max(gy1 + 1, int(math.ceil(y2 * GRID_H)))
        patch = z[gy1:gy2, gx1:gx2]
        dist = float(np.percentile(patch, 30)) * scale if patch.size else scale     # the thing, not the wall behind
        u, v = (x1 + x2) / 2, (y1 + y2) / 2
        cam = np.array([(u - 0.5) / F_NORM * dist, -(v - 0.5) * aspect / F_NORM * dist, -dist])
        out.append({"label": o["label"], "seen": o.get("seen", 0), "status": o.get("status", "unverified"),
                    "center": [round(float(c), 3) for c in R @ cam],
                    "size": [round((x2 - x1) / F_NORM * dist, 3), round((y2 - y1) * aspect / F_NORM * dist, 3), round(0.18 * dist, 3)]})
    return out


def _add_view(index: dict, frame: bytes, feat: dict, R, scale_from: tuple | None, now: datetime, replace: int | None = None) -> int:
    import numpy as np

    h, w = feat["img"].shape[:2]
    aspect = h / w
    z, rgb = _depth_grid(frame, aspect)
    scale = 1.0
    if scale_from:
        ref, ref_pts, new_pts = scale_from
        scale = _scale_between(ref["z"], ref_pts, float(ref["scale"]), z, new_pts, feat["small"].shape[1], feat["small"].shape[0])
    vid = replace or index["next_id"]
    if not replace:
        index["next_id"] = vid + 1
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(MAP_DIR / f"view_{vid}.npz", z=z, rgb=rgb, R=np.asarray(R, np.float64), scale=np.float64(scale),
                        pts=feat["pts"], des=feat["des"] if feat["des"] is not None else np.zeros((0, 32), np.uint8),
                        aspect=np.float64(aspect), small_w=np.int32(feat["small"].shape[1]), small_h=np.int32(feat["small"].shape[0]))
    meta = {"id": vid, "at": now.isoformat(), "aspect": aspect,
            "objects": _objects_now(z, scale, np.asarray(R), aspect)}
    index["views"] = [v for v in index["views"] if v["id"] != vid] + [meta]
    index["current"] = vid
    if len(index["views"]) > MAX_VIEWS:                       # forget the oldest (never the first: it anchors the map)
        drop = sorted(index["views"][1:], key=lambda v: v["at"])[0]
        index["views"] = [v for v in index["views"] if v["id"] != drop["id"]]
        (MAP_DIR / f"view_{drop['id']}.npz").unlink(missing_ok=True)
    _save_index(index)
    return vid


def observe(frame: bytes, now: datetime | None = None) -> str:
    """Place one frame in the map. Returns 'first' | 'new' | 'same' | 'refreshed' | 'lost' | 'busy' | 'unreadable'."""
    import numpy as np

    if not _busy.acquire(blocking=False):
        return "busy"
    try:
        now = now or datetime.now(timezone.utc)
        feat = _features(frame)
        if feat is None:
            return "unreadable"
        index = _index()
        if not index["views"]:
            _add_view(index, frame, feat, np.eye(3), None, now)
            _state.update(status="ok", detail="First view mapped.", lost_since=None)
            return "first"
        # Try the current view first, then the rest (most recent first)
        order = sorted(index["views"], key=lambda v: (v["id"] != index.get("current"), v["at"]), reverse=False)
        order = [order[0]] + sorted(order[1:], key=lambda v: v["at"], reverse=True)
        best = None
        for meta in order:
            view = _load_view(meta["id"])
            m = _match(view["pts"], view["des"] if len(view["des"]) else None, feat["pts"], feat["des"])
            if not m:
                continue
            R_rel = _rotation_from_homography(m[0], feat["small"].shape[1], feat["small"].shape[0])
            if R_rel is None:
                continue
            angle = _angle_deg(R_rel)
            if best is None or angle < best[1]:
                best = (meta, angle, R_rel, view, m)
            if angle < SAME_VIEW_DEG:
                break
        if best is None:
            _state["lost_since"] = _state.get("lost_since") or now.isoformat()
            _state.update(status="lost", detail="This view doesn't overlap anything mapped yet: turn the camera back "
                                                 "toward a part it knows, or start the map over.")
            return "lost"
        meta, angle, R_rel, view, (_, ref_pts, new_pts) = best
        R_world = view["R"] @ R_rel.T                       # world ← this frame's camera
        _state.update(status="ok", lost_since=None)
        if angle < SAME_VIEW_DEG:
            index["current"] = meta["id"]
            if now - datetime.fromisoformat(meta["at"]) > REFRESH_AFTER and angle < 3.0:
                _add_view(index, frame, feat, view["R"], ({"z": view["z"], "scale": view["scale"]}, ref_pts, new_pts), now,
                          replace=meta["id"])
                _state["detail"] = f"Refreshed view {meta['id']}."
                return "refreshed"
            _save_index(index)
            _state["detail"] = f"Looking at view {meta['id']}."
            return "same"
        if angle >= NEW_VIEW_DEG:
            vid = _add_view(index, frame, feat, R_world, ({"z": view["z"], "scale": view["scale"]}, ref_pts, new_pts), now)
            _state["detail"] = f"New view {vid}: turned {angle:.0f}° from view {meta['id']}."
            return "new"
        _state["detail"] = f"Turning ({angle:.0f}° from view {meta['id']})."
        return "same"
    except Exception as e:                       # mapping is an extra: never break the camera pipeline
        logger.warning("3D map: couldn't place a frame: %s", e)
        return "error"
    finally:
        _busy.release()


def remember_frame(data: bytes) -> bool:
    """The camera page's latest frame (POST /api/vision/detect). Returns True when it should be mapped now."""
    with _lock:
        _last.update(frame=data, at=datetime.now(timezone.utc))
        if time.time() - _last["observed"] >= OBSERVE_EVERY and not _busy.locked():
            _last["observed"] = time.time()
            return True
    return False


# ── The merged map ───────────────────────────────────────────────────────────

def build(force: bool = False) -> dict:
    """Every view merged: {points, colors, objects, views, status, detail} (or {error})."""
    import numpy as np

    if force:
        with _lock:
            frame = _last["frame"]
        if frame:
            observe(frame)
    index = _index()
    if not index["views"]:
        return {"error": "No map yet: open the camera view for a few seconds (it starts from the first frame)."}
    key = (json.dumps([(v["id"], v["at"]) for v in index["views"]]), index.get("current"))
    with _lock:
        if _cache["key"] == key and _cache["data"]:
            return {**_cache["data"], "status": _state["status"], "detail": _state["detail"]}

    pts_all, col_all, frusta, objects = [], [], [], []
    placed: list[tuple] = []                      # (R, aspect) of views already merged
    for meta in sorted(index["views"], key=lambda v: v["id"]):
        try:
            view = _load_view(meta["id"])
        except OSError:
            continue
        R, scale, aspect = view["R"], float(view["scale"]), float(view["aspect"])
        cam = _rays(aspect) * (view["z"] * scale)[..., None]
        world = cam.reshape(-1, 3) @ R.T
        keep = np.ones(len(world), bool)
        for R_e, aspect_e in placed:              # already covered by an earlier view → skip
            pe = world @ R_e                      # into that camera (R_e⁻¹ = R_eᵀ)
            front = pe[:, 2] < -1e-6
            u = 0.5 + pe[:, 0] / np.where(front, -pe[:, 2], 1) * F_NORM
            v = 0.5 - pe[:, 1] / np.where(front, -pe[:, 2], 1) * F_NORM / aspect_e
            keep &= ~(front & (u > 0.03) & (u < 0.97) & (v > 0.03) & (v < 0.97))
        placed.append((R, aspect))
        pts_all.append(world[keep])
        col_all.append(view["rgb"].reshape(-1, 3)[keep])
        corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        tip = [((cx * 0.5) / F_NORM * 0.35, -(cy * 0.5) * aspect / F_NORM * 0.35, -0.35) for cx, cy in corners]
        frusta.append({"id": meta["id"], "at": meta["at"], "current": meta["id"] == index.get("current"),
                       "corners": [[round(float(c), 3) for c in R @ np.array(t)] for t in tip],
                       "new_points": int(keep.sum())})
        for o in meta.get("objects") or []:
            same = next((x for x in objects if x["label"] == o["label"]
                         and math.dist(x["center"], o["center"]) < 0.5 * max(1.0, math.hypot(*o["center"]) * 0.3)), None)
            if same:
                same["seen"] = max(same["seen"], o["seen"])
            else:
                objects.append(dict(o))
    points = np.concatenate(pts_all) if pts_all else np.zeros((0, 3))
    colors = np.concatenate(col_all) if col_all else np.zeros((0, 3), np.uint8)
    newest = max(index["views"], key=lambda v: v["at"])
    data = {"source": f"{len(frusta)} camera view{'s' if len(frusta) != 1 else ''} stitched", "at": newest["at"],
            "points": [round(float(v), 3) for v in points.reshape(-1)], "colors": colors.reshape(-1).tolist(),
            "objects": sorted(objects, key=lambda o: -o["seen"]), "views": frusta, "elsewhere": []}
    with _lock:
        _cache.update(key=key, data=data)
    return {**data, "status": _state["status"], "detail": _state["detail"]}

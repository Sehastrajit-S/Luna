"""Visual Intelligence app: live object labels for camera frames."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from server.config import DATA_DIR, settings
from server.services.perception import presence, scene_memory
from server.services.activity.body_state import tracker as body_tracker
from server.services.perception.faces import FacesError, facebook
from server.services.access.audit_log import record_audit
from server.services.perception.object_tracks import tracker as object_tracker
from server.services.perception.vision_awareness import Nudge, Snapshot, awareness
from server.services.perception.vision_detect import VisionError, busy, detect, leads, looking, verify
from server.services.llm import targets as llm_targets

router = APIRouter(prefix="/api/vision", tags=["vision"])

# Live timings per pipeline step, for the Stats page.
_metrics: dict[str, dict] = {}


class _timed:
    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, *_):
        ms = (time.perf_counter() - self.t0) * 1000
        m = _metrics.setdefault(self.name, {"count": 0, "errors": 0, "avg_ms": 0.0})
        m["count"] += 1
        m["errors"] += 1 if exc_type else 0
        m["last_ms"] = round(ms, 1)
        m["avg_ms"] = round(m["avg_ms"] + (ms - m["avg_ms"]) / min(m["count"], 50), 1)
        m["last_at"] = datetime.now().astimezone().isoformat()
        return False

POSE_DIR = DATA_DIR / "models" / "pose"

MAX_FRAME_BYTES = 8 * 1024 * 1024
_STATUS = {"bad_image": 400, "not_configured": 503, "upstream": 502}


@router.post("/detect")
async def detect_objects(frame: UploadFile = File(...), camera: str = Form("", max_length=40), claim: bool = Form(False)):
    data = await frame.read(MAX_FRAME_BYTES + 1)
    if not data:
        return JSONResponse({"error": "No frame was sent.", "code": "bad_image"}, status_code=400)
    if len(data) > MAX_FRAME_BYTES:
        return JSONResponse({"error": "That frame is too large.", "code": "too_large"}, status_code=413)
    if not leads(camera, claim):
        return {"busy": True, "leading": False, "objects": [], "elapsed_ms": 0}
    from server.services.perception import scene3d

    if scene3d.remember_frame(data):          # at most every few seconds: grow the 3D map in the background
        asyncio.get_running_loop().run_in_executor(None, scene3d.observe, data)
    if busy():                # the page keeps the labels it has and asks again shortly
        return {"busy": True, "objects": object_tracker.current(), "elapsed_ms": 0}
    try:
        known = await asyncio.to_thread(scene_memory.vocabulary)
        with _timed("detect"), looking():
            result = await detect(data, known)
    except VisionError as e:
        return JSONResponse({"error": str(e), "code": e.kind}, status_code=_STATUS.get(e.kind, 500))
    # Stable tracks: one identity per thing, majority-vote names, no one-frame false positives,
    # and things the user is blocking are kept for a while (marked occluded).
    tracks = object_tracker.update(result["objects"])
    result["raw_objects"], result["objects"] = result["objects"], tracks
    # Only what's actually in view now goes to the surroundings memory; "moved" events go back to the page.
    for track in tracks:      # names corrected by more detections: fix the remembered thing at that spot too
        for wrong in track.pop("corrected_from", []):
            await asyncio.to_thread(scene_memory.relabel, wrong, track["label"], None, box=track["box"])
    visible = [{"label": o["label"], "box": o["box"], "track": o["id"]} for o in tracks if not o["occluded"]]
    # Every track the tracker still holds (seen, or briefly hidden behind someone): a thing the tracker still
    # follows at its spot hasn't moved, so a same-named thing elsewhere is a second one.
    live = {o["id"] for o in tracks}
    result["moved"] = await asyncio.to_thread(scene_memory.observe, visible, None, live_tracks=live)
    body_tracker.set_objects(tracks)   # occluded ones too: a hand covering the keys is still touching them
    return result


# ── Training-data recording (server/services/training/dataset_recorder.py) ─────────────

class DatasetStart(BaseModel):
    minutes: int = Field(60, ge=1, le=240)


@router.post("/dataset/start")
async def dataset_start(body: DatasetStart):
    """Start recording training snapshots (the camera page sends one every ~10 s while this runs)."""
    from server.services.training import dataset_recorder

    result = await asyncio.to_thread(dataset_recorder.start, body.minutes)
    record_audit("vision.dataset_start", tool="vision", args={"minutes": body.minutes}, result=result.get("id", ""),
                 risk="low", status="ok")
    return result


@router.post("/dataset/stop")
async def dataset_stop():
    from server.services.training import dataset_recorder

    return await asyncio.to_thread(dataset_recorder.stop)


@router.get("/dataset")
async def dataset_status():
    from server.services.training import dataset_recorder

    return await asyncio.to_thread(dataset_recorder.status)


def _dataset_context() -> dict:
    """What the server knows at this moment, stored with each snapshot."""
    ctx: dict = {"presence": presence.status(), "body": {k: v for k, v in body_tracker.snapshot().items() if k != "history"},
                 "tracks": object_tracker.current(), "room_events": scene_memory.snapshot(events=5)["events"],
                 "local_time": datetime.now().astimezone().isoformat()}
    from server.services.training import dataset_recorder

    ctx["pc"] = dataset_recorder.pc_state()
    try:
        from server.plugins.spotify.client import spotify_service

        track = spotify_service.get_current()
        ctx["spotify"] = {k: track.get(k) for k in ("name", "artist", "is_playing")} if track else None
    except Exception as e:
        ctx["spotify"] = {"error": str(e)[:100]}
    return ctx


class PcReport(BaseModel):
    app: str = Field("", max_length=200)
    title: str = Field("", max_length=1000)
    idle_seconds: int = Field(0, ge=0)
    full_screen: bool = False                  # a game or film fills the screen
    call: bool = False
    call_reason: str = Field("", max_length=500)
    mic_apps: list[str] = Field(default_factory=list, max_length=20)
    remote: str = Field("", max_length=60)      # remote-desktop app driving the PC ("Chrome Remote Desktop"), or ""
    done: list[dict] = Field(default_factory=list, max_length=20)   # results of commands it ran ({id, ok, …})
    screens: list[dict] = Field(default_factory=list, max_length=8)  # connected screens: name, position, rect
    # What's playing, whichever window or screen it's in (Windows media sessions: app, status, title, artist).
    # None: the reporter can't read them, so the window in front is all there is.
    media: Optional[list[dict]] = Field(None, max_length=10)
    # Your Tailscale devices (name, os, online, self). None: the PC can't read them.
    devices: Optional[list[dict]] = Field(None, max_length=50)


@router.post("/pc")
async def pc_report(report: PcReport):
    """The PC's foreground app, window title and idle time, from scripts/pc_activity_reporter.py on the PC.
    The reply carries commands for it to run ("do"), e.g. moving the music to the bathroom speaker."""
    from server.services.away import plans as away_plans
    from server.services.training import dataset_recorder
    from server.services.activity import day_log
    from server.services.system_controls import pc_control

    from server.services.away import mode as away_mode

    state = report.model_dump(exclude={"done", "screens"})
    dataset_recorder.report_pc(state)
    pc_control.report(report.model_dump(include={"screens"}))
    # The user's phone is across town: whoever is using the PC isn't them (a sibling gaming on it). Kept in the
    # PC history as someone else's, and it doesn't start or end the user's activities.
    other = await asyncio.to_thread(lambda: away_mode.mode() == "out" and away_mode.phone_away())
    await asyncio.to_thread(day_log.pc_seen, {**state, "other": other})
    if not other:
        await asyncio.to_thread(_sync_activities, state)
    if report.done:
        pc_control.done(report.done)
        await asyncio.to_thread(away_plans.pc_done, report.done)
        record_audit("vision.pc_command", tool="pc_reporter", args={"done": report.done},
                     result="ok" if all(r.get("ok") for r in report.done) else "failed", risk="low",
                     status="ok" if all(r.get("ok") for r in report.done) else "error")
    await asyncio.to_thread(pc_control.auto_screens, state)
    return {"ok": True, "do": pc_control.take()}


def _sync_activities(state: dict) -> None:
    """What the PC shows ends (or starts) what Luna thinks you're doing: Netflix closed, the movie is over."""
    from server.models.database import SessionLocal
    from server.services.activity.activity_tracker import ActivityTracker, _room_state

    db = SessionLocal()
    try:
        room = _room_state(datetime.utcnow())
        present = room.get("present") if room.get("camera_on") else None     # None: no camera, can't tell
        for act in ActivityTracker(db).sync_pc(state, present=present):
            record_audit("activity.ended_by_pc", tool="pc_reporter", args={"activity_id": act.id, "title": act.title},
                         result="ok", risk="low", status="ok")
    except Exception as e:                     # a PC report must never fail because of this
        db.rollback()
        import logging
        logging.getLogger(__name__).warning("Activity sync from the PC failed: %s", e)
    finally:
        db.close()


class ScreenCommand(BaseModel):
    text: str = Field(..., max_length=300)


@router.get("/pc/screens")
async def pc_screens():
    """The PC's connected screens (name, position left/middle/right/main) and whether screens go off when you leave."""
    from server.services.system_controls import pc_control

    return {"screens": pc_control.screens, **pc_control.prefs()}


@router.post("/pc/command")
async def pc_command(body: ScreenCommand):
    """A screen command in words ("put Chrome on the left monitor", "turn off the screens"), done on the PC.
    Returns what Luna would say; 400 when the words aren't a screen command."""
    from server.services.system_controls import pc_control

    cmd = pc_control.parse(body.text)
    if not cmd:
        return JSONResponse({"error": "Not a screen command."}, status_code=400)
    return {"command": cmd, "said": await asyncio.to_thread(pc_control.run, cmd)}


@router.get("/day")
async def my_day(tz: str = "UTC", date: Optional[str] = None):
    """Your day in time slots (half hours, cut in `tz`, e.g. America/Denver): what you were doing in each."""
    from datetime import date as Date
    from zoneinfo import ZoneInfoNotFoundError

    from server.services.activity import day_log

    try:
        day = Date.fromisoformat(date) if date else None
        return await asyncio.to_thread(day_log.today, tz, day)
    except (ValueError, ZoneInfoNotFoundError):
        return JSONResponse({"error": "bad tz or date (tz like America/Denver, date like 2026-11-29)"}, status_code=400)


@router.get("/pc")
async def pc_now():
    """The PC's latest report (app, idle, on a call), or {"reporting": false} when the reporter isn't running."""
    from server.services.training import dataset_recorder

    state = dataset_recorder.pc_state()
    return {"reporting": True, **state} if state else {"reporting": False, "call": False}


@router.post("/dataset/snapshot")
async def dataset_snapshot(frame: UploadFile = File(...), meta: str = Form("{}"), audio: Optional[UploadFile] = File(None),
                           clip: Optional[UploadFile] = File(None)):
    """One training snapshot: a full-quality frame plus what the page tracked since the last one, and the sound
    since then when sound recording is on (the page never sends sound during a call)."""
    from server.services.training import dataset_recorder

    if not dataset_recorder.active():
        return JSONResponse({"error": "No recording session is running.", "code": "not_recording"}, status_code=409)
    data = await frame.read(MAX_FRAME_BYTES + 1)
    if not data or len(data) > MAX_FRAME_BYTES or len(meta) > dataset_recorder.MAX_META_BYTES:
        return JSONResponse({"error": "Send one frame and its notes.", "code": "bad_request"}, status_code=400)
    try:
        page = json.loads(meta)
    except ValueError:
        return JSONResponse({"error": "meta must be JSON.", "code": "bad_request"}, status_code=400)
    sound = await audio.read(MAX_FRAME_BYTES + 1) if audio is not None else None
    if sound and len(sound) > MAX_FRAME_BYTES:
        sound = None
    video = await clip.read(dataset_recorder.MAX_CLIP_BYTES + 1) if clip is not None else None
    if video and len(video) > dataset_recorder.MAX_CLIP_BYTES:
        video = None
    context = await asyncio.to_thread(_dataset_context)
    if (context.get("pc") or {}).get("call"):
        sound = None            # the PC says it's a call: never keep sound from a call, even if the page sent it
    saved = await asyncio.to_thread(dataset_recorder.save, data, page, context, sound or None, video or None)
    if not saved:
        return JSONResponse({"error": "The recording session just ended.", "code": "not_recording"}, status_code=409)
    boxes = [{"id": o.get("id"), "label": o.get("label"), "box": o.get("box")} for o in page.get("objects") or []]
    dataset_recorder.enrich(saved, data, boxes, audio=bool(sound))
    return {"n": saved["n"], **dataset_recorder.status()}


class CameraMoved(BaseModel):
    kind: Literal["shift", "changed"]
    dx: float = Field(0.0, ge=-1, le=1)
    dy: float = Field(0.0, ge=-1, le=1)


@router.post("/camera")
async def camera_moved(event: CameraMoved):
    """The camera itself moved: re-align the room memory, object tracks and thermal map with the new view."""
    result = await asyncio.to_thread(scene_memory.camera_moved, event.kind, event.dx, event.dy)
    object_tracker.camera_moved(event.kind, event.dx, event.dy)
    body_tracker.camera_moved(event.kind, event.dx, event.dy)
    return result


@router.post("/verify")
async def verify_memory(frame: UploadFile = File(...), skip: str = Form(""), blocked: str = Form("")):
    """Re-check the remembered thing most in need of it: is it really at its spot in this frame?
    `skip` = comma-separated labels the camera is tracking right now (already confirmed)."""
    data = await frame.read(MAX_FRAME_BYTES + 1)
    if not data or len(data) > MAX_FRAME_BYTES:
        return JSONResponse({"error": "Send one camera frame.", "code": "bad_image"}, status_code=400)
    # blocked = "x1,y1,x2,y2;x1,y1,x2,y2" — where people are (bodies, arms, hands): what's there is covered.
    areas = []
    for part in blocked.split(";"):
        try:
            box = [float(v) for v in part.split(",")]
        except ValueError:
            continue
        if len(box) == 4:
            areas.append(box)
    due = await asyncio.to_thread(scene_memory.to_verify, None, {s for s in skip.split(",") if s.strip()},
                                  blocked=areas)
    if not due:
        return {"checked": None}
    item = due[0]
    try:
        if busy():
            return {"checked": None}
        with _timed("verify"), looking():
            result = await verify(data, item["label"], item["box"])
    except VisionError as e:
        return JSONResponse({"error": str(e), "code": e.kind}, status_code=_STATUS.get(e.kind, 500))
    result["id"] = item["id"]
    result["event"] = await asyncio.to_thread(scene_memory.record_verification, item["id"], result["verdict"],
                                              result["is_actually"])
    return {"checked": result}


class PresenceEvent(BaseModel):
    event: Literal["arrive", "leave"]


@router.get("/scene3d")
async def scene_3d(fresh: bool = False):
    """The room in 3D for the Stats page: the latest frame lifted by depth, with remembered things placed in it."""
    from server.services.perception import scene3d

    with _timed("scene3d"):
        return await asyncio.to_thread(scene3d.build, fresh)


@router.post("/scene3d/reset")
async def scene_3d_reset():
    """Start the 3D map over (after moving the camera to a new spot)."""
    from server.services.perception import scene3d

    out = await asyncio.to_thread(scene3d.reset)
    record_audit("vision.map3d_reset", tool="vision", args={}, result="reset", risk="low", status="ok")
    return out


@router.post("/away/exit")
async def away_exit():
    """A click on the away clock: away mode ends; the clock shows the brief, then closes itself."""
    from server.services.away import mode as away_mode

    return await asyncio.to_thread(away_mode.clicked)


@router.post("/presence")
async def presence_event(body: PresenceEvent):
    """The camera page saw the user arrive or leave."""
    from server.services.away import plans as away_plans

    from server.services.away import mode as away_mode

    status = await asyncio.to_thread(presence.record, body.event)
    await asyncio.to_thread(away_plans.after_presence, body.event, status)
    await asyncio.to_thread(away_mode.after_presence, body.event == "arrive")
    return status


class AwayHeard(BaseModel):
    text: str = Field(..., max_length=500)


@router.post("/away")
async def away_heard(body: AwayHeard):
    """Something the camera page overheard (not said to Luna) that may be a trip: "gonna take a bath".
    Returns what Luna says back, or {"activity": null}."""
    from server.services.away import plans as away_plans

    heard = await asyncio.to_thread(away_plans.note, body.text)
    return heard or {"activity": None}


@router.get("/presence")
async def presence_status():
    """Is the user here, since when, and today's recent sessions."""
    return presence.status()


# ── Faces (server/services/perception/faces.py) ──────────────────────────────────────────

_FACE_STATUS = {"bad_image": 400, "not_configured": 503, "not_found": 404, "bad_name": 400}


def _face_error(e: FacesError) -> JSONResponse:
    return JSONResponse({"error": str(e), "code": e.kind}, status_code=_FACE_STATUS.get(e.kind, 500))


@router.post("/faces")
async def recognize_faces(frame: UploadFile = File(...)):
    """Faces in a camera frame, each matched to a known (or newly grouped) person."""
    data = await frame.read(MAX_FRAME_BYTES + 1)
    if not data:
        return JSONResponse({"error": "No frame was sent.", "code": "bad_image"}, status_code=400)
    if len(data) > MAX_FRAME_BYTES:
        return JSONResponse({"error": "That frame is too large.", "code": "too_large"}, status_code=413)
    from server.services.state_engine import moment

    moment.set_frame(data)                      # the latest view, for the live decision loop (memory only)
    try:
        with _timed("faces"):
            faces = await asyncio.to_thread(facebook.analyze, data)
    except FacesError as e:
        return _face_error(e)
    if faces:
        from server.services.away import mode as away_mode

        await asyncio.to_thread(away_mode.after_faces, [f.name for f in faces if f.name])
    return {"faces": [
        {"box": list(f.box), "person_id": f.person_id, "name": f.name, "label": f.label,
         "similarity": f.similarity, "new": f.new}
        for f in faces
    ]}


@router.get("/people")
async def list_people():
    return {"people": await asyncio.to_thread(facebook.people)}


@router.get("/people/{person_id}/photo")
async def person_photo(person_id: str):
    try:
        path = await asyncio.to_thread(facebook.thumb, person_id)
    except FacesError as e:
        return _face_error(e)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


class PersonUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=60)
    owner: bool = False          # "This is me"


@router.patch("/people/{person_id}")
async def rename_person(person_id: str, body: PersonUpdate):
    """Name a person (an existing person's name merges the two); owner=true marks them as the user."""
    try:
        result = await asyncio.to_thread(facebook.rename, person_id, body.name)
        if body.owner:
            result = await asyncio.to_thread(facebook.set_owner, result["id"])
        return result
    except FacesError as e:
        return _face_error(e)


@router.delete("/people/{person_id}")
async def forget_person(person_id: str):
    try:
        await asyncio.to_thread(facebook.forget, person_id)
    except FacesError as e:
        return _face_error(e)
    return {"ok": True}


# ── Surroundings memory (server/services/perception/scene_memory.py) ────────────────────

class Interaction(BaseModel):
    kind: Literal["touch", "pick_up", "sit", "stand_up"]
    label: str = Field(..., min_length=1, max_length=40)


@router.post("/interaction")
async def record_interaction(body: Interaction):
    """What the user did with something, worked out from body keypoints on the camera page."""
    return await asyncio.to_thread(scene_memory.interaction, body.kind, body.label)


@router.get("/scene")
async def scene():
    """What the camera remembers: objects with their last place and time, and recent events."""
    return await asyncio.to_thread(scene_memory.snapshot)


@router.delete("/scene")
async def forget_scene():
    await asyncio.to_thread(scene_memory.forget_all)
    return {"ok": True}


# ── Pose assets: MediaPipe Tasks Vision, self-hosted in data/models/pose ─────

_POSE_ASSETS = {
    "vision_bundle.mjs": "text/javascript",
    "wasm/vision_wasm_internal.js": "text/javascript",
    "wasm/vision_wasm_internal.wasm": "application/wasm",
    "pose_landmarker_lite.task": "application/octet-stream",
    "pose_landmarker_full.task": "application/octet-stream",
    "hand_landmarker.task": "application/octet-stream",
}


@router.get("/assets/{path:path}")
async def pose_asset(path: str):
    """The pinned pose library and model, so the browser never loads them from a CDN."""
    media_type = _POSE_ASSETS.get(path)
    file = POSE_DIR / path
    if media_type is None or not file.is_file():
        return JSONResponse({"error": "Pose assets aren't installed on this server.", "code": "not_configured"},
                            status_code=404)
    return FileResponse(file, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


# ── Body: posture, time, sleep, hands on things (server/services/activity/body_state.py) ─

class TrackedObject(BaseModel):
    label: str = Field(..., max_length=40)
    box: list[float] = Field(..., min_length=4, max_length=4)


class BodySample(BaseModel):
    landmarks: Optional[list[list[float]]] = Field(default=None, max_length=40)
    dark: bool = False
    objects: Optional[list[TrackedObject]] = Field(default=None, max_length=40)   # the page's tracked boxes (current)
    bed_motion: Optional[float] = Field(default=None, ge=0, le=1)   # share of the bed's box that changed (≈1/s)


@router.post("/body")
async def body_sample(body: BodySample):
    """One pose sample from the camera page; interactions are also written to the surroundings memory."""
    if body.objects is not None:
        body_tracker.set_objects([o.model_dump() for o in body.objects])
    with _timed("body"):
        result = await asyncio.to_thread(body_tracker.update, body.landmarks, None, body.dark, body.bed_motion)
    for event in result["events"]:
        if event["kind"] in ("touch", "sit"):
            await asyncio.to_thread(scene_memory.interaction, event["kind"], event["label"])
    if any(e["kind"] == "state" for e in result["events"]):
        from server.services.away import plans as away_plans

        await asyncio.to_thread(away_plans.after_body, result["events"])
        from server.services.away import mode as away_mode

        await asyncio.to_thread(away_mode.after_body, result["events"])
    return result


@router.get("/body")
async def body_summary():
    """Current state and the last 24 hours: minutes away / standing / sitting / lying / sleeping, last sleep."""
    return await asyncio.to_thread(body_tracker.summary)


# ── Unprompted awareness (server/services/perception/vision_awareness.py) ───────────────

class AwarenessPoll(BaseModel):
    leaving_said_at: Optional[datetime] = None   # when the user last said they were heading out


def _snapshot(leaving_said_at: datetime | None) -> Snapshot:
    from datetime import timedelta

    now = datetime.now().astimezone()
    pres = presence.status()
    away_before = None
    recent = pres.get("recent") or []
    if pres["present"] and len(recent) >= 2 and recent[-2].get("end"):
        gap = datetime.fromisoformat(recent[-1]["start"]) - datetime.fromisoformat(recent[-2]["end"])
        away_before = gap.total_seconds()
    body = body_tracker.snapshot()
    in_view = facebook.in_view if facebook.in_view_at and now - facebook.in_view_at < timedelta(seconds=5) else []
    scene = scene_memory.snapshot(events=20)
    media = None
    try:
        from server.plugins.spotify.client import spotify_service

        if spotify_service.is_connected:
            media = spotify_service.get_current()
    except Exception:
        media = None
    return Snapshot(
        now=now,
        owner=facebook.owner_name() or (settings.user_name or "").strip(),
        present=pres["present"],
        present_since=datetime.fromisoformat(pres["since"]) if pres.get("since") else None,
        away_seconds_before=away_before,
        body_state=body["state"],
        body_history=body["history"],
        faces=in_view,
        objects=object_tracker.current(),
        room_events=scene["events"],
        leaving_said_at=leaving_said_at.astimezone() if leaving_said_at else None,
        media=media,
        where={o["label"]: o["where"] for o in scene["objects"]},
        plan=pres.get("plan"),
        last_trip=pres.get("last_trip"),
        **_away_fields(body["history"]),
    )


def _away_fields(body_history: list[dict]) -> dict:
    """Away mode for the awareness rules: quiet at night, and the briefs (only built when about to be said)."""
    from datetime import timedelta

    from server.services.away import mode as away_mode

    out = {"quiet": away_mode.quiet(), "away_brief": "", "morning_extra": ""}
    back = away_mode.last_back(mode_="out")
    if back and not back.get("said_brief"):
        out["away_brief"] = away_mode.welcome_brief(back)
    now = datetime.now(timezone.utc)
    woke_seen = away_mode.last_back(mode_="sleep")
    if woke_seen and woke_seen.get("reason") == "camera_woke" and not out["away_brief"]:
        out["away_brief"] = away_mode.morning_brief(woke_seen, now)   # seen up in the morning: the brief a click gives
    woke = [e for e in body_history if e.get("kind") == "state" and e.get("from") == "sleeping"
            and now - datetime.fromisoformat(e["at"]) < timedelta(minutes=2)]
    if woke:
        out["morning_extra"] = away_mode.morning_extras(now)
    return out


def _act(nudge: Nudge) -> None:
    if nudge.action == "pause_media":
        from server.plugins.spotify.client import spotify_service

        ok = False
        try:
            ok = bool(spotify_service.pause())
        finally:
            record_audit("vision.pause_media", tool="spotify", args={"reason": nudge.kind},
                         result="paused" if ok else "failed", risk="low", status="ok" if ok else "error")


@router.post("/awareness")
async def awareness_poll(body: AwarenessPoll):
    """Anything worth saying or doing unprompted right now. Actions are done here; the page speaks the rest."""
    with _timed("awareness"):
        snapshot = await asyncio.to_thread(_snapshot, body.leaving_said_at)
        nudges = awareness.evaluate(snapshot)
    for nudge in nudges:
        if nudge.action:
            await asyncio.to_thread(_act, nudge)
        if nudge.say:
            from server.services.state_engine import moment

            moment.said(nudge.say, "offer" if nudge.say.rstrip().endswith("?") else "nudge")
        if nudge.kind == "late_night":
            from server.services.away import mode as away_mode

            away_mode.offer_sleep()          # "yes" to "want me to start winding things down?" is a good night
    return {"nudges": [{"kind": n.kind, "say": n.say, "action": n.action} for n in nudges]}


# ── Stats page: every memory, the models, and live pipeline timings ──────────

def _file_size(path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _stats() -> dict:
    from server.services.perception import presence as presence_mod

    media = None
    try:
        from server.plugins.spotify.client import spotify_service

        if spotify_service.is_connected:
            media = spotify_service.get_current()
    except Exception:
        media = None
    stt = settings.stt_cpu_model if settings.stt_provider == "whisper" else settings.elevenlabs_stt_model
    tts = {"elevenlabs": settings.elevenlabs_tts_model, "local": f"kokoro-82m ({settings.tts_local_voice})"}.get(settings.tts_provider, settings.tts_provider)
    models = [
        {"id": "vlm", "name": settings.vision_model, "role": "Object labels; describes photos sent with questions",
         "where": "RTX PC GPU (Ollama, through the AI gateway)", "metric": "detect"},
        {"id": "faces", "name": "YuNet + SFace (OpenCV)", "role": "Face detection and recognition",
         "where": "Server CPU", "metric": "faces"},
        {"id": "pose", "name": "MediaPipe Pose (full)", "role": "33 body keypoints, ~15 fps",
         "where": "Your browser (WebGL)", "metric": "pose"},
        {"id": "trackers", "name": "NCC object trackers", "role": "Follow each object between detections",
         "where": "Your browser", "metric": "trackers"},
        {"id": "rules", "name": "Awareness rules", "role": "When to speak up unprompted",
         "where": "Server", "metric": "awareness"},
        {"id": "chat", "name": llm_targets.ollama_model(), "role": "Spoken replies",
         "where": "RTX PC GPU (Ollama)", "metric": "chat"},
        {"id": "stt", "name": f"{settings.stt_provider}: {stt}", "role": "Speech to text",
         "where": "Server CPU" if settings.stt_provider == "whisper" else settings.stt_provider, "metric": "stt"},
        {"id": "tts", "name": f"{settings.tts_provider}: {tts}", "role": "Luna's voice",
         "where": {"elevenlabs": "ElevenLabs (cloud)", "local": "GPU PC (Kokoro)"}.get(settings.tts_provider, "Server"), "metric": "tts"},
    ]
    data = DATA_DIR
    return {
        "models": models,
        "metrics": _metrics,
        "owner": facebook.owner_name(),
        "memory": {
            "people": facebook.people(),
            "face_views": facebook.coverage(),
            "room": scene_memory.snapshot(events=60),
            "presence": presence_mod.status(),
            "body": body_tracker.summary(),
            "body_now": {k: v for k, v in body_tracker.snapshot().items() if k != "history"},
            "body_events": body_tracker.snapshot()["history"][-20:][::-1],
            "tracks": object_tracker.current(),
            "awareness_last": {k: v.isoformat() for k, v in awareness.last.items()},
            "media": media,
        },
        "files": {
            name: _file_size(path) for name, path in {
                "faces/people.json": data / "faces" / "people.json",
                "scene_memory.json": data / "scene_memory.json",
                "presence.json": data / "presence.json",
                "body_timeline.json": data / "body_timeline.json",
            }.items()
        },
    }


# ── The moment, for the live decision loop (server/services/state_engine/moment.py; Laya on the PC) ─────────────

@router.get("/moment")
async def moment_now():
    """Everything Luna knows right now, as text for the decision model."""
    from server.services.state_engine import moment

    return await asyncio.to_thread(moment.build)


@router.get("/moment/frame")
async def moment_frame():
    """The latest camera frame (from the faces checks, at most 10 s old). Kept in memory only."""
    from fastapi.responses import Response

    from server.services.state_engine import moment

    latest = moment.latest_frame()
    if not latest:
        return JSONResponse({"error": "No recent camera frame.", "code": "no_frame"}, status_code=404)
    at, jpeg = latest
    return Response(jpeg, media_type="image/jpeg", headers={"X-Frame-At": at.isoformat(), "Cache-Control": "no-store"})


class MomentDecision(BaseModel):
    moment: dict = Field(default_factory=dict)
    vision: Optional[dict] = None
    decision: dict = Field(default_factory=dict)


@router.post("/moment/decision")
async def moment_decision(body: MomentDecision):
    """A decision the model made about a moment. Shadow mode: logged for training, never acted on."""
    from server.services.state_engine import moment

    if len(json.dumps(body.model_dump(), default=str)) > 20_000:
        return JSONResponse({"error": "Decision too large.", "code": "too_large"}, status_code=413)
    await asyncio.to_thread(moment.log_decision, body.moment, body.vision, body.decision)
    return {"ok": True, "acted": False}


@router.get("/stats")
async def vision_stats():
    """Everything the Visual intelligence app knows and how it's doing, for the Stats page."""
    return await asyncio.to_thread(_stats)


@router.get("/heatmap")
async def heatmap():
    """Thermal map over the camera view: where the user spends time (presence) and where they move (motion)."""
    return await asyncio.to_thread(body_tracker.heatmap)

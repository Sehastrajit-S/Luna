"""Report this PC's activity to Luna: foreground app, window title, idle time, and whether you're on a call.

Luna's server runs on another machine (in Docker), so it can't see this PC's windows; Visual intelligence
pairs what the camera sees with what the PC is doing ("coding at the desk", "watching a video"). Runs on
Windows with only the standard library. Sends through the Tailscale https address, which identifies you.

On a call: any open window is a call ("Voice call" in WhatsApp, a Google Meet / Zoom / Teams meeting…; the
call window doesn't have to be the one in front), or another running app holds the microphone (Discord, Zoom,
a game's voice chat…, from Windows' own record of which apps use the mic). Some apps (WhatsApp) don't show up
in that record, which is why every window title is checked too. Browsers and Luna itself are left out of the mic check: Luna's camera page
holds the mic in the browser. While you're on a call, Luna stops listening and doesn't record sound.

It also runs the commands Luna's reply hands it, and sends the results straight back:
  - sound: moving it to the bathroom speaker when you go for a bath or shower (switching Windows' default output,
    which needs pycaw/comtypes from server/requirements.txt), and back when you return;
  - screens (scripts/pc_screens.py): putting a window or a page on a screen ("Chrome on the left monitor"),
    and all screens off when you've left the room / on when you're back.
It reports the connected screens (names and positions) once a minute, so Luna knows "left" from "the TV",
and your Tailscale devices (name, system, online or not), for "what devices can you see?".
And what's playing (Windows' media sessions: app, playing/paused, title), whichever screen it's on, so a
movie on the TV doesn't look over just because another window is in front. That part needs
`pip install winrt-Windows.Media.Control` for this Python; without it, Luna goes by the window in front.

    python scripts/pc_activity_reporter.py [--url https://<server>:8899] [--every 10] [--minutes 60] [--no-titles]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import winreg

# Where Luna runs. Set LUNA_URL (or pass --url) when it runs on another machine,
# e.g. https://my-server.my-tailnet.ts.net:8899 over Tailscale.
DEFAULT_URL = os.environ.get("LUNA_URL", "http://127.0.0.1:8899")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def idle_seconds() -> int:
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return max(0, (kernel32.GetTickCount() - info.dwTime) // 1000)


def full_screen() -> bool:
    """A game or film fills the screen: Windows' own "don't disturb" check. Luna keeps her models off the GPU then."""
    state = ctypes.c_int(0)
    return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3, 4)


def foreground() -> tuple[str, str]:
    """(process name, window title) of the foreground window."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    name = ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        size = wt.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            name = os.path.basename(path.value).lower()
        kernel32.CloseHandle(handle)
    return name, buf.value


_MEDIA_STATUS = {0: "closed", 1: "opened", 2: "changing", 3: "stopped", 4: "playing", 5: "paused"}


def media_sessions(titles: bool = True) -> list[dict] | None:
    """What's playing on this PC, whichever screen or window it's in: Windows' media sessions (the ones in the
    volume flyout: Chrome tabs, VLC, Spotify, the Netflix app…). [{"app", "status", "title", "artist"}].
    None when it can't be read (pip install winrt-Windows.Media.Control for this Python), so Luna falls back
    to the window in front."""
    try:
        import asyncio
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    except ImportError:
        return None

    async def read() -> list[dict]:
        out = []
        for s in (await Manager.request_async()).get_sessions():
            entry = {"app": str(s.source_app_user_model_id or "")[:120],
                     "status": _MEDIA_STATUS.get(int(s.get_playback_info().playback_status), "unknown"),
                     "title": "", "artist": ""}
            if titles:
                try:
                    props = await s.try_get_media_properties_async()
                    entry["title"], entry["artist"] = str(props.title or "")[:200], str(props.artist or "")[:120]
                except Exception:          # some apps don't share what's playing
                    pass
            out.append(entry)
        return out[:10]

    try:
        return asyncio.run(asyncio.wait_for(read(), 2.0))
    except Exception:
        return None


MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
# Luna's own page lives in a browser, and Luna's desktop app/back end hold the mic for Luna: not a call.
NOT_A_CALL = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "electron.exe", "luna-backend.exe",
              "luna.exe", "python.exe", "pythonw.exe", "nvidia broadcast.exe", "nvcontainer.exe", "svchost.exe"}
CALL_TITLE = re.compile(r"^Meet\s*[-\u2013]|Google Meet|\bZoom (?:Meeting|Webinar)\b|Microsoft Teams.*\b(?:Meeting|Call)\b"
                        r"|\b(?:Huddle|Voice call|Video call|Calling)\b", re.I)


def _exe_of(hwnd) -> str:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wt.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return os.path.basename(path.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def call_windows() -> list[tuple[str, str]]:
    """Visible windows whose title says they're a call: [(exe, title)]."""
    found: list[tuple[str, str]] = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if CALL_TITLE.search(buf.value):
                    found.append((_exe_of(hwnd), buf.value))
        return True

    user32.EnumWindows(proc(visit), 0)
    return found


def _running() -> set[str]:
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout     # CREATE_NO_WINDOW
    return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line}


REMOTE_APPS = {"remoting_desktop.exe": "Chrome Remote Desktop"}   # only runs while a remote session is connected
REMOTE_CHECK_EVERY = 15
_remote = {"at": -REMOTE_CHECK_EVERY, "value": ""}


def remote_session() -> str:
    """The remote-desktop app driving this PC right now ("" when it's used in person). Typing from bed through
    Chrome Remote Desktop resets the idle time too, so "PC in use" alone doesn't mean "at the desk"."""
    if time.monotonic() - _remote["at"] >= REMOTE_CHECK_EVERY:
        _remote["at"] = time.monotonic()
        try:
            running = _running()
            _remote["value"] = next((name for exe, name in REMOTE_APPS.items() if exe in running), "")
        except Exception:
            _remote["value"] = ""
    return _remote["value"]


MIC_STALE_AFTER = 24 * 3600        # a mic "in use" since longer ago than this is a leftover, not a call


def _stale(filetime: int, now: float | None = None) -> bool:
    """Windows FILETIME (100 ns since 1601) older than MIC_STALE_AFTER."""
    started = filetime / 1e7 - 11644473600
    return (now or time.time()) - started > MIC_STALE_AFTER


def mic_users() -> list[str]:
    """Apps holding the microphone right now (Windows marks them with LastUsedTimeStop = 0)."""
    found, running = [], None

    def scan(path: str, packaged: bool) -> None:
        nonlocal running
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(key, i)
            except OSError:
                break
            i += 1
            if sub == "NonPackaged":
                scan(path + "\\" + sub, False)
                continue
            try:
                with winreg.OpenKey(key, sub) as k:
                    start = winreg.QueryValueEx(k, "LastUsedTimeStart")[0]
                    stop = winreg.QueryValueEx(k, "LastUsedTimeStop")[0]
            except OSError:
                continue
            if not start or stop != 0:
                continue
            if packaged:
                found.append(sub.split("_")[0].split(".")[-1].lower())      # 5319275A.WhatsAppDesktop_… → whatsappdesktop
                continue
            full = sub.replace("#", "\\")
            exe = full.rsplit("\\", 1)[-1].lower()
            if exe in NOT_A_CALL or _stale(start):
                continue
            # Crashed or updated apps keep a stale "in use" forever: an old Discord version's folder
            # (app-1.0.9191) said the mic was in use months later, while the current Discord had let go.
            if not os.path.exists(full):
                continue
            running = running if running is not None else _running()
            if exe in running:
                found.append(exe)

    scan(MIC_KEY, True)
    return sorted(set(found))


def on_call(app: str, title: str, mics: list[str], windows: list[tuple[str, str]] = ()) -> tuple[bool, str]:
    if windows:
        exe, name = windows[0]
        return True, f"call window: {name[:60]}" + (f" ({exe})" if exe else "")
    if mics:
        return True, f"microphone in use by {', '.join(mics)}"
    if CALL_TITLE.search(title or ""):
        return True, f"call window: {title[:80]}"
    return False, ""


def send(url: str, state: dict) -> list[dict]:
    """Report, and return the commands Luna's reply asks for."""
    req = urllib.request.Request(f"{url}/api/vision/pc", data=json.dumps(state).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        body = r.read()
    try:
        return list(json.loads(body or b"{}").get("do") or [])
    except ValueError:
        return []


# ── Commands from Luna ──
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_audio_before: str | None = None      # the output in use before the music was moved, to move it back


def _audio():
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    from pycaw.pycaw import AudioUtilities

    from server.services.system_controls.audio_switcher import set_default_device
    return AudioUtilities, set_default_device


def pick_output(devices: list[dict], wanted: str) -> dict | None:
    """The connected output whose name has every word of `wanted` ("8642" -> "Headphones (8642)")."""
    words = wanted.lower().split()
    hits = [d for d in devices if d.get("active") and all(w in d["name"].lower() for w in words)]
    return min(hits, key=lambda d: len(d["name"])) if hits else None


def run_command(cmd: dict) -> dict:
    global _audio_before
    out = {"id": cmd.get("id"), "ok": False}
    if cmd.get("action") in SCREEN_ACTIONS:
        try:
            import pc_screens
            fn = getattr(pc_screens, SCREEN_ACTIONS[cmd["action"]])
            out.update(fn(**{k: v for k, v in cmd.items() if k in ("target", "monitor_ref", "url", "layout", "app")}))
        except Exception as e:
            out["error"] = str(e)[:200]
        return out
    try:
        AudioUtilities, set_default = _audio()
        current = AudioUtilities.GetSpeakers()
        if cmd.get("action") == "audio_to":
            devices = [{"id": d.id, "name": d.FriendlyName or "", "active": str(d.state).endswith("Active")}
                       for d in AudioUtilities.GetAllDevices() if d.id.startswith("{0.0.0.")]
            target = pick_output(devices, cmd.get("device", ""))
            if not target:
                return {**out, "error": f"no connected output matching {cmd.get('device')!r}"}
            if current is not None and current.id != target["id"]:
                _audio_before = current.id
            out.update(ok=current is not None and current.id == target["id"] or set_default(target["id"]),
                       device=target["name"])
        elif cmd.get("action") == "audio_restore":
            if not _audio_before:
                return {**out, "ok": True, "device": getattr(current, "FriendlyName", None), "note": "nothing to restore"}
            out.update(ok=set_default(_audio_before))
            _audio_before = None
            out["device"] = getattr(AudioUtilities.GetSpeakers(), "FriendlyName", None)
        else:
            out["error"] = f"unknown action {cmd.get('action')!r}"
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


LOCATION_EVERY = 900          # seconds: Windows' location (Wi-Fi / network based, ~80 m) for "where am I" at the desk
_PS_LOCATION = (
    "Add-Type -AssemblyName System.Device; "
    "$w = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::High); "
    "[void]$w.TryStart($false, [TimeSpan]::FromSeconds(15)); $t = 0; "
    "while ($w.Position.Location.IsUnknown -and $t -lt 30) { Start-Sleep -Milliseconds 500; $t++ }; "
    "$l = $w.Position.Location; if (-not $l.IsUnknown) { '{0} {1} {2}' -f $l.Latitude, $l.Longitude, $l.HorizontalAccuracy }; $w.Stop()")


def pc_location() -> tuple[float, float, float] | None:
    """This PC's location from Windows' location service (needs Location on, which it is here)."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", _PS_LOCATION], capture_output=True, text=True,
                             timeout=40, creationflags=0x08000000).stdout.split()
        lat, lon, acc = (float(x.replace(",", ".")) for x in out[:3])
        return lat, lon, acc
    except Exception:
        return None


def send_location(url: str) -> None:
    loc = pc_location()
    if not loc:
        return
    body = json.dumps({"lat": loc[0], "lon": loc[1], "accuracy": round(loc[2]), "source": "pc"}).encode()
    req = urllib.request.Request(f"{url}/api/location", data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:
        print(f"location not sent: {e}", file=sys.stderr, flush=True)


SCREEN_ACTIONS = {"window_place": "place", "open_on": "open_on", "screens_off": "screens_off", "screens_on": "screens_on",
                  "launch": "launch",
                  "clock_show": "clock_show", "clock_close": "clock_close"}
_screens_at = 0.0
_screens: list[dict] = []


def screens_now() -> list[dict]:
    """The connected screens, refreshed once a minute (finding their names takes a moment)."""
    global _screens_at, _screens
    if time.monotonic() - _screens_at > 60:
        _screens_at = time.monotonic()
        try:
            import pc_screens
            _screens = [{k: m[k] for k in ("name", "position", "primary", "rect", "index")} for m in pc_screens.monitors()]
        except Exception:
            _screens = []
    return _screens


TAILSCALE = r"C:\Program Files\Tailscale\tailscale.exe"
_devices_at = 0.0
_devices: list[dict] | None = None


def devices_of(status: dict) -> list[dict]:
    """This PC and your other Tailscale devices: [{"name", "os", "online", "self"}]."""
    out = []
    for p, me in [(status.get("Self") or {}, True), *((p, False) for p in (status.get("Peer") or {}).values())]:
        name = str(p.get("HostName") or "")
        if not name or name.lower() == "localhost":                # iPhones and iPads call themselves "localhost"
            name = str(p.get("DNSName") or "").split(".")[0]
        if name:
            out.append({"name": name, "os": str(p.get("OS") or ""), "online": me or bool(p.get("Online")), "self": me})
    return out[:50]


def devices_now() -> list[dict] | None:
    """Your Tailscale devices, refreshed once a minute. None when Tailscale isn't running here."""
    global _devices_at, _devices
    if not _devices_at or time.monotonic() - _devices_at > 60:
        _devices_at = time.monotonic()
        try:
            out = subprocess.run([TAILSCALE, "status", "--json"], capture_output=True, encoding="utf-8", timeout=5,
                                 check=True, creationflags=0x08000000).stdout
            status = json.loads(out)
            _devices = devices_of(status) if status.get("BackendState") == "Running" else None
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            print(f"tailscale not read: {e}", file=sys.stderr, flush=True)
            _devices = None
    return _devices


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--every", type=float, default=3, help="seconds between reports (short, so a call is caught fast)")
    ap.add_argument("--minutes", type=float, default=0, help="stop after this long (0 = run until stopped)")
    ap.add_argument("--no-titles", action="store_true", help="send the app name only, not window titles")
    args = ap.parse_args()
    end = time.monotonic() + args.minutes * 60 if args.minutes else None
    sent = failed = 0
    done: list[dict] = []
    located = -LOCATION_EVERY
    while end is None or time.monotonic() < end:
        if time.monotonic() - located >= LOCATION_EVERY:
            located = time.monotonic()
            threading.Thread(target=send_location, args=(args.url.rstrip("/"),), daemon=True).start()
        app, title = foreground()
        try:
            mics = mic_users()
        except Exception:
            mics = []
        try:
            windows = call_windows()
        except Exception:
            windows = []
        call, reason = on_call(app, title, mics, windows)
        state = {"app": app, "title": "" if args.no_titles else title, "idle_seconds": idle_seconds(),
                 "full_screen": full_screen(),
                 "mic_apps": mics, "call": call, "call_reason": reason, "remote": remote_session(),
                 "done": done, "screens": screens_now(), "devices": devices_now()}
        media = media_sessions(titles=not args.no_titles)
        if media is not None:
            state["media"] = media
        try:
            commands = send(args.url.rstrip("/"), state)
            sent += 1
            done = [run_command(c) for c in commands]
            for r in done:
                print(f"command {r}", flush=True)
            if done:
                continue                                 # results back right away: Luna is waiting to answer
        except Exception as e:                       # the server restarting: keep going
            failed += 1
            print(f"send failed: {e}", file=sys.stderr, flush=True)
        if sent == 1 and not failed:
            print(f"reporting to {args.url}: {state['app']}", flush=True)
        time.sleep(args.every)
    print(f"done: {sent} sent, {failed} failed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Luna's hands on this PC's screens (Windows, standard library only). Used by scripts/pc_activity_reporter.py,
which runs the commands Luna's server sends back:

    monitors()                       the connected screens, left to right, with names ("Odyssey G40B") and a
                                     position ("left", "middle", "right"; "main" when there's one)
    place(target, monitor, layout)   move a window ("chrome", "spotify", "this") to a screen, full or half
    open_on(url, monitor, layout)    open a page in its own window there (app=True: no tabs or address bar)
    screens_off() / screens_on()     all displays to sleep (any key or mouse movement wakes them) / awake

Pure helpers (pick_monitor, layout_rect, match_window) are tested in tests/tools/test_pc_screens.py.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"

# ── Pure helpers ─────────────────────────────────────────────────────────────

POSITION_WORDS = {
    "left": ("left",), "right": ("right",), "middle": ("middle", "center", "centre"),
    "main": ("main", "primary"), "other": ("second", "other", "side", "secondary", "extra"),
}
LAYOUTS = ("full", "left", "right", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right", "center")


def name_positions(monitors: list[dict]) -> list[dict]:
    """Sort left to right and name each screen's place."""
    mons = sorted(monitors, key=lambda m: (m["rect"][0], m["rect"][1]))
    for i, m in enumerate(mons):
        if len(mons) == 1:
            m["position"] = "main"
        elif i == 0:
            m["position"] = "left"
        elif i == len(mons) - 1:
            m["position"] = "right"
        else:
            m["position"] = "middle"
        m["index"] = i + 1
    return mons


def pick_monitor(monitors: list[dict], ref: str | None) -> tuple[dict | None, str]:
    """The screen `ref` means ("left", "the TV", "odyssey", "2", "main", "other"), or (None, why not)."""
    if not monitors:
        return None, "no screens found"
    if not ref:
        return None, ""
    ref = ref.lower().strip()
    words = set(re.findall(r"[a-z0-9]+", ref))
    for m in monitors:                                         # by name: "odyssey", "samsung", "tv"
        name_words = set(re.findall(r"[a-z0-9]+", (m.get("name") or "").lower()))
        if words & (name_words - {"monitor", "display", "screen", "the", "one", "pnp", "generic"}):
            return m, ""
    if words & {"tv", "television"}:
        tv = [m for m in monitors if re.search(r"\btv\b|television|lg tv|bravia", (m.get("name") or "").lower())]
        if tv:
            return tv[0], ""
        if len(monitors) > 1:
            return None, "none of the screens is a TV"
    for n in words & {"1", "2", "3", "4", "one", "two", "three", "four"}:
        i = {"one": 1, "two": 2, "three": 3, "four": 4}.get(n) or int(n)
        if i <= len(monitors):
            return monitors[i - 1], ""
    for pos, aliases in POSITION_WORDS.items():
        if words & set(aliases):
            if pos == "main":
                return next((m for m in monitors if m.get("primary")), monitors[0]), ""
            if pos == "other":
                others = [m for m in monitors if not m.get("primary")]
                return (others[0], "") if others else (None, "there's only one screen")
            if len(monitors) == 1:
                return None, "there's only one screen"
            hit = [m for m in monitors if m.get("position") == pos]
            if hit:
                return hit[0], ""
            if pos == "middle":
                return None, "there's no middle screen"
    return None, f"no screen called “{ref}”"


def layout_rect(work: list[int], layout: str) -> list[int]:
    """[left, top, right, bottom] for a layout inside a screen's work area."""
    l, t, r, b = work
    w, h = r - l, b - t
    mx, my = l + w // 2, t + h // 2
    return {
        "full": [l, t, r, b], "left": [l, t, mx, b], "right": [mx, t, r, b],
        "top": [l, t, r, my], "bottom": [l, my, r, b],
        "top-left": [l, t, mx, my], "top-right": [mx, t, r, my],
        "bottom-left": [l, my, mx, b], "bottom-right": [mx, my, r, b],
        "center": [l + w // 7, t + h // 7, r - w // 7, b - h // 7],
    }.get(layout, [l, t, r, b])


APP_ALIASES = {
    "chrome": ("chrome.exe",), "browser": ("chrome.exe", "msedge.exe", "firefox.exe"), "edge": ("msedge.exe",),
    "firefox": ("firefox.exe",), "spotify": ("spotify.exe",), "music": ("spotify.exe",),
    "vs code": ("code.exe",), "vscode": ("code.exe",), "code": ("code.exe",), "editor": ("code.exe",),
    "terminal": ("windowsterminal.exe",), "discord": ("discord.exe",), "steam": ("steamwebhelper.exe", "steam.exe"),
    "whatsapp": ("whatsapp.root.exe", "whatsapp.exe"), "explorer": ("explorer.exe",), "files": ("explorer.exe",),
    "powerpoint": ("powerpnt.exe",), "word": ("winword.exe",), "excel": ("excel.exe",), "outlook": ("outlook.exe",),
    "teams": ("ms-teams.exe", "teams.exe"), "zoom": ("zoom.exe",), "claude": ("claude.exe",),
    "notepad": ("notepad.exe",), "obs": ("obs64.exe",), "bitwarden": ("bitwarden.exe",),
}
_SKIP_TITLES = re.compile(r"^(?:Program Manager|Windows Input Experience|Settings|NVIDIA GeForce Overlay)$", re.I)


def match_window(windows: list[dict], target: str) -> dict | None:
    """The window `target` means: an app ("chrome", "vs code"), words of its title ("luna", "youtube"), or
    "this"/"it" (the one in front). `windows` are front to back, so the first match is the most recent one."""
    target = (target or "").lower().strip()
    target = re.sub(r"^(?:the|my)\s+", "", target)
    target = re.sub(r"\s+(?:window|app|tab)$", "", target)
    usable = [w for w in windows if w.get("title") and not _SKIP_TITLES.search(w["title"])]
    if not usable:
        return None
    if target in ("", "this", "it", "that", "current", "this one", "that one"):
        return usable[0]
    exes = APP_ALIASES.get(target)
    if exes:
        hit = next((w for w in usable if w.get("exe") in exes), None)
        if hit:
            return hit
    exe_like = target.replace(" ", "") + ".exe"
    hit = next((w for w in usable if w.get("exe") == exe_like), None)
    if hit:
        return hit
    return next((w for w in usable if target in w["title"].lower()), None)


# ── Windows calls ────────────────────────────────────────────────────────────

if WINDOWS:
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    dwmapi = ctypes.windll.dwmapi
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor v2: real pixels everywhere
    except Exception:
        pass

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD),
                    ("szDevice", wt.WCHAR * 32)]

    class _DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32), ("DeviceString", wt.WCHAR * 128),
                    ("StateFlags", wt.DWORD), ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]

    _names: dict[str, str] = {}          # PnP code (SAM727D) → "Odyssey G40B", from the monitors' own EDID

    def _friendly_names() -> dict[str, str]:
        script = ("Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorID | ForEach-Object { "
                  "(($_.InstanceName -split '\\\\')[1]) + '=' + (-join ($_.UserFriendlyName | Where-Object { $_ -ne 0 } "
                  "| ForEach-Object { [char]$_ })) }")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                                 timeout=15, creationflags=0x08000000).stdout
        except Exception:
            return {}
        return dict(line.strip().split("=", 1) for line in out.splitlines() if "=" in line and line.strip())

    def monitors() -> list[dict]:
        found: list[dict] = []
        proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

        def visit(handle, _hdc, _rect, _lp):
            mi = _MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(mi)
            user32.GetMonitorInfoW(handle, ctypes.byref(mi))
            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            user32.EnumDisplayDevicesW(mi.szDevice, 0, ctypes.byref(dd), 0)
            pnp = dd.DeviceID.split("\\")[1] if "\\" in dd.DeviceID else ""
            r, w = mi.rcMonitor, mi.rcWork
            found.append({"device": mi.szDevice, "pnp": pnp, "primary": bool(mi.dwFlags & 1),
                          "rect": [r.left, r.top, r.right, r.bottom], "work": [w.left, w.top, w.right, w.bottom]})
            return True

        user32.EnumDisplayMonitors(None, None, proc(visit), 0)
        if any(m["pnp"] and m["pnp"] not in _names for m in found):
            _names.update(_friendly_names())
        for m in found:
            m["name"] = _names.get(m["pnp"]) or f"Screen {m['device'][-1]}"
        return name_positions(found)

    def _exe(hwnd) -> str:
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            return os.path.basename(buf.value).lower() if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
        finally:
            kernel32.CloseHandle(handle)

    def _cloaked(hwnd) -> bool:
        value = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(value), ctypes.sizeof(value))   # DWMWA_CLOAKED
        return bool(value.value)

    def windows() -> list[dict]:
        """Real app windows, front to back."""
        out: list[dict] = []
        proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        GWL_EXSTYLE, WS_EX_TOOLWINDOW = -20, 0x80

        def visit(hwnd, _):
            if not user32.IsWindowVisible(hwnd) or _cloaked(hwnd) or user32.GetWindow(hwnd, 4):   # GW_OWNER
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if not n:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            out.append({"hwnd": hwnd, "title": buf.value, "exe": _exe(hwnd)})
            return True

        user32.EnumWindows(proc(visit), 0)
        fg = user32.GetForegroundWindow()
        out.sort(key=lambda w: w["hwnd"] != fg)          # the one in front first
        return out

    def _frame_margins(hwnd) -> tuple[int, int, int, int]:
        """Windows 10/11 windows have invisible resize borders: how far the visible frame is inside GetWindowRect."""
        rect, frame = wt.RECT(), wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(frame), ctypes.sizeof(frame)):   # EXTENDED_FRAME_BOUNDS
            return 0, 0, 0, 0
        return frame.left - rect.left, frame.top - rect.top, rect.right - frame.right, rect.bottom - frame.bottom

    def _move(hwnd, monitor: dict, layout: str) -> None:
        SW_RESTORE, SW_MAXIMIZE = 9, 3
        user32.ShowWindow(hwnd, SW_RESTORE)
        l, t, r, b = layout_rect(monitor["work"], "center" if layout == "full" else layout)
        ml, mt, mr, mb = _frame_margins(hwnd)
        user32.SetWindowPos(hwnd, 0, l - ml, t - mt, (r - l) + ml + mr, (b - t) + mt + mb, 0x0004 | 0x0040)  # NOZORDER|SHOW
        if layout == "full":
            user32.ShowWindow(hwnd, SW_MAXIMIZE)          # maximizes on the screen it's now on
        user32.SetForegroundWindow(hwnd)

    def _monitor_of(hwnd, mons: list[dict]) -> dict | None:
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        cx, cy = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        return next((m for m in mons if m["rect"][0] <= cx < m["rect"][2] and m["rect"][1] <= cy < m["rect"][3]), mons[0] if mons else None)

    def place(target: str, monitor_ref: str | None = None, layout: str = "full") -> dict:
        mons = monitors()
        win = match_window(windows(), target)
        if not win:
            return {"ok": False, "error": f"no {target} window is open"}
        mon, why = pick_monitor(mons, monitor_ref) if monitor_ref else (_monitor_of(win["hwnd"], mons), "")
        if not mon:
            return {"ok": False, "error": why, "monitors": [m["name"] for m in mons]}
        _move(win["hwnd"], mon, layout if layout in LAYOUTS else "full")
        return {"ok": True, "window": win["title"][:120], "app": win["exe"], "monitor": mon["name"],
                "position": mon["position"], "layout": layout}

    CHROME = next((p for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                               r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                               os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"))
                   if os.path.exists(p)), None)

    def open_on(url: str, monitor_ref: str | None = None, layout: str = "full", app: bool = False) -> dict:
        """A page in a window of its own on a screen. The new window is found by appearing after the launch."""
        if not re.match(r"^https?://", url or ""):
            return {"ok": False, "error": "not a web address"}
        mons = monitors()
        mon, why = pick_monitor(mons, monitor_ref) if monitor_ref else (next((m for m in mons if m["primary"]), mons[0] if mons else None), "")
        if not mon:
            return {"ok": False, "error": why, "monitors": [m["name"] for m in mons]}
        before = {w["hwnd"] for w in windows()}
        if CHROME:
            args = [CHROME, f"--app={url}"] if app else [CHROME, "--new-window", url]
            subprocess.Popen(args, creationflags=0x08000000)
        else:
            os.startfile(url)
        for _ in range(40):                              # up to ~8 s for the window to show up
            time.sleep(0.2)
            new = [w for w in windows() if w["hwnd"] not in before]
            if new:
                time.sleep(0.4)                          # let it finish creating before moving it
                _move(new[0]["hwnd"], mon, layout if layout in LAYOUTS else "full")
                return {"ok": True, "window": new[0]["title"][:120], "monitor": mon["name"],
                        "position": mon["position"], "layout": layout}
        return {"ok": False, "error": "the window didn't open"}

    HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER = 0xFFFF, 0x0112, 0xF170

    def screens_off() -> dict:
        """All displays to sleep, like after the power-saving timeout. Any key or mouse movement wakes them."""
        user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        return {"ok": True}

    CLOCK_TITLE = "Luna · Away"

    def _clock_windows() -> list[dict]:
        return [w for w in windows() if w["title"].startswith(CLOCK_TITLE)]

    def clock_close(**_) -> dict:
        """Close the away clock (all copies)."""
        found = _clock_windows()
        for w in found:
            user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)          # WM_CLOSE
        return {"ok": True, "closed": len(found)}

    def clock_show(url: str = "", monitor_ref: str | None = None, **_) -> dict:
        """The away clock full screen on the main screen: borderless, above everything (taskbar included)."""
        if not re.match(r"^https?://", url or ""):
            return {"ok": False, "error": "not a web address"}
        clock_close()
        screens_on()                                              # in case the displays were asleep
        mons = monitors()
        mon, _why = pick_monitor(mons, monitor_ref) if monitor_ref else (
            next((m for m in mons if m["primary"]), mons[0] if mons else None), "")
        if not mon or not CHROME:
            return {"ok": False, "error": "no screen" if not mon else "Chrome isn't installed"}
        before = {w["hwnd"] for w in windows()}
        subprocess.Popen([CHROME, f"--app={url}"], creationflags=0x08000000)
        for _ in range(40):
            time.sleep(0.2)
            new = [w for w in windows() if w["hwnd"] not in before]
            if new:
                time.sleep(0.4)
                hwnd = new[0]["hwnd"]
                l, t, r, b = mon["rect"]
                user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), l, t, r - l, b - t, 0x0040)  # TOPMOST on that screen
                user32.SetForegroundWindow(hwnd)
                time.sleep(0.5)
                # Chrome's own full screen (F11): no title bar. Removing the window frame isn't enough, Chrome
                # draws its caption itself.
                if user32.GetForegroundWindow() != hwnd:       # F11 goes to whatever is in front: only to the clock
                    return {"ok": True, "monitor": mon["name"], "fullscreen": False}
                user32.keybd_event(0x7A, 0, 0, 0)
                user32.keybd_event(0x7A, 0, 2, 0)
                return {"ok": True, "monitor": mon["name"], "fullscreen": True}
        return {"ok": False, "error": "the window didn't open"}

    def screens_on() -> dict:
        user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, -1)
        user32.mouse_event(0x0001, 1, 0, 0, 0)           # a 1-pixel nudge: what actually wakes most screens
        user32.mouse_event(0x0001, -1, 0, 0, 0)
        kernel32.SetThreadExecutionState(0x00000002)     # ES_DISPLAY_REQUIRED
        return {"ok": True}

    # ── Opening apps ("open Slack on my PC") ─────────────────────────────────
    _start_apps: tuple[float, list[dict]] = (0.0, [])

    def start_apps() -> list[dict]:
        """Everything in the Start menu, desktop and Store apps alike: [{name, id}] (cached 10 minutes)."""
        global _start_apps
        if time.time() - _start_apps[0] < 600 and _start_apps[1]:
            return _start_apps[1]
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }"],
                             capture_output=True, text=True, timeout=20, creationflags=0x08000000)
        apps = [{"name": n, "id": i} for n, _, i in (line.partition("\t") for line in out.stdout.splitlines()) if n and i]
        _start_apps = (time.time(), apps)
        return apps

    _LAUNCH_NAMES = {"vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code",
                     "chrome": "google chrome", "browser": "google chrome", "edge": "microsoft edge",
                     "files": "file explorer", "explorer": "file explorer", "terminal": "terminal", "word": "word",
                     "excel": "excel", "powerpoint": "powerpoint", "teams": "microsoft teams", "music": "spotify"}

    def find_start_app(target: str) -> dict | None:
        """The Start-menu entry `target` means: exact name, then whole words, shortest name wins."""
        want = _LAUNCH_NAMES.get(target, target).lower().strip()
        apps = start_apps()
        exact = [a for a in apps if a["name"].lower() == want]
        if exact:
            return exact[0]
        words = want.split()
        hits = [a for a in apps if all(re.search(rf"\b{re.escape(w)}\b", a["name"].lower()) for w in words)
                and not re.search(r"\b(?:uninstall|help|readme|documentation|release notes)\b", a["name"], re.I)]
        return min(hits, key=lambda a: len(a["name"])) if hits else None

    def _front(hwnd) -> None:
        """Restore a window and bring it to the front. A background process may only take the foreground
        right after a key event, so tap Alt first (the usual trick)."""
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)                    # SW_RESTORE
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 0x0002, 0)
        user32.SetForegroundWindow(hwnd)

    def launch(target: str, monitor_ref: str | None = None, layout: str | None = None, **_) -> dict:
        """Bring an open app to the front, or start it from the Start menu and wait for its window."""
        target = re.sub(r"^(?:the|my)\s+", "", (target or "").lower().strip())
        if not target:
            return {"ok": False, "error": "no app named"}
        win = match_window(windows(), target)
        started = False
        if not win:
            app = find_start_app(target)
            if not app:
                return {"ok": False, "error": f"{target} isn't installed on this PC (not in the Start menu)"}
            before = {w["hwnd"] for w in windows()}
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['id']}"], creationflags=0x08000000)
            started = True
            for _ in range(75):                          # up to ~15 s (Slack/Discord update first)
                time.sleep(0.2)
                now = windows()
                win = match_window([w for w in now if w["hwnd"] not in before], target) or \
                    match_window([w for w in now if w["hwnd"] not in before], app["name"].lower())
                if win:
                    time.sleep(0.4)
                    break
            if not win:
                return {"ok": True, "app": app["name"], "started": True, "note": "started; its window hasn't shown yet"}
        mons = monitors()
        if monitor_ref or layout:
            mon, why = pick_monitor(mons, monitor_ref) if monitor_ref else (_monitor_of(win["hwnd"], mons), "")
            if not mon:
                return {"ok": False, "error": why, "monitors": [m["name"] for m in mons]}
            _move(win["hwnd"], mon, layout if layout in LAYOUTS else "full")
        _front(win["hwnd"])
        mon = _monitor_of(win["hwnd"], mons)
        return {"ok": True, "window": win["title"][:120], "app": win["exe"], "started": started,
                "monitor": mon["name"] if mon else None, "position": mon["position"] if mon else None}

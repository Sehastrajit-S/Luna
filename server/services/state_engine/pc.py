"""PC activity helpers: idle seconds and foreground application name.

The PC reporter's latest report (scripts/pc_activity_reporter.py → dataset_recorder) comes first: on the home
server the backend runs on Linux, far from the user's PC, and its own "foreground window" means nothing. On a
Windows desktop install without the reporter, the local window is read directly. With neither, the PC is
unknown (None), never "in use 0 seconds ago".
"""
from __future__ import annotations

from typing import Optional


def _report() -> Optional[dict]:
    try:
        from server.services.training import dataset_recorder

        return dataset_recorder.pc_state()
    except Exception:
        return None


def get_pc_idle_seconds() -> Optional[int]:
    """Seconds since the last keyboard/mouse input, or None when the PC can't be seen."""
    pc = _report()
    if pc:
        return int(pc.get("idle_seconds") or 0)
    try:
        import win32api
        info = win32api.GetLastInputInfo()
        tick = win32api.GetTickCount()
        return int((tick - info) / 1000)
    except Exception:
        return None


def get_active_app() -> str:
    """Process name of the foreground window (lowercase). Empty string when it can't be seen."""
    pc = _report()
    if pc:
        return str(pc.get("app") or "").lower()
    try:
        import win32gui, win32process, psutil
        hwnd = win32gui.GetForegroundWindow()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return psutil.Process(pid).name().lower()
    except Exception:
        return ""

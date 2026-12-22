"""What the PC is doing, from one report of scripts/pc_activity_reporter.py: watching, gaming, on a call, working.

Pure functions over the report dict (no database, no clock), so the activity tracker and the "right now"
summary read the PC the same way. Watching goes by Windows' media sessions when the reporter sends them
(playing or paused, on any screen: a movie on the TV counts while you type on the other monitor), and by
the window in front when it can't.
"""
from __future__ import annotations

import re

from server.services.media.media_context import _clean_title, is_media_title

# Games by their process (launchers like Steam aren't playing).
GAMES = {
    "valorant.exe": "Valorant", "valorant-win64-shipping.exe": "Valorant", "rainbowsix.exe": "Rainbow Six Siege",
    "rainbowsix_vulkan.exe": "Rainbow Six Siege", "rainbowsix_be.exe": "Rainbow Six Siege", "gta5.exe": "GTA V",
    "gta5_enhanced.exe": "GTA V", "javaw.exe": "Minecraft", "minecraft.windows.exe": "Minecraft", "cod.exe": "Call of Duty",
    "cs2.exe": "Counter-Strike 2", "dota2.exe": "Dota 2", "league of legends.exe": "League of Legends",
    "overwatch.exe": "Overwatch", "fortniteclient-win64-shipping.exe": "Fortnite", "r5apex.exe": "Apex Legends",
    "r5apex_dx12.exe": "Apex Legends", "rocketleague.exe": "Rocket League", "eldenring.exe": "Elden Ring",
    "cyberpunk2077.exe": "Cyberpunk 2077", "phasmophobia.exe": "Phasmophobia", "repo.exe": "R.E.P.O.",
    "robloxplayerbeta.exe": "Roblox", "eafc25.exe": "EA FC", "eafc26.exe": "EA FC",
}
WORK_APPS = {
    "code.exe": "VS Code", "cursor.exe": "Cursor", "pycharm64.exe": "PyCharm", "idea64.exe": "IntelliJ",
    "windowsterminal.exe": "the terminal", "cmd.exe": "the terminal", "powershell.exe": "the terminal",
    "pwsh.exe": "the terminal", "winword.exe": "Word", "excel.exe": "Excel", "powerpnt.exe": "PowerPoint",
    "onenote.exe": "OneNote", "notion.exe": "Notion", "obsidian.exe": "Obsidian", "devenv.exe": "Visual Studio",
    "matlab.exe": "MATLAB", "rstudio.exe": "RStudio",
}
BROWSERS = re.compile(r"^(?:chrome|msedge|firefox|brave|opera|arc|vivaldi)\.exe$", re.I)
WORK_SITES = re.compile(r"\b(?:overleaf|github|gitlab|jira|confluence|google docs|google sheets|google slides|colab|"
                        r"jupyter|notion|linear|figma|stack overflow|claude|chatgpt|aws console|azure portal)\b", re.I)
MUSIC_APPS = re.compile(r"spotify|music|itunes|deezer|tidal|groove|foobar|musicbee|aimp|winamp|soundcloud", re.I)
WORKING_IDLE_S = 300            # no input for longer: not working at the PC any more


def _app_name(app_id: str) -> str:
    """'4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App' -> 'Netflix', 'Chrome' -> 'Chrome', 'vlc.exe' -> 'VLC'."""
    base = re.split(r"[!\\/]", app_id)[0]
    base = re.sub(r"_[a-z0-9]{10,}$", "", base)
    base = base.split(".")[-1] if "." in base and not base.lower().endswith(".exe") else base.removesuffix(".exe")
    return {"msedge": "Edge", "vlc": "VLC", "chrome": "Chrome"}.get(base.lower(), base[:1].upper() + base[1:])


def video_sessions(pc: dict) -> list[dict] | None:
    """Media sessions that are video (not music apps), playing or paused. None: the reporter doesn't send them."""
    media = pc.get("media")
    if not isinstance(media, list):
        return None
    return [m for m in media if m.get("status") in ("playing", "paused") and not MUSIC_APPS.search(m.get("app") or "")]


def classify(pc: dict | None) -> dict:
    """{"watching": {"label", "playing", "source"} | None, "gaming": {"label"} | None, "call": {"label"} | None,
    "working": {"label"} | None, "media_known": bool, "idle": int}."""
    out = {"watching": None, "gaming": None, "call": None, "working": None, "media_known": False, "idle": 0}
    if not pc:
        return out
    app = str(pc.get("app") or "").lower()
    title = str(pc.get("title") or "")
    idle = int(pc.get("idle_seconds") or 0)
    out["idle"] = idle

    videos = video_sessions(pc)
    if videos is not None:
        out["media_known"] = True
        if videos:
            playing = [m for m in videos if m["status"] == "playing"]
            m = (playing or videos)[0]
            # A browser session's own title is the video's ("Dune: Part Two"); Netflix in a tab often says only
            # "Netflix" — then the window title, if it's the one in front and says more.
            label = (m.get("title") or "").strip()
            if (not label or label.lower() == "netflix") and is_media_title(title):
                label = _clean_title(title) or label
            out["watching"] = {"label": label or _app_name(m.get("app") or ""), "playing": bool(playing),
                               "source": _app_name(m.get("app") or "")}
    elif is_media_title(title):
        out["watching"] = {"label": _clean_title(title) or title, "playing": True, "source": "window"}

    if app in GAMES:
        out["gaming"] = {"label": GAMES[app]}
    if pc.get("call"):
        out["call"] = {"label": str(pc.get("call_reason") or "a call")[:80]}
    if idle < WORKING_IDLE_S and not out["gaming"]:
        if app in WORK_APPS:
            out["working"] = {"label": WORK_APPS[app]}
        elif BROWSERS.match(app) and WORK_SITES.search(title) and not is_media_title(title):
            out["working"] = {"label": WORK_SITES.search(title).group(0).title()}
    return out

"""Where you are and getting around, on free OpenStreetMap services (no key, no account, no card).

  your location   your iPhone sends it (an iOS Shortcut posts to POST /api/location); home is learned from where
                  the phone is at night, or set by saying "this is home"
  places          Nominatim: search ("Sky Harbor airport"), what's nearby ("coffee near me"), street names
  routes          FOSSGIS OSRM (routing.openstreetmap.de): car, bike, walking — no live traffic
  transit         Transitous (open public-transport data): bus / train / tram itineraries
  ride-share      no free price API: driving time and distance, plus links that open Uber / Lyft

ask(text) answers travel questions ("where am I", "how long to the airport by bike", "coffee near me",
"directions to Union Station", "how much is an Uber to the airport", "when should I leave") with what to say
and what to show on a map. leave_alerts() runs every minute: "leave in 10 minutes for your 3 pm".

Nominatim's rules: at most one request a second and an identifying User-Agent — both kept here; answers are cached.
"""
from __future__ import annotations

import json
import logging
import math
import re
import statistics
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from server.config import DATA_DIR

logger = logging.getLogger(__name__)

LOC_PATH = DATA_DIR / "location.json"
UA = {"User-Agent": "Luna-self-hosted-assistant/1.0 (personal use)"}
NOMINATIM = "https://nominatim.openstreetmap.org"
OSRM = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{a};{b}"
TRANSIT = "https://api.transitous.org/api/v1/plan"
FRESH = timedelta(minutes=30)              # a phone fix this recent is "where you are"
HISTORY_DAYS = 14
LEAVE_BUFFER = 5                           # minutes of slack before an event
ALERT_AHEAD = 10                           # "leave in 10 minutes"
MODES = {"car": "car", "drive": "car", "driving": "car", "bike": "bike", "bicycle": "bike", "cycling": "bike",
         "cycle": "bike", "walk": "foot", "walking": "foot", "foot": "foot", "on foot": "foot",
         "bus": "transit", "train": "transit", "tram": "transit", "transit": "transit", "metro": "transit",
         "light rail": "transit", "public transport": "transit", "public transit": "transit"}
MODE_WORD = {"car": "drive", "bike": "bike ride", "foot": "walk", "transit": "trip by transit"}

_lock = threading.Lock()
_nom_lock = threading.Lock()               # Nominatim's one-a-second pace, apart from saving locations
_cache: dict[tuple, tuple[float, object]] = {}
_last_nominatim = 0.0


# ── Your location ────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load() -> dict:
    try:
        data = json.loads(LOC_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    tmp = LOC_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(LOC_PATH)


def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    (la1, lo1), (la2, lo2) = a, b
    p = math.pi / 180
    h = (math.sin((la2 - la1) * p / 2) ** 2
         + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2)
    return 12742000 * math.asin(math.sqrt(h))


def record(lat: float, lon: float, accuracy: float | None = None, at: datetime | None = None,
           source: str = "phone", tz: str | None = None) -> dict:
    """A location fix from the phone. Kept: the latest, and a 14-day history (one point per place and 10 min)."""
    at = at or _now()
    with _lock:
        data = _load()
        point = {"lat": round(lat, 6), "lon": round(lon, 6), "acc": accuracy, "at": at.isoformat(), "source": source}
        data.setdefault("by_source", {})[source] = point
        if source == "pc":                         # the desk doesn't move: kept apart, not in your travel history
            _save(data)
            return point
        data["latest"] = point
        if tz:
            data["tz"] = tz
        hist = data.get("history") or []
        last = hist[-1] if hist else None
        if not last or meters((last["lat"], last["lon"]), (lat, lon)) > 60 or \
                at - datetime.fromisoformat(last["at"]) > timedelta(minutes=10):
            hist.append(point)
        cutoff = (at - timedelta(days=HISTORY_DAYS)).isoformat()
        data["history"] = [p for p in hist if p["at"] >= cutoff][-3000:]
        _save(data)
    return point


def set_tz(tz: str | None) -> None:
    if not tz:
        return
    try:
        ZoneInfo(tz)
    except Exception:
        return
    with _lock:
        data = _load()
        if data.get("tz") != tz:
            data["tz"] = tz
            _save(data)


def user_tz() -> ZoneInfo:
    try:
        return ZoneInfo(_load().get("tz") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


PC_FRESH = timedelta(hours=2)               # the PC's location (Windows, ~80 m) is good for a while: it doesn't move


def current(now: datetime | None = None) -> dict | None:
    """Where you are: the phone if it reported recently, else the PC (scripts/pc_activity_reporter.py sends
    Windows' location) when you've been using it — you're at your desk."""
    now = now or _now()
    data = _load()
    p = data.get("latest")
    if p and now - datetime.fromisoformat(p["at"]) <= FRESH:
        return p
    pc = (data.get("by_source") or {}).get("pc")
    if pc and now - datetime.fromisoformat(pc["at"]) <= PC_FRESH and _at_pc(now):
        return pc
    return None


def _at_pc(now: datetime) -> bool:
    try:
        from server.services.training import dataset_recorder

        state = dataset_recorder.pc_state()
        return bool(state) and int(state.get("idle_seconds") or 0) < 600
    except Exception:
        return False


def home(data: dict | None = None) -> dict | None:
    """Home: set by you, or where the phone sleeps (fixes between midnight and 6 am, on at least two nights)."""
    data = data if data is not None else _load()
    if data.get("home"):
        return data["home"]
    pc = (data.get("by_source") or {}).get("pc")
    tz = ZoneInfo(data.get("tz") or "UTC")
    night = [p for p in data.get("history") or [] if datetime.fromisoformat(p["at"]).astimezone(tz).hour < 6]
    if len(night) < 3 or len({datetime.fromisoformat(p["at"]).astimezone(tz).date() for p in night}) < 2:
        return {"lat": round(pc["lat"], 5), "lon": round(pc["lon"], 5), "learned": True, "from": "pc"} if pc else None
    lat, lon = statistics.median(p["lat"] for p in night), statistics.median(p["lon"] for p in night)
    near = [p for p in night if meters((p["lat"], p["lon"]), (lat, lon)) < 300]
    if len(near) < 3:
        return {"lat": round(pc["lat"], 5), "lon": round(pc["lon"], 5), "learned": True, "from": "pc"} if pc else None
    return {"lat": round(lat, 5), "lon": round(lon, 5), "learned": True}


def set_home(lat: float | None = None, lon: float | None = None) -> dict | None:
    with _lock:
        data = _load()
        if lat is None:
            here = data.get("latest")
            if not here:
                return None
            lat, lon = here["lat"], here["lon"]
        data["home"] = {"lat": round(lat, 5), "lon": round(lon, 5), "learned": False}
        _save(data)
        return data["home"]


def origin() -> tuple[dict | None, str]:
    """Where to start a route from: the phone now, else home. Returns (point, "here" | "home" | "")."""
    here = current()
    if here:
        return here, "here"
    h = home()
    return (h, "home") if h else (None, "")


# ── OpenStreetMap services ───────────────────────────────────────────────────

def _cached(key: tuple, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = fn()
    if len(_cache) > 800:
        _cache.clear()
    _cache[key] = (time.monotonic(), value)
    return value


def _nominatim(path: str, params: dict) -> object:
    global _last_nominatim
    with _nom_lock:                               # their rule: one request a second
        wait = 1.05 - (time.monotonic() - _last_nominatim)
        if wait > 0:
            time.sleep(wait)
        _last_nominatim = time.monotonic()
    r = httpx.get(f"{NOMINATIM}/{path}", params={**params, "format": "jsonv2"}, headers=UA, timeout=12)
    r.raise_for_status()
    return r.json()


def short_name(item: dict) -> str:
    a = item.get("address") or {}
    name = item.get("name") or ""
    street = " ".join(x for x in (a.get("house_number"), a.get("road")) if x)
    area = a.get("neighbourhood") or a.get("suburb") or a.get("city") or a.get("town") or a.get("village") or ""
    city = a.get("city") or a.get("town") or a.get("village") or ""
    parts = [p for p in (name, street if not name else "", area if area != name else "", city if city not in (area, name) else "") if p]
    return ", ".join(parts[:3]) or (item.get("display_name") or "").split(",")[0]


def reverse(lat: float, lon: float) -> str:
    key = ("rev", round(lat, 3), round(lon, 3))
    return _cached(key, 86400, lambda: short_name(_nominatim("reverse", {"lat": lat, "lon": lon, "zoom": 17, "addressdetails": 1})))


def rank(hits: list[dict], near: dict | None) -> list[dict]:
    """Best first: how notable a place is (Nominatim's importance) minus a gentle penalty for distance.
    So "Tucson" is the city 170 km away, not Tucson Road down the street, and "the airport" is Sky Harbor,
    not Helsinki's (more notable, but 8,500 km away) or a small airfield nearby."""
    def score(h: dict) -> float:
        imp = float(h.get("importance") or 0.0)
        if not near:
            return imp
        km = meters((near["lat"], near["lon"]), (float(h["lat"]), float(h["lon"]))) / 1000
        return imp - 0.15 * math.log10(1 + km / 50)
    return sorted(hits, key=score, reverse=True)


def geocode(query: str, near: dict | None = None) -> dict | None:
    """The best match for a place or address: candidates near you and anywhere, ranked by rank()."""
    query = re.sub(r"^(?:the|my)\s+", "", query.strip(), flags=re.I)
    if not query:
        return None
    base = {"q": query, "limit": 10, "addressdetails": 1}
    searches: list[tuple[float | None, bool, dict]] = [(None, False, base)]
    if near:
        # ~20 km and ~60 km around you, then anywhere. Nominatim's top 10 inside a big box varies from call to
        # call (Sky Harbor, 8 km away, was sometimes missing and "the airport" became Luke AFB, 44 km away);
        # the small box always holds the nearby matches.
        def box(d: float) -> str:
            return f"{near['lon'] - d},{near['lat'] + d},{near['lon'] + d},{near['lat'] - d}"
        searches = [(0.2, True, {**base, "viewbox": box(0.2), "bounded": 1}),
                    (0.6, True, {**base, "viewbox": box(0.6), "bounded": 1}),
                    (0.6, False, {**base, "viewbox": box(0.6)})]
    hits: dict[str, dict] = {}
    for size, bounded, params in searches:
        key = ("geo", query.lower(), size, bounded, round(near["lat"], 1) if near else None,
               round(near["lon"], 1) if near else None)
        for h in _cached(key, 86400 * 7, lambda p=params: _nominatim("search", p)) or []:
            hits.setdefault(f"{h.get('osm_type')}{h.get('osm_id')}", h)
    if not hits:
        return None
    h = rank(list(hits.values()), near)[0]
    return {"name": short_name(h), "lat": float(h["lat"]), "lon": float(h["lon"]), "full": h.get("display_name", "")}


def nearby(what: str, at: dict, limit: int = 5) -> list[dict]:
    """Places of a kind around a point, nearest first (Nominatim within a box; widened if nothing's close)."""
    for d in (0.02, 0.06, 0.15):                   # ~2, 6, 15 km
        params = {"q": what, "limit": 15, "bounded": 1, "addressdetails": 1,
                  "viewbox": f"{at['lon'] - d},{at['lat'] + d},{at['lon'] + d},{at['lat'] - d}"}
        key = ("near", what.lower(), round(at["lat"], 3), round(at["lon"], 3), d)
        hits = _cached(key, 3600, lambda p=params: _nominatim("search", p))
        if hits:
            out = [{"name": short_name(h), "lat": float(h["lat"]), "lon": float(h["lon"]),
                    "m": meters((at["lat"], at["lon"]), (float(h["lat"]), float(h["lon"])))} for h in hits]
            out.sort(key=lambda p: p["m"])
            seen, uniq = set(), []
            for p in out:
                if p["name"] not in seen:
                    seen.add(p["name"])
                    uniq.append(p)
            return uniq[:limit]
    return []


def route(a: dict, b: dict, mode: str = "car", geometry: bool = True) -> dict | None:
    """Time and distance from a to b: car / bike / foot on OSRM, transit on Transitous."""
    if mode == "transit":
        key = ("transit", round(a["lat"], 3), round(a["lon"], 3), round(b["lat"], 3), round(b["lon"], 3), int(time.time() // 300))
        try:
            j = _cached(key, 300, lambda: httpx.get(TRANSIT, params={"fromPlace": f"{a['lat']},{a['lon']}",
                                                                      "toPlace": f"{b['lat']},{b['lon']}"},
                                                   headers=UA, timeout=15).json())
        except httpx.HTTPError:
            return None
        its = j.get("itineraries") or []
        if not its:
            return None
        it = min(its, key=lambda i: i.get("duration") or 1e9)
        legs = it.get("legs") or []
        lines = [f"{(l.get('mode') or '').title()} {l.get('routeShortName') or ''}".strip()
                 for l in legs if l.get("mode") not in ("WALK", None)]
        coords = []
        for l in legs:
            g = (l.get("legGeometry") or {}).get("points")
            if isinstance(g, str):
                coords += _decode_polyline(g, (l.get("legGeometry") or {}).get("precision") or 6)
        return {"mode": "transit", "minutes": round(it["duration"] / 60), "lines": lines,
                "departs": legs[0].get("startTime") if legs else None,
                "km": None, "coords": coords if geometry else None}
    profile = {"car": "car", "bike": "bike", "foot": "foot"}.get(mode, "car")
    url = OSRM.format(profile=profile, a=f"{a['lon']},{a['lat']}", b=f"{b['lon']},{b['lat']}")
    key = ("osrm", profile, round(a["lat"], 4), round(a["lon"], 4), round(b["lat"], 4), round(b["lon"], 4))
    try:
        j = _cached(key, 600, lambda: httpx.get(url, params={"overview": "full" if geometry else "false",
                                                              "geometries": "geojson"}, headers=UA, timeout=12).json())
    except httpx.HTTPError:
        return None
    if j.get("code") != "Ok" or not j.get("routes"):
        return None
    r = j["routes"][0]
    return {"mode": profile, "minutes": max(1, round(r["duration"] / 60)), "km": round(r["distance"] / 1000, 1),
            "coords": [[c[1], c[0]] for c in (r.get("geometry") or {}).get("coordinates", [])] if geometry else None}


def _decode_polyline(s: str, precision: int = 6) -> list[list[float]]:
    coords, index, lat, lon, factor = [], 0, 0, 0, 10 ** precision
    while index < len(s):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(s[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lon += delta
        coords.append([lat / factor, lon / factor])
    return coords


def ride_links(dest: dict) -> dict:
    return {
        "uber": f"https://m.uber.com/ul/?action=setPickup&pickup=my_location&dropoff[latitude]={dest['lat']}"
                f"&dropoff[longitude]={dest['lon']}&dropoff[nickname]={dest['name'][:40].replace(' ', '%20')}",
        "lyft": f"https://lyft.com/ride?id=lyft&destination[latitude]={dest['lat']}&destination[longitude]={dest['lon']}",
    }


# ── Words ────────────────────────────────────────────────────────────────────

def miles(km: float | None) -> str:
    if km is None:
        return ""
    mi = km / 1.609
    return f"{mi:.1f} miles" if mi < 10 else f"{round(mi)} miles"


def duration(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    h, m = divmod(minutes, 60)
    return f"{h} hour{'s' if h > 1 else ''}" + (f" {m} min" if m else "")


def dist_words(m: float) -> str:
    mi = m / 1609
    return f"{round(m * 3.281 / 50) * 50:.0f} ft" if mi < 0.2 else f"{mi:.1f} mi"


_WHERE = re.compile(r"\bwhere am i\b|\bmy (?:current )?location\b|\bwhere(?:'s| is) my phone\b", re.I)
_SET_HOME = re.compile(r"\b(?:this is|set this as|make this|remember this (?:place )?as) (?:my )?home\b|\bset (?:my )?home (?:here|to here)\b", re.I)
_LEAVE = re.compile(r"\bwhen (?:should|do|must) i (?:need to )?leave\b|\bwhat time (?:should|do) i (?:need to )?leave\b", re.I)
_RIDE = re.compile(r"\b(?:uber|lyft|ride[\s-]?share|cab|taxi)\b.*?\bto\s+(?P<dest>.+)$", re.I)
_ROUTE = re.compile(
    r"\b(?:how (?:long|far)(?: (?:is it|does it take|will it take|would it take))?(?: to (?:get|go|drive|walk|bike|cycle))?"
    r"|how (?:do|can|should|would) i (?:get|go|reach)|how to (?:get|go|reach)|(?:best |fastest |quickest )?way to (?:get|go)"
    r"|directions|route|navigate|take me|get me|eta|commute)\b.*?\b(?:to|from here to)\s+(?P<dest>.+?)"
    r"(?:\s+(?:by|on|via|using)\s+(?P<mode>car|bike|bicycle|foot|bus|train|tram|transit|metro|light rail|public transport|public transit|walking))?$", re.I)
_REACH = re.compile(r"\b(?:how (?:to|do i|can i|would i|should i)|best way to|fastest way to|quickest way to)\s+reach\s+(?P<dest>.+?)"
                    r"(?:\s+(?:by|on|via|using)\s+(?P<mode>car|bike|bicycle|foot|bus|train|tram|transit|metro|light rail|walking))?$", re.I)
_HOW_FAR = re.compile(r"\bhow far (?:away )?is (?:it to )?(?P<dest>.+?)(?: from (?:here|me|home))?$", re.I)
# Clearly about travel (a loose "how long … to X" only counts when X turns out to be a real place).
_TRAVEL = re.compile(r"\b(?:get|go|drive|walk|bike|cycle|ride|travel|head|commute|getting|going|driving|walking)\s+to\b|\breach\b"
                     r"|\b(?:directions|route|navigate|take me|eta)\b|\bhow far\b|\bby (?:car|bike|bus|train|transit)\b", re.I)
_MODE_INLINE = re.compile(r"\b(drive|driving|walk|walking|bike|biking|cycle|cycling|bus|train|transit)\b", re.I)
_NEAR = re.compile(
    r"\b(?:(?:nearest|closest)\s+(?P<a>[\w' -]+?)|(?P<b>[\w' -]+?)\s+(?:near me|nearby|near here|around here|close by|around me))\b", re.I)
_FILLER = re.compile(r"^(?:any|some|a|an|the|good|best|cheap|nice|find(?: me)?|show(?: me)?|suggest(?: me)?|recommend(?: me)?|"
                     r"list|give me|get me|look(?: for| up)|search(?: for)?|i need|i want|can you|could you|please|"
                     r"where(?:'s| is| are)?|are there|is there|what(?:'s| are)?)\s+", re.I)
_NEAR_ALIASES = {"hotels": "hotel", "motels": "motel", "hostels": "hostel", "parks": "park", "gyms": "gym",
                 "bars": "bar", "banks": "bank", "coffee": "cafe", "coffee shop": "cafe", "coffee shops": "cafe", "cafes": "cafe", "gas": "fuel",
                 "gas station": "fuel", "gas stations": "fuel", "food": "restaurant", "restaurants": "restaurant",
                 "pharmacies": "pharmacy", "drugstore": "pharmacy", "atm": "atm", "atms": "atm",
                 "grocery store": "supermarket", "grocery stores": "supermarket", "groceries": "supermarket",
                 "ev charger": "charging station", "ev chargers": "charging station", "hospitals": "hospital",
                 "gyms": "gym", "bars": "bar", "hotels": "hotel", "banks": "bank", "parking": "parking"}

_NO_LOCATION = ("I don't know where you are yet — your iPhone hasn't sent its location. Set up the "
                "“Send location to Luna” shortcut and I'll know.")


def _mode_of(text: str, explicit: str | None) -> str:
    if explicit:
        return MODES.get(explicit.lower(), "car")
    m = _MODE_INLINE.search(text)
    if m:
        w = m.group(1).lower()
        return {"driving": "car", "drive": "car", "walking": "foot", "walk": "foot", "biking": "bike",
                "cycling": "bike", "cycle": "bike"}.get(w, MODES.get(w, "car"))
    return "car"


_ABBREV = [(re.compile(r"\btc\b", re.I), "transportation center"), (re.compile(r"\bdt\b", re.I), "downtown"),
           (re.compile(r"\bstn\b", re.I), "station"), (re.compile(r"\bintl\b", re.I), "international"),
           (re.compile(r"\bapt\b", re.I), "airport")]


def _clean_dest(dest: str) -> str:
    dest = re.sub(r"\s+(?:right now|now|today|from here|please|for me)$", "", dest.strip(" ?.!"), flags=re.I)
    dest = re.sub(r"^(?:the|my)\s+(?=airport|station|office|gym|work)", "", dest, flags=re.I).strip()
    for rx, full in _ABBREV:                       # "Downtown TC" → "Denver transportation center"
        dest = rx.sub(full, dest)
    return dest


def ask(text: str, now: datetime | None = None) -> dict | None:
    """A travel question → {"say", "map": {center, pins, route}} or None when it isn't one."""
    text = " ".join((text or "").split())
    if not text:
        return None
    if _SET_HOME.search(text):
        h = set_home()
        return {"say": "Got it — this is home." if h else _NO_LOCATION}
    if _WHERE.search(text):
        here = current(now)
        if not here:
            return {"say": _NO_LOCATION}
        name = reverse(here["lat"], here["lon"])
        ago = round(((now or _now()) - datetime.fromisoformat(here["at"])).total_seconds() / 60)
        by = " (from your PC)" if here.get("source") == "pc" else ""
        return {"say": f"You're near {name}{by}" + (f", as of {ago} min ago." if ago > 2 else "."),
                "map": {"center": here, "pins": [{**here, "name": "You", "you": True}]}}
    if _LEAVE.search(text):
        plan = next_departure(now)
        if not plan:
            return {"say": "Nothing on your calendar with a place to get to in the next few hours."}
        return {"say": plan["say"], "map": plan.get("map")}
    start, where_from = origin()
    m = _RIDE.search(text)
    if m:
        if not start:
            return {"say": _NO_LOCATION}
        dest = geocode(_clean_dest(m.group("dest")), start)
        if not dest:
            return {"say": f"I couldn't find {_clean_dest(m.group('dest'))}."}
        r = route(start, dest, "car")
        links = ride_links(dest)
        say = (f"About a {r['minutes']}-minute drive to {dest['name']}, {miles(r['km'])}. I can't see Uber or Lyft prices "
               f"without their apps — the links open them with the destination filled in." if r else
               f"I couldn't route to {dest['name']}.")
        return {"say": say, "links": links, "map": _route_map(start, dest, r)}
    m = _ROUTE.search(text) or _REACH.search(text) or _HOW_FAR.search(text)
    if m and not re.search(r"\b(?:this|the) (?:song|video|movie|meeting|show|episode)\b", text, re.I):
        strict = bool(_TRAVEL.search(text))
        if not start:
            return {"say": _NO_LOCATION} if strict else None
        name = _clean_dest(m.group("dest"))
        dest = geocode(name, start) or (geocode(name.replace("transportation center", "transit center"), start)
                                        if "transportation center" in name else None)
        if not dest:
            return {"say": f"I couldn't find “{name}”."} if strict else None
        mode = _mode_of(text, m.groupdict().get("mode"))
        r = route(start, dest, mode)
        if not r:
            return {"say": f"I couldn't find a {MODE_WORD[mode]} to {dest['name']}." + (" Transit may not run there now." if mode == "transit" else "")}
        frm = "" if where_from == "here" else " from home"
        if mode == "transit":
            via = f" — {', '.join(r['lines'][:3])}" if r.get("lines") else ""
            say = f"About {duration(r['minutes'])} by transit to {dest['name']}{frm}{via}."
        else:
            say = f"{duration(r['minutes']).capitalize()} {MODE_WORD[mode]} to {dest['name']}{frm}, {miles(r['km'])}."
            if mode == "car":
                say += " That's without live traffic."
        return {"say": say, "map": _route_map(start, dest, r)}
    m = _NEAR.search(text)
    if m:
        what = (m.group("a") or m.group("b") or "").strip()
        for _ in range(4):                                   # "can you suggest some good hotels near me"
            stripped = _FILLER.sub("", what).strip()
            if stripped == what:
                break
            what = stripped
        if not what or len(what) > 40:
            return None
        if not start:
            return {"say": _NO_LOCATION}
        places = nearby(_NEAR_ALIASES.get(what.lower(), what), start)
        if not places:
            return {"say": f"I couldn't find any {what} near you."}
        top = places[:3]
        say = f"Nearest {what}: " + "; ".join(f"{p['name']}, {dist_words(p['m'])}" for p in top) + "."
        return {"say": say, "map": {"center": start, "pins": [{**start, "name": "You", "you": True}] + places}}
    return None


def _route_map(a: dict, b: dict, r: dict | None) -> dict:
    return {"center": b, "pins": [{**a, "name": "You", "you": True}, {**b}],
            "route": (r or {}).get("coords") or None, "summary": r}


def fast_answer(message: str) -> str | None:
    try:
        out = ask(message)
    except httpx.HTTPError:
        return "The map service isn't answering right now — try again in a moment."
    return out["say"] if out else None


# ── Leaving on time ──────────────────────────────────────────────────────────

def _upcoming(now: datetime, hours: int = 4) -> list:
    from server.models.database import CalendarEvent, SessionLocal

    db = SessionLocal()
    try:
        naive = now.astimezone(timezone.utc).replace(tzinfo=None)
        return [(e.id, e.title, e.location, e.start_datetime.replace(tzinfo=timezone.utc))
                for e in db.query(CalendarEvent)
                .filter(CalendarEvent.start_datetime >= naive, CalendarEvent.start_datetime <= naive + timedelta(hours=hours))
                .order_by(CalendarEvent.start_datetime).all()
                if (e.location or "").strip()]
    finally:
        db.close()


def plan_departure(title: str, place: str, start_at: datetime, now: datetime, mode: str = "car") -> dict | None:
    start, where_from = origin()
    if not start:
        return None
    dest = geocode(place, start)
    if not dest:
        return None
    if meters((start["lat"], start["lon"]), (dest["lat"], dest["lon"])) < 150:
        return {"here": True, "say": f"You're already at {dest['name']} for {title}."}
    r = route(start, dest, mode, geometry=True)
    if not r:
        return None
    leave_at = start_at - timedelta(minutes=r["minutes"] + LEAVE_BUFFER)
    local = leave_at.astimezone(user_tz())
    clock = local.strftime("%I:%M %p").lstrip("0")
    mins_left = round((leave_at - now).total_seconds() / 60)
    when = f"in {duration(mins_left)}" if mins_left > 0 else "now"
    return {"title": title, "dest": dest, "route": r, "leave_at": leave_at, "minutes_left": mins_left,
            "say": f"Leave {when} ({clock}) for {title} at {dest['name']} — {duration(r['minutes'])} {MODE_WORD[r['mode']]}.",
            "map": _route_map(start, dest, r)}


def next_departure(now: datetime | None = None) -> dict | None:
    now = now or _now()
    for _id, title, place, start_at in _upcoming(now):
        plan = plan_departure(title, place, start_at, now)
        if plan:
            return plan
    return None


_alerted: set[tuple] = set()


def leave_alerts(now: datetime | None = None, push=None) -> list[str]:
    """Every minute: "Leave in 10 minutes for …", then "Time to leave for …". Each once per event."""
    now = now or _now()
    if push is None:
        from server.services.scheduler.proactive_bus import push
    said = []
    for event_id, title, place, start_at in _upcoming(now, hours=3):
        try:
            plan = plan_departure(title, place, start_at, now)
        except httpx.HTTPError:
            continue
        if not plan or plan.get("here"):
            continue
        left = plan["minutes_left"]
        for stage, due in (("soon", 0 < left <= ALERT_AHEAD), ("now", left <= 0 and now < start_at)):
            key = (event_id, start_at.isoformat(), stage)
            if due and key not in _alerted:
                _alerted.add(key)
                r = plan["route"]
                msg = (f"Leave in {left} minutes for {title} — {duration(r['minutes'])} {MODE_WORD[r['mode']]} to {plan['dest']['name']}."
                       if stage == "soon" else f"Time to leave for {title} — {duration(r['minutes'])} {MODE_WORD[r['mode']]}.")
                push(msg)
                said.append(msg)
    return said

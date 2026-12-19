import time
from typing import Optional
from urllib.parse import quote

import httpx

from server.config import settings
from server.services.dashboard.common import log

WEATHER_TTL = 600
WMO_DESCRIPTIONS = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Icy fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow",
    80: "Showers", 81: "Rain showers", 82: "Heavy showers",
    95: "Thunderstorm", 96: "Thunderstorm + hail", 99: "Thunderstorm + heavy hail",
}

_weather_cache: Optional[dict] = None
_weather_ts: float = 0


async def fetch_open_meteo(client: httpx.AsyncClient) -> Optional[dict]:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={settings.weather_lat}&longitude={settings.weather_lon}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone={quote(settings.weather_timezone)}"
    )
    try:
        response = await client.get(url, timeout=10.0)
        response.raise_for_status()
        current = response.json()["current"]
        code = int(current.get("weather_code", 0))
        description = WMO_DESCRIPTIONS.get(code, "Unknown")
        result = {
            "temp_f": round(current["temperature_2m"]),
            "feels_f": round(current["apparent_temperature"]),
            "humidity": round(current["relative_humidity_2m"]),
            "wind_mph": round(current["wind_speed_10m"]),
            "condition": description,
            "city": settings.weather_city,
            "source": "Open-Meteo",
        }
        log(f"[weather] open-meteo: {result['temp_f']}F {description}")
        return result
    except Exception as exc:
        log(f"[weather] open-meteo failed - {exc}")
        return None


async def fetch_wttr(client: httpx.AsyncClient) -> Optional[dict]:
    try:
        response = await client.get(
            f"https://wttr.in/{quote(settings.weather_city)}?format=j1",
            headers={"User-Agent": "curl/7.68.0"},
            timeout=10.0,
        )
        response.raise_for_status()
        current = response.json()["current_condition"][0]
        description = (current.get("weatherDesc") or [{}])[0].get("value", "")
        result = {
            "temp_f": int(current.get("temp_F", 0)),
            "feels_f": int(current.get("FeelsLikeF", 0)),
            "humidity": int(current.get("humidity", 0)),
            "wind_mph": int(current.get("windspeedMiles", 0)),
            "condition": description,
            "city": settings.weather_city,
            "source": "wttr.in",
        }
        log(f"[weather] wttr.in: {result['temp_f']}F {description}")
        return result
    except Exception as exc:
        log(f"[weather] wttr.in failed - {exc}")
        return None


async def get_weather() -> Optional[dict]:
    global _weather_cache, _weather_ts
    if _weather_cache and (time.time() - _weather_ts) < WEATHER_TTL:
        return _weather_cache
    async with httpx.AsyncClient() as client:
        result = await fetch_open_meteo(client)
        if result is None:
            result = await fetch_wttr(client)
    if result:
        _weather_cache = result
        _weather_ts = time.time()
    return _weather_cache


def get_cached_weather() -> Optional[dict]:
    return _weather_cache


# ── Forecast for the weather widget (now + next hours + next days) ───────────
_forecast_cache: Optional[dict] = None
_forecast_ts: float = 0


async def get_forecast() -> Optional[dict]:
    """Current conditions, the next 12 hours and 5 days, for the chat/voice weather widget.

    Open-Meteo only (no key). Cached like get_weather(); None when it can't be fetched.
    """
    global _forecast_cache, _forecast_ts
    if _forecast_cache and (time.time() - _forecast_ts) < WEATHER_TTL:
        return _forecast_cache
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={settings.weather_lat}&longitude={settings.weather_lon}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code,is_day"
        "&hourly=temperature_2m,weather_code,precipitation_probability,is_day"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"
        "&forecast_days=6"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone={quote(settings.weather_timezone)}"
    )
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, timeout=10.0)
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        log(f"[weather] forecast failed - {exc}")
        return _forecast_cache

    try:
        cur, hourly, daily = data["current"], data["hourly"], data["daily"]
        code = int(cur.get("weather_code", 0))
        now_iso = str(cur.get("time", ""))[:13]          # "2026-12-14T18"
        times = hourly.get("time", [])
        start = next((i for i, t in enumerate(times) if str(t)[:13] >= now_iso), 0)
        hours = []
        for i in range(start, min(start + 12, len(times))):
            hours.append({
                "time": times[i],
                "temp": round(hourly["temperature_2m"][i]),
                "code": int(hourly["weather_code"][i]),
                "pop": int(hourly["precipitation_probability"][i] or 0),
                "day": bool(hourly["is_day"][i]),
            })
        days = []
        for i, date in enumerate(daily.get("time", [])[:6]):
            days.append({
                "date": date,
                "hi": round(daily["temperature_2m_max"][i]),
                "lo": round(daily["temperature_2m_min"][i]),
                "code": int(daily["weather_code"][i]),
                "pop": int(daily["precipitation_probability_max"][i] or 0),
            })
        result = {
            "city": (settings.weather_city or "").split(",")[0],
            "units": "F",
            "now": {
                "temp": round(cur["temperature_2m"]),
                "feels": round(cur["apparent_temperature"]),
                "humidity": round(cur["relative_humidity_2m"]),
                "wind": round(cur["wind_speed_10m"]),
                "code": code,
                "condition": WMO_DESCRIPTIONS.get(code, "Unknown"),
                "day": bool(cur.get("is_day", 1)),
                "time": cur.get("time"),
            },
            "today": {
                "hi": days[0]["hi"] if days else None,
                "lo": days[0]["lo"] if days else None,
                "sunrise": (daily.get("sunrise") or [None])[0],
                "sunset": (daily.get("sunset") or [None])[0],
            },
            "hours": hours,
            "days": days[:5],
            "source": "Open-Meteo",
        }
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        log(f"[weather] forecast parse failed - {exc}")
        return _forecast_cache
    _forecast_cache, _forecast_ts = result, time.time()
    return result


def widget_marker(forecast: Optional[dict]) -> str:
    """The forecast as a hidden <!--luna-weather:{...}--> block that chat and voice draw as a widget."""
    if not forecast:
        return ""
    import json
    return "\n<!--luna-weather:" + json.dumps(forecast, separators=(",", ":")).replace("--", "\\u002d\\u002d") + "-->"


# ── Instant answers ("what's the weather", "is it cold outside") ─────────────
# Now, or one day of the six-day forecast ("tomorrow", "on Friday"); the rest ("this weekend") goes to the chat model and its tools.
import re as _re

_LEAD = r"^(?:(?:hey|ok|okay)\s+)?(?:luna[,\s]+)?(?:(?:can\s+you\s+)?tell\s+me\s+)?"
_NOW_ONLY = r"(?:\s+like)?(?:\s+(?:right\s+)?now|\s+today|\s+outside|\s+out\s+there|\s+here|\s+in\s+[a-z .,]+|(?:\s+(?:for|on))?\s+(?:tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day))?\s*[?.]*$"
_WEATHER_RE = _re.compile(
    _LEAD + r"(?:what(?:'s|\s+is)\s+the\s+(?:weather|temperature|temp)|how(?:'s|\s+is)\s+the\s+weather|(?:what|how)\s+will\s+the\s+weather\s+be"
    r"|weather(?:\s+check)?|is\s+it\s+(?:cold|hot|warm|chilly|raining|rainy|sunny|windy|nice)(?:\s+out(?:side)?)?"
    r"|how\s+(?:cold|hot|warm)\s+is\s+it(?:\s+out(?:side)?)?|do\s+i\s+need\s+a\s+(?:jacket|coat|sweater|umbrella))" + _NOW_ONLY,
    _re.I)


def describe(wx: dict) -> str:
    city = (wx.get("city") or settings.weather_city or "").split(",")[0]
    text = f"{wx.get('temp_f', '?')}°F in {city}" if city else f"{wx.get('temp_f', '?')}°F"
    if wx.get("feels_f") is not None and wx.get("feels_f") != wx.get("temp_f"):
        text += f", feels like {wx['feels_f']}°F"
    if str(wx.get("condition") or "").strip():
        text += f", {str(wx['condition']).strip().lower()}"
    if wx.get("wind_mph"):
        text += f", wind {wx['wind_mph']} mph"
    return text[0].upper() + text[1:] + "."


async def _day_answer(text: str) -> Optional[str]:
    """"What's the weather tomorrow / on Friday": from the six-day forecast, or None when that doesn't cover it."""
    from datetime import date, timedelta

    said = _re.findall(r"\b(?:tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, _re.I)
    if len(said) != 1 or _re.search(r"\b(?:in|next|last|week|weekend|tonight|later)\b", text, _re.I):
        return None
    day = said[0].lower()
    ahead = 1 if day == "tomorrow" else next(i for i in range(7) if (date.today() + timedelta(days=i)).strftime("%A").lower() == day)
    forecast = await get_forecast()
    wanted = (date.today() + timedelta(days=ahead)).isoformat()
    found = next((d for d in (forecast or {}).get("days", []) if str(d.get("date") or "") == wanted), None)
    if not found:
        return None
    rain = f", {found['pop']}% chance of rain" if found.get("pop") else ", no rain expected"
    when = "Tomorrow" if ahead == 1 else "Today" if ahead == 0 else day.capitalize()
    return f"{when}: high of {found['hi']}°, low of {found['lo']}°{rain}." + widget_marker(forecast)


async def fast_answer(message: str) -> Optional[str]:
    """The current weather, fetched live (cached 10 min), or None when it isn't a plain weather question."""
    text = " ".join(str(message or "").split())
    if not text or len(text) > 80 or not _WEATHER_RE.match(text):
        return None
    if _re.search(r"\b(?:tomorrow|tonight|week|weekend|later|forecast|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, _re.I):
        return await _day_answer(text)
    m = _re.search(r"\bin\s+([a-z .,]+?)\s*\??$", text, _re.I)
    if m and m.group(1).strip().lower() not in ("", (settings.weather_city or "").split(",")[0].strip().lower()):
        return None                                   # another city: the model looks it up
    wx = await get_weather()
    if not wx:
        return None
    try:
        marker = widget_marker(await get_forecast())
    except Exception as exc:          # the sentence alone is still a good answer
        log(f"[weather] widget skipped - {exc}")
        marker = ""
    return describe(wx) + marker

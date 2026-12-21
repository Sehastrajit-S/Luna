"""Location and travel (server/services/location/geo.py).

POST /api/location        your iPhone's location, from the "Send location to Luna" shortcut:
                          {"lat": 33.42, "lon": -111.94, "accuracy": 12}  ("latitude"/"longitude" work too)
GET  /api/location        where you are now (and how long ago), and home
POST /api/geo/home        set home: {"lat", "lon"}, or {} for "where the phone is now"
POST /api/geo/ask         a travel question → {"say", "map": {center, pins, route}, "links"} (Deskspace's map card)
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, Field

from server.services.location import geo
from server.services.access.audit_log import record_audit

router = APIRouter(tags=["geo"])


class LocationFix(BaseModel):
    lat: float = Field(..., ge=-90, le=90, validation_alias=AliasChoices("lat", "latitude", "Latitude"))
    lon: float = Field(..., ge=-180, le=180, validation_alias=AliasChoices("lon", "lng", "longitude", "Longitude"))
    accuracy: Optional[float] = Field(None, ge=0, le=100000)
    at: Optional[datetime] = None
    tz: Optional[str] = Field(None, max_length=64)
    source: str = Field("phone", max_length=20)


@router.post("/api/location")
async def post_location(fix: LocationFix):
    at = fix.at.astimezone(timezone.utc) if fix.at and fix.at.tzinfo else None
    point = await asyncio.to_thread(geo.record, fix.lat, fix.lon, fix.accuracy, at, fix.source, fix.tz)
    return {"ok": True, "at": point["at"]}


@router.get("/api/location")
async def get_location(tz: Optional[str] = None):
    geo.set_tz(tz)
    here = geo.current()
    data = geo._load()
    last = data.get("latest")
    place = None
    if here:
        try:
            place = await asyncio.to_thread(geo.reverse, here["lat"], here["lon"])
        except httpx.HTTPError:
            place = None
    return {"here": here, "place": place, "last_seen": last, "home": geo.home(data),
            "fixes": len(data.get("history") or [])}


class HomeIn(BaseModel):
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)


@router.post("/api/geo/home")
async def set_home(body: HomeIn):
    h = await asyncio.to_thread(geo.set_home, body.lat, body.lon)
    if not h:
        return JSONResponse({"error": "No location from your phone yet."}, status_code=409)
    record_audit("geo.set_home", tool="geo", args={}, result="set", risk="low", status="ok")
    return {"home": h}


class AskIn(BaseModel):
    text: str = Field(..., max_length=300)
    tz: Optional[str] = Field(None, max_length=64)


@router.post("/api/geo/ask")
async def ask(body: AskIn):
    geo.set_tz(body.tz)
    try:
        out = await asyncio.to_thread(geo.ask, body.text)
    except httpx.HTTPError:
        return JSONResponse({"error": "The map service isn't answering right now.", "code": "upstream"}, status_code=502)
    if not out:
        return JSONResponse({"error": "Not a travel question.", "code": "not_travel"}, status_code=400)
    return out

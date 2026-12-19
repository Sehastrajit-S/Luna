"""Apple Health and Samsung Health webhook parsers."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from server.services.health_integrations.db import _update_sync, persist
from server.services.health_integrations.models import (
    ACTIVE_MINUTES, BLOOD_OXYGEN, BMI, BODY_FAT_PCT, BP_DIASTOLIC,
    BP_SYSTOLIC, CALORIES, DISTANCE_KM, HEART_RATE, HRV, RESTING_HR,
    RESPIRATORY_RATE, SLEEP_DURATION, STEPS, VO2_MAX, WEIGHT_KG,
    HealthMetricPoint,
)

_APPLE_METRIC_MAP = {
    "step_count":                   (STEPS,            "steps"),
    "steps":                        (STEPS,            "steps"),
    "heart_rate":                   (HEART_RATE,       "bpm"),
    "resting_heart_rate":           (RESTING_HR,       "bpm"),
    "heart_rate_variability_sdnn":  (HRV,              "ms"),
    "hrv":                          (HRV,              "ms"),
    "active_energy_burned":         (CALORIES,         "kcal"),
    "distance_walking_running":     (DISTANCE_KM,      "km"),
    "body_mass":                    (WEIGHT_KG,        "kg"),
    "body_mass_index":              (BMI,              "kg/m2"),
    "body_fat_percentage":          (BODY_FAT_PCT,     "%"),
    "oxygen_saturation":            (BLOOD_OXYGEN,     "%"),
    "blood_pressure_systolic":      (BP_SYSTOLIC,      "mmHg"),
    "blood_pressure_diastolic":     (BP_DIASTOLIC,     "mmHg"),
    "respiratory_rate":             (RESPIRATORY_RATE, "rpm"),
    "vo2_max":                      (VO2_MAX,          "mL/kg/min"),
    "sleep_analysis":               (SLEEP_DURATION,   "min"),
    "mindful_minutes":              (ACTIVE_MINUTES,   "min"),
}


def parse_health_time(raw: str) -> Optional[datetime]:
    """Health Auto Export sends "2026-11-29 10:12:00 -0700"; others send ISO ("…T…Z"). Date-only → None."""
    text = str(raw).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M %z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    if "T" in text:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _sleep_minutes(dp: dict, units: str) -> Optional[float]:
    """Sleep from Health Auto Export: totalSleep / asleep (hours by default) or a plain qty."""
    for key in ("totalSleep", "asleep", "qty", "value"):
        if dp.get(key) is not None:
            hours_or_min = float(dp[key])
            return hours_or_min if units.lower().startswith("min") else hours_or_min * 60
    return None


def parse_apple_health_export(payload: dict, db: Session) -> list[HealthMetricPoint]:
    points: list[HealthMetricPoint] = []
    metrics_list = payload.get("data", {}).get("metrics", payload.get("metrics", []))

    for metric in metrics_list:
        raw_name = metric.get("name", "").lower().replace(" ", "_")
        if raw_name not in _APPLE_METRIC_MAP:
            continue
        m_type, m_unit = _APPLE_METRIC_MAP[raw_name]
        unit_raw = metric.get("units", "") or ""
        for dp in metric.get("data", []):
            date_raw = dp.get("date") or dp.get("startDate") or dp.get("sleepEnd") or dp.get("Date")
            if not date_raw:
                continue
            try:
                if m_type == SLEEP_DURATION:
                    val = _sleep_minutes(dp, unit_raw)
                else:
                    qty = dp.get("qty") if dp.get("qty") is not None else dp.get("value", dp.get("Avg", dp.get("Qty")))
                    val = float(qty) if qty is not None else None
                if val is None:
                    continue
                if m_type == DISTANCE_KM and "mi" in unit_raw.lower():
                    val *= 1.60934
                if m_type == BLOOD_OXYGEN and val <= 1:
                    val *= 100              # 0.97 → 97 %
                ts = parse_health_time(date_raw)
                date_str = (ts.date().isoformat() if ts else str(date_raw)[:10])
                points.append(HealthMetricPoint("apple", m_type, val, m_unit, date_str, ts))
            except Exception:
                continue

    if points:
        persist(db, points)
        _update_sync(db, "apple", "ok", len(points))
    return points


_SAMSUNG_METRIC_MAP = {
    "step_count":      (STEPS,            "steps"),
    "stepCount":       (STEPS,            "steps"),
    "heart_rate":      (HEART_RATE,       "bpm"),
    "heartRate":       (HEART_RATE,       "bpm"),
    "calories":        (CALORIES,         "kcal"),
    "caloriesBurned":  (CALORIES,         "kcal"),
    "distance":        (DISTANCE_KM,      "km"),
    "sleepDuration":   (SLEEP_DURATION,   "min"),
    "weight":          (WEIGHT_KG,        "kg"),
    "bloodOxygen":     (BLOOD_OXYGEN,     "%"),
    "stressScore":     (ACTIVE_MINUTES,   "score"),
    "vo2Max":          (VO2_MAX,          "mL/kg/min"),
}


def parse_samsung_health_export(payload: dict, db: Session) -> list[HealthMetricPoint]:
    metrics_list = payload.get("data", {}).get("metrics", payload.get("metrics", []))
    if metrics_list:
        return parse_apple_health_export(payload, db)

    points: list[HealthMetricPoint] = []
    for key, (m_type, m_unit) in _SAMSUNG_METRIC_MAP.items():
        if key not in payload:
            continue
        entries = payload[key]
        if not isinstance(entries, list):
            entries = [entries]
        for entry in entries:
            val      = entry.get("value") or entry.get("count") or entry.get("amount")
            date_raw = entry.get("start_time") or entry.get("date") or entry.get("timestamp")
            if val is None or not date_raw:
                continue
            try:
                date_str = str(date_raw)[:10]
                ts: Optional[datetime] = None
                if "T" in str(date_raw):
                    ts = datetime.fromisoformat(str(date_raw).replace("Z", "+00:00"))
                points.append(HealthMetricPoint("samsung", m_type, float(val), m_unit, date_str, ts))
            except Exception:
                continue

    if points:
        persist(db, points)
        _update_sync(db, "samsung", "ok", len(points))
    return points

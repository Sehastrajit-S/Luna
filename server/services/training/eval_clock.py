"""Simulated time for evals: "three hours pass" without waiting three hours.

An eval backend (tests/evals/run.py, on its own data dir) runs with LUNA_EVAL_MODE=1 and LUNA_EVAL_CLOCK set to
an ISO time. Its clock then starts there and keeps ticking at the real pace; POST /api/eval/advance moves it
forward. Everything that reads the time (activities, the PC's start timers, presence, away mode, moments and
their expiry, "today" in the prompt) sees the same simulated week, with the right time of day, instead of a
database whose timestamps were pushed back while the clock stood at the real hour.

time-machine patches datetime and time.time (not time.monotonic, so asyncio timeouts keep working). It is an
eval-only dependency: a normal server never imports this module's clock.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

_traveller = None
_coords = None


def enabled() -> bool:
    return os.environ.get("LUNA_EVAL_MODE") == "1"


def start_from_env() -> None:
    """Start the simulated clock if this is an eval backend with LUNA_EVAL_CLOCK. Call before the app starts."""
    global _traveller, _coords
    start = os.environ.get("LUNA_EVAL_CLOCK")
    if not (enabled() and start) or _traveller is not None:
        return
    import time_machine

    _traveller = time_machine.travel(datetime.fromisoformat(start), tick=True)
    _coords = _traveller.start()


def advance(minutes: float) -> dict:
    if _coords is None:
        raise RuntimeError("The eval clock isn't running (LUNA_EVAL_MODE=1 and LUNA_EVAL_CLOCK are needed).")
    _coords.shift(timedelta(minutes=minutes))
    return now()


def now() -> dict:
    return {"now": datetime.now(timezone.utc).isoformat(), "simulated": _coords is not None}

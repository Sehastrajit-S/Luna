"""JSON files for projects and roadmaps, under DATA_DIR/projects/.

A damaged file raises instead of reading as empty: the next save would otherwise wipe what was there.
"""
from __future__ import annotations

import json
import os
import threading

from server.config import DATA_DIR

ROOT = DATA_DIR / "projects"
LOCK = threading.RLock()          # held from load to save, so two requests can't overwrite each other


def load(name: str, empty):
    path = ROOT / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def save(name: str, data) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = ROOT / f"{name}.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ROOT / f"{name}.json")

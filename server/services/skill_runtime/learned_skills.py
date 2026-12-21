"""Skills Luna writes for itself: a workflow that worked, saved so it is followed next time.

A learned skill is an ordinary skill folder (skill.json + SKILL.md, the format in
server/skills/_template/) in the user skill directory, so skill_manager finds it
and adds its instructions to the prompt whenever a request matches — nothing
else needs to know it was learned. It is marked with "learned": true in
skill.json, and only learned skills are ever rewritten here: built-in skills
(server/skills/) and marketplace installs are never touched.

Saving one changes what Luna does in later conversations, so the save_skill tool
is RISKY and goes through the confirmation flow (tool_registry.py).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from server.config import BASE_DIR, DATA_DIR

USER_SKILLS_DIR = DATA_DIR / "workspace" / "skills"
BUILTIN_SKILLS_DIR = BASE_DIR / "server" / "skills"

MAX_STEPS = 12
MAX_STEP_CHARS = 300
MAX_DESCRIPTION_CHARS = 200
MAX_KEYWORDS = 8


class SkillWriteError(ValueError):
    """The skill can't be saved; the message says why, for the model to relay."""


def skill_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:56].strip("-")
    return slug if len(slug) >= 3 else ""


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.DOTALL)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _steps(steps) -> list[str]:
    if isinstance(steps, str):
        steps = steps.splitlines()
    cleaned = []
    for step in steps or []:
        step = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", _clean(step, MAX_STEP_CHARS))
        if step:
            cleaned.append(step)
    return cleaned[:MAX_STEPS]


def _is_learned(folder: Path) -> bool:
    try:
        return bool(json.loads((folder / "skill.json").read_text(encoding="utf-8")).get("learned"))
    except (OSError, ValueError):
        return False


def _bump(version: str) -> str:
    parts = (version or "0.1.0").split(".")
    try:
        return f"{int(parts[0])}.{int(parts[1])}.{int(parts[2]) + 1}"
    except (IndexError, ValueError):
        return "0.1.1"


def save_learned_skill(
    name: str,
    description: str,
    steps,
    *,
    when_to_use: str = "",
    keywords: list[str] | None = None,
    tools: list[str] | None = None,
    root: Path | None = None,
    builtin_root: Path | None = None,
) -> dict:
    """Write (or update) a learned skill. Returns {"id", "path", "updated", "version"}."""
    from server.services.skill_marketplace.manifest import ManifestError, validate_manifest
    from server.services.tool_runner.tool_registry import TOOL_REGISTRY

    root = root or USER_SKILLS_DIR
    builtin_root = builtin_root or BUILTIN_SKILLS_DIR
    sid = skill_id(name)
    if not sid:
        raise SkillWriteError("Give the skill a short name of at least 3 letters.")
    description = _clean(description, MAX_DESCRIPTION_CHARS)
    if not description:
        raise SkillWriteError("Give the skill a one-sentence description of what it does.")
    workflow = _steps(steps)
    if len(workflow) < 2:
        raise SkillWriteError("A skill needs at least 2 concrete steps.")
    if (builtin_root / sid).exists():
        raise SkillWriteError(f"A built-in skill is already called '{sid}'. Pick another name.")

    folder = root / sid
    existing: dict = {}
    if folder.exists():
        if not _is_learned(folder):
            raise SkillWriteError(f"An installed skill is already called '{sid}'. Pick another name.")
        existing = json.loads((folder / "skill.json").read_text(encoding="utf-8"))

    now = datetime.now(timezone.utc)
    manifest = {
        "id": sid,
        "name": _clean(name, 80),
        "description": description,
        "version": _bump(existing.get("version", "")) if existing else "0.1.0",
        "author": "luna",
        "tags": ["learned"],
        "permissions": [],
        # Only real tools; the permission gates still apply when the skill runs.
        "tools": [t for t in dict.fromkeys(tools or []) if t in TOOL_REGISTRY],
        "keywords": [k for k in dict.fromkeys(_clean(k, 40).lower() for k in (keywords or [])) if k][:MAX_KEYWORDS],
        "learned": True,
        "created_at": existing.get("created_at") or now.isoformat(),
        "updated_at": now.isoformat(),
    }
    try:
        validate_manifest(manifest)
    except ManifestError as e:
        raise SkillWriteError(str(e)) from e

    when = _clean(when_to_use, MAX_DESCRIPTION_CHARS) or description
    body = "\n".join([
        f"# {manifest['name']}",
        "",
        f"Use this skill for: {when}",
        "",
        "## Workflow",
        "",
        *[f"{i}. {step}" for i, step in enumerate(workflow, 1)],
        "",
        f"_Learned by Luna on {now.strftime('%Y-%m-%d')} (version {manifest['version']}). "
        "Edit or delete this folder to change it._",
        "",
    ])

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "skill.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    return {"id": sid, "path": str(folder), "updated": bool(existing), "version": manifest["version"]}

"""Learned skills: Luna saves a workflow that worked, and follows it next time."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401


class LearnedSkillTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name) / "user"
        self.builtin = Path(tmp.name) / "builtin"
        self.user.mkdir()
        (self.builtin / "research").mkdir(parents=True)
        for name, value in (("USER_SKILLS_DIR", self.user), ("BUILTIN_SKILLS_DIR", self.builtin)):
            p = mock.patch(f"server.services.skill_runtime.learned_skills.{name}", value)
            p.start()
            self.addCleanup(p.stop)

    def save(self, name="Book a padel court", **kw):
        from server.services.skill_runtime.learned_skills import save_learned_skill
        kw.setdefault("description", "Books a padel court at the club for a given day and time.")
        kw.setdefault("steps", ["Open the club site with open_website", "Pick the day and the time",
                                "Confirm the booking and read back the confirmation number"])
        return save_learned_skill(name, kw.pop("description"), kw.pop("steps"), **kw)

    def test_saved_skill_is_a_valid_skill_folder_that_discovery_finds(self) -> None:
        from server.services.skill_runtime import skill_manager
        from server.services.skill_marketplace.manifest import load_manifest

        saved = self.save(keywords=["Padel", "court"], tools=["open_website", "rm_rf"])
        folder = Path(saved["path"])
        manifest = load_manifest(folder)                       # passes marketplace validation
        self.assertEqual((saved["id"], manifest.version, manifest.author), ("book-a-padel-court", "0.1.0", "luna"))
        data = json.loads((folder / "skill.json").read_text(encoding="utf-8"))
        self.assertEqual(data["tools"], ["open_website"])       # unknown tools dropped
        self.assertEqual(data["keywords"], ["padel", "court"])
        self.assertTrue(data["learned"])
        body = (folder / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("1. Open the club site with open_website", body)
        self.assertIn("3. Confirm the booking", body)

        with mock.patch.object(skill_manager, "SKILL_DIRS", [self.user]):
            prompt = skill_manager.get_skills_prompt(message="book me a padel court for friday")
        self.assertIn("book-a-padel-court", prompt)
        self.assertIn("Pick the day and the time", prompt)

    def test_saving_again_updates_the_learned_skill_and_bumps_its_version(self) -> None:
        first = self.save()
        created = json.loads((Path(first["path"]) / "skill.json").read_text(encoding="utf-8"))["created_at"]
        second = self.save(steps="1. Open the club site\n2. Pick a court with lights\n3. Confirm")
        self.assertEqual((second["updated"], second["version"]), (True, "0.1.1"))
        data = json.loads((Path(second["path"]) / "skill.json").read_text(encoding="utf-8"))
        self.assertEqual(data["created_at"], created)
        self.assertIn("2. Pick a court with lights", (Path(first["path"]) / "SKILL.md").read_text(encoding="utf-8"))

    def test_never_overwrites_built_in_or_installed_skills(self) -> None:
        from server.services.skill_runtime.learned_skills import SkillWriteError

        with self.assertRaisesRegex(SkillWriteError, "built-in"):
            self.save(name="Research")
        installed = self.user / "trip-planner"
        installed.mkdir()
        (installed / "skill.json").write_text(json.dumps({"id": "trip-planner", "name": "Trip", "description": "x"}))
        with self.assertRaisesRegex(SkillWriteError, "installed"):
            self.save(name="Trip planner")
        self.assertEqual(json.loads((installed / "skill.json").read_text())["name"], "Trip")

    def test_rejects_skills_without_real_content(self) -> None:
        from server.services.skill_runtime.learned_skills import SkillWriteError

        with self.assertRaisesRegex(SkillWriteError, "name"):
            self.save(name="!!")
        with self.assertRaisesRegex(SkillWriteError, "2 concrete steps"):
            self.save(steps=["Just do it"])
        with self.assertRaisesRegex(SkillWriteError, "description"):
            self.save(description="   ")

    def test_tool_is_risky_and_runs_through_the_executor(self) -> None:
        from server.services.tool_runner.tool_registry import RiskLevel, get_tool
        from server.services.tool_runner import execute_tool_call

        self.assertEqual(get_tool("save_skill").risk, RiskLevel.RISKY)
        with mock.patch("server.services.access.audit_log.record_audit"):
            ok = asyncio.run(execute_tool_call({"tool": "save_skill", "args": {
                "name": "Weekly report", "description": "Writes the weekly status report.",
                "steps": ["Search Slack for this week's updates", "Draft the report in the workspace"]}}, None, 1))
            bad = asyncio.run(execute_tool_call({"tool": "save_skill", "args": {
                "name": "Weekly report", "description": "x", "steps": ["one step"]}}, None, 1))
        self.assertIn("Skill 'weekly-report' saved", ok)
        self.assertTrue(bad.startswith("failed:"))
        self.assertTrue((self.user / "weekly-report" / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main()

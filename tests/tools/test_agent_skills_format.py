"""Community skills in the Agent Skills format (SKILL.md with frontmatter) install and load like Luna's own."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

SKILL_MD = """---
name: pdf-tools
description: >
  Extract text and tables from PDF files,
  fill PDF forms and merge documents.
license: Apache-2.0
allowed-tools: Bash(python:*) Read WebFetch
metadata:
  author: example-org
  version: "1.2.0"
---

# PDF tools

1. Read the PDF with pdfplumber.
"""


class AgentSkillsFormatTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "src" / "pdf-tools"
        self.src.mkdir(parents=True)
        (self.src / "SKILL.md").write_text(SKILL_MD.replace("\n", "\r\n"), encoding="utf-8")   # CRLF too
        self.user = self.root / "user"
        self.builtin = self.root / "builtin"
        self.builtin.mkdir()
        for name, value in (("USER_SKILLS_DIR", self.user), ("BUILTIN_SKILLS_DIR", self.builtin)):
            p = mock.patch(f"server.services.skill_marketplace.installer.{name}", value)
            p.start()
            self.addCleanup(p.stop)

    def test_manifest_comes_from_frontmatter_and_tools_map_to_permissions(self) -> None:
        from server.services.skill_marketplace.manifest import load_manifest
        m = load_manifest(self.src)
        self.assertEqual((m.id, m.name, m.version, m.author, m.license),
                         ("pdf-tools", "Pdf Tools", "1.2.0", "example-org", "Apache-2.0"))
        self.assertEqual(m.description, "Extract text and tables from PDF files, fill PDF forms and merge documents.")
        self.assertEqual(m.permissions, ["shell", "filesystem", "web"])
        self.assertEqual(m.has_dangerous_permissions(), ["shell", "filesystem"])

    def test_install_asks_for_consent_then_writes_a_luna_manifest(self) -> None:
        from server.services.skill_marketplace.installer import InstallError, install_skill
        with self.assertRaises(InstallError):
            install_skill(str(self.src.parent))                      # shell + filesystem need consent
        result = install_skill(str(self.src.parent), confirm_dangerous=True)
        self.assertEqual(result.skill_id, "pdf-tools")
        meta = json.loads((self.user / "pdf-tools" / "skill.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["format"], "agentskills")

        from server.services.skill_runtime import skill_manager
        with mock.patch.object(skill_manager, "SKILL_DIRS", [self.user]):
            skill = skill_manager.list_skills()[0]
        self.assertEqual(skill["id"], "pdf-tools")
        self.assertNotIn("allowed-tools", skill["body"])             # frontmatter isn't sent to the model
        self.assertTrue(skill["body"].startswith("# PDF tools"))

    def test_skill_md_without_a_manifest_loads_from_frontmatter(self) -> None:
        from server.services.skill_runtime import skill_manager
        with mock.patch.object(skill_manager, "SKILL_DIRS", [self.src.parent]):
            skill = skill_manager.list_skills()[0]
        self.assertEqual((skill["id"], skill["name"]), ("pdf-tools", "pdf-tools"))
        self.assertIn("fill PDF forms", skill["description"])

    def test_github_paths_point_at_one_skill_inside_a_repo(self) -> None:
        from server.services.skill_marketplace import installer
        cloned = []

        def fake_clone(url, dest, branch=""):
            cloned.append((url, branch))
            (dest / "skills" / "pdf-tools").mkdir(parents=True)
            (dest / "skills" / "pdf-tools" / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")

        with mock.patch.object(installer, "_git_clone", side_effect=fake_clone):
            a = installer.install_skill("github:example/skills/skills/pdf-tools", confirm_dangerous=True)
            b = installer.install_skill("https://github.com/example/skills/tree/main/skills/pdf-tools",
                                        confirm_dangerous=True, overwrite=True)
            with self.assertRaises(installer.InstallError):
                installer.install_skill("github:example/skills/../../etc", confirm_dangerous=True)
        self.assertEqual((a.skill_id, b.skill_id), ("pdf-tools", "pdf-tools"))
        self.assertEqual(cloned[:2], [("https://github.com/example/skills.git", ""),
                                      ("https://github.com/example/skills.git", "main")])


class DoctorTests(unittest.TestCase):
    def test_half_set_up_channel_fails_and_open_strangers_warn(self) -> None:
        import asyncio

        from server.services.diagnostics import doctor
        from server.services.access import sandbox
        from server.config import settings

        async def no():
            return False

        values = {"telegram_bot_token": "t", "telegram_webhook_secret": "", "whatsapp_access_token": "",
                  "signal_api_url": "", "discord_bot_token": "", "slack_bot_token": "",
                  "channel_owner_ids": "", "channel_stranger_mode": "chat", "luna_variant": "personal",
                  "github_token": "", "github_webhook_secret": ""}
        with mock.patch.multiple(settings, **values), mock.patch.object(sandbox, "docker_available", side_effect=no):
            checks = asyncio.run(doctor.check_channels())
        by_status = {c.status: c.message for c in checks}
        self.assertIn("Telegram is half set up", by_status["fail"])
        self.assertEqual([c.message for c in checks if c.status == "warn"], [])   # nothing active yet

        values["telegram_webhook_secret"] = "s"
        with mock.patch.multiple(settings, **values), mock.patch.object(sandbox, "docker_available", side_effect=no):
            warnings = [c.message for c in asyncio.run(doctor.check_channels()) if c.status == "warn"]
        self.assertTrue(any("channel_owner_ids is empty" in w for w in warnings))
        self.assertTrue(any("Any stranger can chat" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()

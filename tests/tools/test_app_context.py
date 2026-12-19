"""Keyword routing looks at the user's own words, not camera notes appended to the message."""
import unittest

from tests.tools import _bootstrap  # noqa: F401

CAMERA = ("\n\n[Background from the live camera; the attached photo is what it sees now.]\n"
          "(Presence from the camera: the user has been in front of the camera since 04:03 AM.)\n"
          "(Surroundings memory: the white shelf changed place; recent events: the user touched the repo box.)\n\n"
          "[Answer like JARVIS: only what was asked …]")


class OwnWordsTests(unittest.TestCase):
    def test_strips_camera_background(self) -> None:
        from server.services.chat_pipeline.app_context import own_words

        self.assertEqual(own_words("Anything changed?" + CAMERA), "Anything changed?")
        self.assertEqual(own_words("Anything changed?"), "Anything changed?")
        self.assertEqual(own_words(""), "")
        self.assertEqual(own_words("What is this?\n\n[Asked through the live camera; old marker]"), "What is this?")

    def test_camera_notes_do_not_trigger_github(self) -> None:
        from server.services.chat_pipeline.app_context import own_words
        from server.services.chat_pipeline.stage_dispatch import _GITHUB_INTENT_RE, _looks_like_github_question

        full = "Anything changed?" + CAMERA
        self.assertTrue(_looks_like_github_question(full))                  # the bug: notes say "user" + "changed"
        mine = own_words(full)
        self.assertFalse(bool(_GITHUB_INTENT_RE.search(mine)) and _looks_like_github_question(mine))

    def test_real_github_questions_still_route(self) -> None:
        from server.services.chat_pipeline.app_context import own_words
        from server.services.chat_pipeline.stage_dispatch import _looks_like_github_question

        self.assertTrue(_looks_like_github_question(own_words("Any new PRs on my repo?" + CAMERA)))

    def test_tool_selection_ignores_the_notes(self) -> None:
        from server.services.agent_loop.tool_selection import select_tools
        from server.services.chat_pipeline.app_context import own_words

        msg = "What's 15 times 4?" + CAMERA.replace("repo box", "spotify speaker and the email printer")
        self.assertEqual(select_tools(own_words(msg)), select_tools("What's 15 times 4?"))


if __name__ == "__main__":
    unittest.main()

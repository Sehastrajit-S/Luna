"""Questions on the camera page (server/services/perception/camera_answers.py) and several cameras at once (vision_detect.leads)."""
import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.perception import camera_answers as ca

MARK = ca.CAMERA_MARK + "; the photo]\n(People recognized by face in view: Asha.)\n"


class KindTests(unittest.TestCase):
    def test_sorting(self) -> None:
        for want, texts in {
            "answer": ["what am I holding", "what is this", "how do I look", "read this for me", "how many fingers am I holding up", "what do you see"],
            "act": ["add this to my shopping list", "how much does this cost", "search for this product"],
            "none": ["what's the weather this week", "play that song", "do you see my emails", "what does that mean", "what devices can you see",
                     "tell me a joke", "show me the latest AI news"],
        }.items():
            for text in texts:
                self.assertEqual(ca.kind(text + MARK), want, text)

    def test_follow_up_only_right_after_a_camera_answer(self) -> None:
        self.assertEqual(ca.kind("and the other one?" + MARK, 901), "none")
        with mock.patch.dict(ca._answered, {901: ca.time.monotonic()}):
            self.assertEqual(ca.kind("and the other one?" + MARK, 901), "answer")


class HandleTests(unittest.TestCase):
    def _ctx(self, text):
        return SimpleNamespace(user_message=text + MARK, attachment_ids=["a" * 32], conv=SimpleNamespace(id=902), db=None, user_msg_obj=SimpleNamespace(id=1),
                               small_talk=False, dispatched=False, tool_succeeded=False)

    def test_answers_from_the_photo_in_one_step(self) -> None:
        ctx = self._ctx("what am I holding")
        ask = mock.AsyncMock(return_value="A blue mug.")
        with mock.patch.object(ca, "_ask", ask), mock.patch("server.services.perception.scan_tasks.image_bytes", return_value=b"x"):
            self.assertTrue(asyncio.run(ca.handle(ctx)))
        self.assertEqual((ctx.full_response, ask.await_count), ("A blue mug.", 1))
        self.assertIn("Asha", ask.await_args.args[1])
        self.assertNotIn("Background", ask.await_args.args[1])

    def test_other_questions_leave_the_photo_out(self) -> None:
        ctx = self._ctx("what's the capital of France")
        with mock.patch.object(ca, "_ask", mock.AsyncMock(side_effect=AssertionError)):
            self.assertFalse(asyncio.run(ca.handle(ctx)))
        self.assertEqual(ctx.attachment_ids, [])

    def test_a_model_that_is_down_is_said(self) -> None:
        ctx = self._ctx("what is this")
        with mock.patch.object(ca, "_ask", mock.AsyncMock(side_effect=RuntimeError("no model"))), \
                mock.patch("server.services.perception.scan_tasks.image_bytes", return_value=b"x"):
            self.assertTrue(asyncio.run(ca.handle(ctx)))
        self.assertIn("couldn't look", ctx.full_response)
        self.assertFalse(ctx.tool_succeeded)

    def test_upload_from_the_camera_page_skips_description_and_ocr(self) -> None:
        from PIL import Image
        from server.services.files import service
        out = io.BytesIO()
        Image.new("RGB", (64, 48)).save(out, "JPEG")
        with mock.patch.object(service, "_vision_describe", mock.AsyncMock(side_effect=AssertionError)), \
                mock.patch("server.services.files.ocr.ocr_image", side_effect=AssertionError):
            doc = asyncio.run(service._describe_image(out.getvalue(), ".jpg", False, False))
        self.assertEqual((doc.sections, doc.overview), ([], "Image, 64×48px"))


class SharingTests(unittest.TestCase):
    def test_one_camera_leads_until_another_is_talked_to(self) -> None:
        from server.services.perception import vision_detect as vd
        with mock.patch.dict(vd._lead, {"camera": "", "until": 0.0}):
            self.assertTrue(vd.leads("ipad"))
            self.assertFalse(vd.leads("phone"))
            self.assertTrue(vd.leads("phone", claim=True))
            self.assertFalse(vd.leads("ipad"))

    def test_labels_skip_while_someone_talks(self) -> None:
        from server.services.llm import gpu_priority as gp

        async def go():
            with mock.patch.object(gp, "_free_vision", mock.AsyncMock()) as free:
                async with gp.chat_turn(keep_vision=True):
                    during = gp.camera_may_run()
                await asyncio.sleep(0)
                kept = free.await_count
                async with gp.chat_turn():
                    await asyncio.sleep(0)
                return during, kept, free.await_count, gp.camera_may_run()
        with mock.patch.object(gp, "_last_model_end", 0.0), mock.patch.object(gp, "_last_end", 0.0):
            self.assertEqual(asyncio.run(go()), (False, 0, 1, False))


if __name__ == "__main__":
    unittest.main()

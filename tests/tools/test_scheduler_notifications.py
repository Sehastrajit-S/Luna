"""Desktop toast notifications must not crash scheduler jobs off Windows."""
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.scheduler import notifications


class SendWindowsNotificationTests(unittest.TestCase):
    def test_non_windows_is_a_noop(self):
        with mock.patch.object(notifications.platform, "system", return_value="Linux"), \
                mock.patch.object(notifications.subprocess, "Popen") as popen:
            notifications.send_windows_notification("Luna", "You have overdue tasks: x")
        popen.assert_not_called()

    def test_missing_create_no_window_does_not_raise(self):
        # Linux's subprocess module has no CREATE_NO_WINDOW; the scheduler job
        # used to die with AttributeError before queueing the proactive message.
        with mock.patch.object(notifications.platform, "system", return_value="Linux"):
            notifications.send_windows_notification("Luna", "hello")

    def test_windows_launches_hidden_powershell(self):
        with mock.patch.object(notifications.platform, "system", return_value="Windows"), \
                mock.patch.object(notifications.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                mock.patch.object(notifications.subprocess, "Popen") as popen:
            notifications.send_windows_notification("Luna", 'say "hi"\nthere')
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0][0], "powershell")
        self.assertIn("say 'hi' there", args[0][-1])
        self.assertEqual(kwargs["creationflags"], 0x08000000)


if __name__ == "__main__":
    unittest.main()

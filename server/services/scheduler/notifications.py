"""Windows toast notifications and shared proactive message queue."""
import platform
import subprocess
import time


def send_windows_notification(title: str, message: str):
    """Send a Windows balloon/toast notification via PowerShell.

    No-op on other platforms (e.g. the Linux server), where there is no
    desktop to notify and subprocess has no CREATE_NO_WINDOW.
    """
    if platform.system() != "Windows":
        return
    safe_msg = message.replace('"', "'").replace("\n", " ")
    safe_title = title.replace('"', "'")
    script = f"""
Add-Type -AssemblyName System.Windows.Forms
$global:balloon = New-Object System.Windows.Forms.NotifyIcon
$path = (Get-Process -id $pid).Path
$balloon.Icon = [System.Drawing.Icon]::ExtractAssociatedIcon($path)
$balloon.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::None
$balloon.BalloonTipText = "{safe_msg}"
$balloon.BalloonTipTitle = "{safe_title}"
$balloon.Visible = $true
$balloon.ShowBalloonTip(8000)
Start-Sleep -Seconds 9
$balloon.Dispose()
"""
    subprocess.Popen(
        ["powershell", "-WindowStyle", "Hidden", "-Command", script],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


class ProactiveQueue:
    """Messages Luna wants to say without being asked.

    Each message is only worth saying close to when it was written: while no
    window is open nothing reads the queue, and handing over hours of saved
    check-ins at once is a flood, not a heads-up. So messages expire after
    ``max_age`` seconds, a message already waiting is not queued twice, and
    only the newest ``limit`` are kept.
    """

    def __init__(self, max_age: float = 600, limit: int = 3):
        self.max_age = max_age
        self.limit = limit
        self._items: list[tuple[float, str]] = []

    def _fresh(self) -> list[tuple[float, str]]:
        cutoff = time.time() - self.max_age
        self._items = [(t, m) for t, m in self._items if t >= cutoff][-self.limit:]
        return self._items

    def append(self, message: str) -> None:
        if not message:
            return
        key = " ".join(str(message).lower().split())
        self._items = [(t, m) for t, m in self._fresh()
                       if " ".join(m.lower().split()) != key]
        self._items.append((time.time(), str(message)))
        self._fresh()

    def pop(self, index: int = 0) -> str:
        return self._fresh().pop(index)[1]

    def clear(self) -> None:
        self._items = []

    def __len__(self) -> int:
        return len(self._fresh())

    def __bool__(self) -> bool:
        return bool(self._fresh())

    def __iter__(self):
        return iter([m for _, m in self._fresh()])


# Shared queue so the chat router can pick up proactive messages
proactive_queue = ProactiveQueue()

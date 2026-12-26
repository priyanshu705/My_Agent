"""Background work of the running server: show due reminders on the PC when no page is open, and make the daily backup."""

import logging
import os
import platform
import subprocess
import threading
import time

from . import backup, memory_tools as mem

log = logging.getLogger("agent")

# A normal Windows notification. The text comes in through the environment and is added as a text node, so nothing in a
# reminder can ever be read as PowerShell or XML.
_TOAST = """
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode($env:AGENT_TOAST_TITLE)) | Out-Null
$t.Item(1).AppendChild($x.CreateTextNode($env:AGENT_TOAST_TEXT)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(text: str, title: str = "Reminder") -> bool:
    """Show a message on the PC screen. Falls back to a plain message box when notifications do not work."""
    if platform.system() != "Windows":
        return False
    env = {**os.environ, "AGENT_TOAST_TITLE": title, "AGENT_TOAST_TEXT": text[:300]}
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _TOAST], env=env, capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            return True
        log.warning("notification failed: %s", r.stderr.decode(errors="replace")[:200])
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("notification failed: %s", type(e).__name__)
    import ctypes
    threading.Thread(target=lambda: ctypes.windll.user32.MessageBoxW(0, text[:300], title, 0x40040), daemon=True).start()  # info, on top
    return True


def tick() -> None:
    if platform.system() == "Windows" and os.getenv("REMINDER_POPUPS", "1") != "0":
        for text in mem.claim_unseen():
            notify(text)
    backup.daily()


def _loop() -> None:
    while True:
        try:
            tick()
        except Exception:  # one bad round must not stop all later reminders
            log.exception("reminder check failed")
        time.sleep(20)


def start() -> None:
    threading.Thread(target=_loop, daemon=True, name="reminders").start()

"""Small shared helpers: local time in the user's timezone, atomic JSON file writes and a sliding-window rate limiter."""

import os
import tempfile
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def tz() -> ZoneInfo:
    """The user's timezone from TIMEZONE (default Asia/Kolkata). A wrong name falls back to India time."""
    try:
        return ZoneInfo(os.getenv("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Asia/Kolkata")


def local_now() -> datetime:
    """Wall-clock time in the user's timezone, without tzinfo, so it compares with the 'YYYY-MM-DD HH:MM' strings we store.

    The AI resolves "5 baje" using TIMEZONE (see the system prompt), so reminders must be checked in the same timezone,
    not in whatever timezone the PC clock happens to use.
    """
    return datetime.now(tz()).replace(tzinfo=None)


def atomic_write(path: Path, text: str) -> None:
    """Write text so readers never see a half-written file (temp file + atomic replace)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class RateLimiter:
    """Allow at most `limit` hits per `window` seconds for each key."""

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 5000:  # forget idle keys
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - window]:
                    self._hits.pop(k, None)
            return True

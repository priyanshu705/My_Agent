"""Small shared helpers: local time in the user's timezone, atomic JSON file writes and a sliding-window rate limiter."""

import copy
import json
import logging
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


_file_lock = threading.RLock()
_warnings: list[str] = []


def _parse(path: Path, kind: type):
    """The file's content, or None when it is damaged. A file that cannot be opened raises OSError: that is not damage."""
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        return None
    return data if isinstance(data, kind) else None


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def read_json(path: Path, default):
    """Load a data file. A damaged file is never treated as empty: it is set aside as <name>.corrupt-<time>, the backup
    is restored, and the user is told (see pop_warnings)."""
    path = Path(path)
    with _file_lock:
        if not path.exists():
            return copy.deepcopy(default)
        data = _parse(path, type(default))
        if data is not None:
            return data
        bad = path.with_name(f"{path.name}.corrupt-{datetime.now():%Y%m%d-%H%M%S-%f}")
        os.replace(path, bad)
        bak = backup_path(path)
        data = _parse(bak, type(default)) if bak.exists() else None
        if data is not None:
            atomic_write(path, bak.read_text(encoding="utf-8"))
            msg = f"The saved file {path.name} was damaged, so I restored its backup. The damaged copy is kept as {bad.name}."
        else:
            data = copy.deepcopy(default)
            msg = f"The saved file {path.name} was damaged and had no usable backup, so it starts empty. The damaged copy is kept as {bad.name}."
        logging.getLogger("agent").error(msg)
        _warnings.append(msg)
        return data


def write_json(path: Path, data, indent: int | None = 2) -> None:
    """Save a data file and an identical backup next to it. Same content on purpose: something the user deleted must not
    live on in an older backup."""
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    with _file_lock:
        atomic_write(Path(path), text)
        atomic_write(backup_path(Path(path)), text)


def pop_warnings() -> list[str]:
    """Messages about damaged files that the user has not seen yet."""
    with _file_lock:
        out, _warnings[:] = list(_warnings), []
    return out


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

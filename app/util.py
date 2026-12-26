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


class BodyLimit:
    """Refuse request bodies that are too large by counting what really arrives. The Content-Length header alone can be
    missing (chunked uploads) or wrong."""

    def __init__(self, app, limits: dict[str, int], default: int):
        self.app, self.limits, self.default = app, limits, default

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        limit, body, more = self.limits.get(scope["path"], self.default), b"", True
        while more:
            msg = await receive()
            if msg["type"] != "http.request":  # the client went away
                return
            body, more = body + msg.get("body", b""), msg.get("more_body", False)
            if len(body) > limit:
                await send({"type": "http.response.start", "status": 413, "headers": [(b"content-type", b"application/json")]})
                return await send({"type": "http.response.body", "body": b'{"detail": "Request too large"}'})
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await self.app(scope, replay, send)


def setup_logging() -> None:
    """Also keep problems in data/agent.log (3 files of 1 MB at most): with autostart there is no window to see them in."""
    from logging.handlers import RotatingFileHandler
    folder = Path(__file__).resolve().parent.parent / "data"
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(folder / "agent.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8", delay=True)
    except OSError:
        return
    h.setLevel(logging.WARNING)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(h)


class DataLock:
    """One lock for everything in data/, across threads AND across programs: run.bat and run_agent.bat can run together,
    and without it one would overwrite what the other just saved. Hold it from loading a file until it is saved.
    Windows and Linux release it by themselves if a program crashes."""

    def __init__(self, path: Path):
        self.path, self._thread, self._depth, self._fd = Path(path), threading.RLock(), 0, None

    def __enter__(self):
        self._thread.acquire()
        try:
            if self._depth == 0:
                self._fd = self._acquire()
            self._depth += 1
        except BaseException:
            self._thread.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self._depth -= 1
            if self._depth == 0:
                fd, self._fd = self._fd, None
                self._unlock(fd)
        finally:
            self._thread.release()

    def _acquire(self, timeout: float = 30.0) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        end = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except OSError:
                if time.monotonic() > end:
                    os.close(fd)
                    raise TimeoutError("Another agent program is holding the data files. Close it and try again.")
                time.sleep(0.01)

    @staticmethod
    def _unlock(fd: int) -> None:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)  # on Linux closing releases the lock


data_lock = DataLock(Path(__file__).resolve().parent.parent / "data" / ".lock")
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
    with data_lock:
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
    with data_lock:
        atomic_write(Path(path), text)
        atomic_write(backup_path(Path(path)), text)


def pop_warnings() -> list[str]:
    """Messages about damaged files that the user has not seen yet."""
    with data_lock:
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

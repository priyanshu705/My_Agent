"""UI support: chat history, dashboard data, live tool activity, and PIN login for phone access.

Nothing here is an AI tool. It only feeds the web UI in web/.
"""

import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from . import memory_tools as mem
from .pages import LOGIN_HTML

from .util import RateLimiter, atomic_write, data_lock, local_now, read_json, write_json

ROOT = Path(__file__).resolve().parent.parent
HISTORY_FILE = ROOT / "data" / "chat_history.json"
router = APIRouter()
_lock = data_lock
_token_lock = threading.Lock()

MAX_SESSIONS = 50
MAX_MESSAGES = 300


# ---------------------------------------------------------------- chat history

def _load() -> dict:
    db = read_json(HISTORY_FILE, {"sessions": {}})
    db.setdefault("sessions", {})
    return db


def _save(db: dict) -> None:
    write_json(HISTORY_FILE, db, indent=None)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def record(session_id: str, user_text: str | None, result: dict) -> None:
    """Store one exchange (called from main.py after the agent answers)."""
    with _lock:
        db = _load()
        s = db["sessions"].setdefault(session_id, {"title": "", "created": _now(), "messages": []})
        if user_text:
            s["messages"].append({"role": "user", "text": user_text, "at": _now()})
            if not s["title"]:
                s["title"] = user_text[:48]
        s["messages"].append({
            "role": "bot", "text": result.get("reply", ""), "at": _now(),
            "actions": [{"tool": a.get("tool"), "result": str(a.get("result", ""))[:300]}
                        for a in result.get("actions", [])],
            "confirm": result.get("confirm"),
        })
        s["messages"] = s["messages"][-MAX_MESSAGES:]
        s["updated"] = _now()
        if len(db["sessions"]) > MAX_SESSIONS:
            oldest = sorted(db["sessions"], key=lambda k: db["sessions"][k].get("updated", ""))
            for k in oldest[: len(db["sessions"]) - MAX_SESSIONS]:
                db["sessions"].pop(k, None)
        _save(db)


@router.get("/api/sessions")
def sessions():
    db = _load()["sessions"]
    rows = [{"id": k, "title": v.get("title") or "Nayi chat", "updated": v.get("updated", v.get("created", "")),
             "count": len(v.get("messages", []))} for k, v in db.items()]
    rows.sort(key=lambda r: r["updated"], reverse=True)
    return {"sessions": rows}


def _check_sid(sid: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid):
        raise HTTPException(400, "Invalid session id")
    return sid


on_delete = None  # set by main.py: called with the id of a deleted chat
pending_provider = None  # set by main.py: session id -> the question still waiting for confirm/cancel, or None


@router.get("/api/sessions/{sid}")
def session_messages(sid: str):
    _check_sid(sid)
    s = _load()["sessions"].get(sid)
    return {"id": sid, "messages": s["messages"] if s else [],
            "pending": pending_provider(sid) if pending_provider else None}


@router.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    _check_sid(sid)
    with _lock:
        db = _load()
        db["sessions"].pop(sid, None)
        _save(db)
    if on_delete:
        on_delete(sid)  # the running agent must not keep a deleted chat in its memory
    return {"ok": True}


def recent_messages(sid: str, limit: int = 20) -> list[dict]:
    """The last stored messages of a chat, so the agent still knows the conversation after a restart."""
    s = _load()["sessions"].get(sid) or {}
    return [{"role": m["role"], "text": m["text"]} for m in s.get("messages", [])[-limit:] if m.get("text")]


def clear_messages(sid: str) -> None:
    with _lock:
        db = _load()
        if sid in db["sessions"]:
            db["sessions"][sid]["messages"] = []
            _save(db)


# ---------------------------------------------------------------- live activity

_activity = {"tool": "", "args": {}, "since": 0.0}


def install_activity_hook(agent) -> None:
    """Wrap agent._execute so the UI can show which tool is running right now."""
    original = getattr(agent, "_execute", None)
    if not original or getattr(agent, "_hooked", False):
        return

    def wrapped(call):
        _activity.update(tool=getattr(call, "name", ""), args=dict(getattr(call, "args", None) or {}),
                         since=time.time())
        try:
            return original(call)
        finally:
            _activity.update(tool="", args={}, since=0.0)

    agent._execute = wrapped
    agent._hooked = True


@router.get("/api/activity")
def activity():
    return {"tool": _activity["tool"], "args": _activity["args"],
            "seconds": round(time.time() - _activity["since"], 1) if _activity["since"] else 0}


# ---------------------------------------------------------------- dashboard data

def _google_ok() -> bool:
    try:
        from .google_tools import is_connected
        return is_connected()
    except Exception:
        return False


def _battery():
    try:
        import psutil
        b = psutil.sensors_battery()
        return {"percent": round(b.percent), "plugged": bool(b.power_plugged)} if b else None
    except Exception:
        return None


@router.get("/api/dashboard/local")
def dash_local():
    db = mem._load()
    now = local_now().strftime("%Y-%m-%d %H:%M")
    todos = [{"i": i, **t} for i, t in enumerate(db.get("todos", []))]
    notes = [{"i": i, **n} for i, n in enumerate(db.get("notes", []))][-12:][::-1]
    reminders = sorted([{"i": i, **r} for i, r in enumerate(db.get("reminders", [])) if not r.get("fired")], key=lambda r: r["due"])
    return {
        "todos": todos, "notes": notes, "reminders": reminders, "now": now,
        "status": {
            "google": _google_ok(),
            "whatsapp": (ROOT / "data" / "wa_profile").exists(),
            "battery": _battery(),
        },
    }


@router.get("/api/memory")
def memory_overview():
    """What the assistant remembers: facts, the booking profile and summaries of past chats, plus counts.
    Same shape on the cloud backend, so one Memory page works with both."""
    from . import daily_tools
    db = mem._load()
    todos = db.get("todos", [])
    facts = db.get("facts", [])
    return {
        "editable": True,
        "facts": [{"id": i, "text": f} for i, f in enumerate(facts)],
        "summaries": [{"id": i, "text": x["text"], "at": x.get("at", "")} for i, x in enumerate(db.get("summaries", []))][::-1],
        "profile": {k: v for k, v in daily_tools._load_profile().items() if k in daily_tools.PROFILE_FIELDS},
        "profile_fields": daily_tools.PROFILE_FIELDS,
        "counts": {"notes": len(db.get("notes", [])), "todos_open": sum(1 for t in todos if not t.get("done")), "facts": len(facts)},
    }


class FactIn(BaseModel):
    text: str = Field(max_length=300)
    expect: str = Field(default="", max_length=300)  # the text the UI saw, so a stale page never changes the wrong fact


class SnoozeIn(BaseModel):
    minutes: int = Field(default=10, ge=1, le=7 * 24 * 60)


class ProfileIn(BaseModel):
    field: str = Field(max_length=40)
    value: str = Field(default="", max_length=200)


def _check(items: list, i: int, expect: str, key: str | None = None):
    """Index i must exist and, when the UI says what it saw there, still hold that text (else 409: reload)."""
    if not 0 <= i < len(items):
        raise HTTPException(404, "That item no longer exists. Reload the page.")
    current = items[i][key] if key else items[i]
    if expect and current != expect:
        raise HTTPException(409, "This list changed in the meantime. Reload the page and try again.")


@router.post("/api/facts")
def fact_add(body: FactIn):
    if not body.text.strip():
        raise HTTPException(400, "empty")
    return {"ok": True, "message": mem.remember_fact(body.text)}


@router.post("/api/facts/{i}")
def fact_edit(i: int, body: FactIn):
    text = " ".join(body.text.split())
    if not text:
        raise HTTPException(400, "empty")
    with mem._lock:
        db = mem._load()
        _check(db.get("facts", []), i, body.expect)
        db["facts"][i] = text
        mem._save(db)
    return {"ok": True}


@router.delete("/api/facts/{i}")
def fact_delete(i: int, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db.get("facts", []), i, expect)
        db["facts"].pop(i)
        mem._save(db)
    return {"ok": True}


@router.delete("/api/notes/{i}")
def note_delete(i: int, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db["notes"], i, expect, "text")
        db["notes"].pop(i)
        mem._save(db)
    return {"ok": True}


@router.delete("/api/todos/{i}")
def todo_delete(i: int, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db["todos"], i, expect, "task")
        db["todos"].pop(i)
        mem._save(db)
    return {"ok": True}


@router.post("/api/todos/clear_done")
def todo_clear_done():
    return {"ok": True, "message": mem.delete_todo(clear_done=True)}


@router.delete("/api/reminders/{i}")
def reminder_delete(i: int, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db["reminders"], i, expect, "text")
        db["reminders"].pop(i)
        mem._save(db)
    return {"ok": True}


@router.post("/api/reminders/{i}/snooze")
def reminder_snooze(i: int, body: SnoozeIn, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db["reminders"], i, expect, "text")
        due = local_now() + timedelta(minutes=body.minutes)
        db["reminders"][i].update(due=due.strftime("%Y-%m-%d %H:%M"), fired=False)
        mem._save(db)
    return {"ok": True, "message": f"Moved to {due:%I:%M %p}."}


@router.post("/api/profile")
def profile_set(body: ProfileIn):
    from . import daily_tools
    msg = daily_tools.save_profile(body.field, body.value)
    if not msg.startswith(("Saved", "Removed")):
        raise HTTPException(400, msg)
    return {"ok": True, "message": msg}


@router.delete("/api/summaries")
def summaries_clear():
    with mem._lock:
        db = mem._load()
        db["summaries"] = []
        mem._save(db)
    return {"ok": True}


@router.delete("/api/summaries/{i}")
def summary_delete(i: int):
    with mem._lock:
        db = mem._load()
        _check(db.get("summaries", []), i, "")
        db["summaries"].pop(i)
        mem._save(db)
    return {"ok": True}


_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: int, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


@router.get("/api/dashboard/calendar")
def dash_calendar():
    if not _google_ok():
        return {"connected": False, "events": []}

    def fetch():
        from .google_tools import _events_between, tz
        start = datetime.now(tz()).replace(hour=0, minute=0, second=0, microsecond=0)
        out = []
        for e in _events_between(start, start + timedelta(days=3), 25):
            s = e.get("start", {})
            if "dateTime" in s:
                st = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")).astimezone(tz())
                en = datetime.fromisoformat(e["end"]["dateTime"].replace("Z", "+00:00")).astimezone(tz())
                out.append({"title": e.get("summary", "(no title)"), "day": st.strftime("%a %d %b"),
                            "time": f"{st:%I:%M %p} - {en:%I:%M %p}", "location": e.get("location", "")})
            else:
                d = datetime.strptime(s["date"], "%Y-%m-%d")
                out.append({"title": e.get("summary", "(no title)"), "day": d.strftime("%a %d %b"),
                            "time": "All day", "location": e.get("location", "")})
        return {"connected": True, "events": out}

    try:
        return _cached("cal", 60, fetch)
    except Exception as e:
        return {"connected": True, "events": [], "error": str(e)}


@router.get("/api/dashboard/mail")
def dash_mail():
    if not _google_ok():
        return {"connected": False, "mails": []}

    def fetch():
        import re
        from .google_tools import _gmail, _header
        g = _gmail()
        res = g.users().messages().list(userId="me", q="is:unread in:inbox", maxResults=8).execute()
        mails = []
        for m in res.get("messages", []):
            msg = g.users().messages().get(userId="me", id=m["id"], format="metadata",
                                           metadataHeaders=["From", "Subject", "Date"]).execute()
            sender = re.sub(r"\s*<.*?>", "", _header(msg, "From")).strip('" ')
            mails.append({"from": sender, "subject": _header(msg, "Subject") or "(no subject)",
                          "snippet": msg.get("snippet", "")[:120]})
        return {"connected": True, "mails": mails}

    try:
        return _cached("mail", 60, fetch)
    except Exception as e:
        return {"connected": True, "mails": [], "error": str(e)}


class TextIn(BaseModel):
    text: str = Field(max_length=5000)


class ReminderIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    minutes: int = Field(default=10, ge=1, le=60 * 24 * 366)


@router.post("/api/todos")
def todo_add(body: TextIn):
    if not body.text.strip():
        raise HTTPException(400, "empty")
    mem.add_todo(body.text.strip())
    return {"ok": True}


@router.post("/api/todos/{i}/toggle")
def todo_toggle(i: int, expect: str = ""):
    with mem._lock:
        db = mem._load()
        _check(db["todos"], i, expect, "task")
        db["todos"][i]["done"] = not db["todos"][i]["done"]
        mem._save(db)
    return {"ok": True}


@router.post("/api/notes")
def note_add(body: TextIn):
    if not body.text.strip():
        raise HTTPException(400, "empty")
    mem.add_note(body.text.strip())
    return {"ok": True}


@router.post("/api/reminders")
def reminder_add(body: ReminderIn):
    return {"message": mem.add_reminder(body.text.strip(), minutes_from_now=max(1, body.minutes))}


# ---------------------------------------------------------------- remote access (PIN + token)
# The PC itself is always allowed. Everyone else (phone on Wi-Fi, or the Vercel UI through a
# Cloudflare tunnel) must log in with ACCESS_PIN and then send the token it gets back.

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
TOKEN_FILE = ROOT / "data" / "auth_tokens.json"
TOKEN_DAYS = 30
MIN_PIN_LEN = 6
_fails: dict[str, tuple[int, float, int]] = {}  # ip -> (count, locked_until, strikes)
_tokens: dict[str, float] | None = None
LOGIN_WINDOW, LOGIN_PER_IP, LOGIN_TOTAL = 900, 10, 40  # tries in 15 minutes: from one address, and from everywhere together
_tries = RateLimiter()  # counts before the PIN is looked at, so simultaneous guesses cannot slip past


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return ""


def _pin() -> str:
    return os.getenv("ACCESS_PIN", "").strip()


def allowed_origins() -> list[str]:
    """Other web pages that may call this PC, from ALLOWED_ORIGINS. None by default, and they always need a login."""
    raw = os.getenv("ALLOWED_ORIGINS", "")
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def tunnel_url() -> str:
    f = ROOT / "data" / "tunnel_url.txt"
    try:
        return f.read_text(encoding="utf-8").strip() if f.exists() else ""
    except OSError:
        return ""


def _load_tokens() -> dict[str, float]:
    global _tokens
    if _tokens is None:
        try:
            _tokens = {k: float(v) for k, v in json.loads(TOKEN_FILE.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError):
            _tokens = {}
    now = time.time()
    for k in [k for k, v in _tokens.items() if v < now]:
        _tokens.pop(k, None)
    return _tokens


def _save_tokens() -> None:
    try:
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(TOKEN_FILE, json.dumps(_tokens or {}))
    except OSError:
        pass


def _valid_token(tok: str) -> bool:
    if not tok:
        return False
    with _token_lock:
        for k, exp in _load_tokens().items():
            if hmac.compare_digest(k, tok) and exp > time.time():
                return True
    return False


def client_ip(request: Request) -> str:
    """Real client address. Forwarding headers are trusted only when the connection comes from this PC
    (the tunnel program), otherwise anyone could send a fake header to dodge the login lockout and rate limits."""
    peer = request.client.host if request.client else "?"
    if peer not in LOCAL_HOSTS:
        return peer
    h = request.headers
    xff = [x.strip() for x in (h.get("x-forwarded-for") or "").split(",") if x.strip()]
    return h.get("cf-connecting-ip") or (xff[-1] if xff else "") or peer


def _own_page(request: Request) -> bool:
    """True when the request is for localhost by name and does not come from another website's page. Without this, a
    website open in the PC's browser (or a domain it points at 127.0.0.1) would be let in as the user."""
    host = request.headers.get("host", "")
    try:
        name = urlsplit("//" + host).hostname
    except ValueError:
        return False
    origin = request.headers.get("origin")
    return name in LOCAL_HOSTS and (origin is None or origin in (f"http://{host}", f"https://{host}"))


def is_local(request: Request) -> bool:
    """The user on this PC, on the app's own page: the only case that needs no login."""
    host = request.client.host if request.client else ""
    proxied = any(h in request.headers for h in ("x-forwarded-for", "cf-connecting-ip", "x-real-ip", "cf-ray"))
    return host in LOCAL_HOSTS and not proxied and _own_page(request)


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("agent_auth", "")


def lan_http_allowed() -> bool:
    return os.getenv("ALLOW_LAN_HTTP", "0") == "1"


async def guard(request: Request, call_next):
    """PC itself: always allowed. Anyone else: only with a valid login token."""
    if request.method == "OPTIONS" or is_local(request):
        return await call_next(request)
    path = request.url.path
    if (request.client.host if request.client else "") not in LOCAL_HOSTS and request.url.scheme != "https" and not lan_http_allowed():
        # Straight from the network means plain HTTP: anyone on the same Wi-Fi could read the PIN. The tunnel program connects
        # from this PC. Uvicorn may replace that address with the phone's, but then it also sets https from the tunnel's
        # headers, and it believes such headers only when they come from this PC.
        return JSONResponse({"detail": "This connection is not encrypted, so sign-in is off. On the PC start run_online.bat and open the https link it shows."},
                            status_code=403)
    pin = _pin()
    if not pin or len(pin) < MIN_PIN_LEN:
        msg = ("Remote access is disabled. Set an ACCESS_PIN of at least %d characters in .env." % MIN_PIN_LEN)
        return JSONResponse({"detail": msg}, status_code=403)
    if path in ("/login", "/api/login", "/api/ping"):
        return await call_next(request)
    if _valid_token(_bearer(request)):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Login required"}, status_code=401)
    return RedirectResponse("/login")


@router.get("/api/ping")
def ping():
    """Unauthenticated, reveals nothing: lets the UI tell 'PC offline' from 'login needed'."""
    return {"ok": True}


class LoginIn(BaseModel):
    pin: str = Field(max_length=200)


@router.post("/api/login")
def login(body: LoginIn, request: Request):
    ip = client_ip(request)
    count, until, strikes = _fails.get(ip, (0, 0.0, 0))
    if until > time.time():
        raise HTTPException(429, f"Too many failed attempts. Try again in {int(until - time.time())} seconds.")
    if not (_tries.allow(ip, LOGIN_PER_IP, LOGIN_WINDOW) and _tries.allow("*", LOGIN_TOTAL, LOGIN_WINDOW)):
        raise HTTPException(429, "Too many sign-in attempts. Try again in 15 minutes.")
    pin = _pin()
    if pin and len(pin) >= MIN_PIN_LEN and hmac.compare_digest(body.pin.strip().encode(), pin.encode()):
        _fails.pop(ip, None)
        tok = secrets.token_urlsafe(32)
        with _token_lock:
            _load_tokens()[tok] = time.time() + TOKEN_DAYS * 86400
            _save_tokens()
        resp = JSONResponse({"ok": True, "token": tok})
        resp.set_cookie("agent_auth", tok, httponly=True, samesite="lax", max_age=TOKEN_DAYS * 86400)
        return resp
    count += 1
    if count >= 5:  # lock grows: 1 min, 2 min, 4 min ... up to 1 hour
        strikes += 1
        _fails[ip] = (0, time.time() + min(3600, 60 * 2 ** (strikes - 1)), strikes)
    else:
        _fails[ip] = (count, 0.0, strikes)
    raise HTTPException(401, "Incorrect PIN")


@router.post("/api/logout")
def logout(request: Request):
    with _token_lock:
        for tok in (_bearer(request), request.cookies.get("agent_auth", "")):
            _load_tokens().pop(tok, None)
        _save_tokens()
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("agent_auth")
    return resp


@router.get("/login")
def login_page():
    return HTMLResponse(LOGIN_HTML)

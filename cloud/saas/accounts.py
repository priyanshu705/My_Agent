"""Sign-up, sign-in, plans, usage limits, paired PCs, account deletion and administration.

Supabase Auth keeps the passwords and sends the emails; this server never stores a password. After Supabase has confirmed
who somebody is, the browser gets our own sign-in token (the same kind as in the single-user version, see make_token).
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from zoneinfo import available_timezones

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

c = sys.modules["cloud_index"]  # cloud/api/index.py: database, tokens, the current person
log = logging.getLogger("agent")
router = APIRouter()

TERMS_VERSION = "2027-01"
OPEN_PATHS = {"/api/auth/signup", "/api/auth/login", "/api/auth/exchange", "/api/auth/forgot", "/api/auth/reset", "/api/devices/pair",
              "/api/billing/webhook", "/api/cron", "/api/cron/reminders"}
DEVICE_PATHS = {"/api/pc/poll", "/api/pc/result", "/api/pc/progress", "/api/llm/v1/chat/completions"}
EMAIL = r"^[^@\s\"'<>()\\,;:]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$"

# Per day. "steps" are single calls to the AI: a chat message needs one or more, and a paired PC uses them for its own work.
PLANS = {
    "free": {"label": "Free", "messages": 30, "steps": 150, "voice": 5_000, "pcs": 1, "price": ""},
    "pro": {"label": "Pro", "messages": 500, "steps": 3_000, "voice": 150_000, "pcs": 3, "price": ""},
}
STEP_CHARS = 60_000
LIMIT_WORDS = {"messages": "messages", "steps": "AI steps", "voice": "spoken text"}


def plans() -> dict:
    """PLANS, with changes from the PLANS_JSON variable, for example {"pro": {"messages": 800, "price": "₹499 / month"}}."""
    try:
        changes = json.loads(c.env("PLANS_JSON") or "{}")
    except ValueError:
        log.error("PLANS_JSON is not valid JSON, so the built-in plans are used")
        changes = {}
    return {name: {**p, **changes.get(name, {})} for name, p in PLANS.items()}


def missing_settings() -> list[str]:
    out = [n for n in ("SUPABASE_SERVICE_KEY", "SUPABASE_ANON_KEY", "SITE_URL", "DATA_KEY", "PROXY_SECRET") if not c.env(n)]
    if not c.supabase_url():
        out.append("SUPABASE_URL")
    if len(c.env("SESSION_SECRET")) < 32:
        out.append("SESSION_SECRET")
    if not (c.env("GEMINI_API_KEY") or c.env("LLM_ROUTER_KEY")):
        out.append("GEMINI_API_KEY")
    return out


_ready = {"at": 0.0, "ok": False}


def ready() -> bool:
    """For monitoring: settings complete, and database and sign-in service answer. Asked by anybody, so looked up every 20 seconds at most."""
    if missing_settings():
        return False
    if time.time() - _ready["at"] > 20:
        try:
            c.sb_any("GET", "agent_accounts", {"select": "user_id", "limit": "1"})
            ok = auth_call("GET", "/health").status_code == 200
        except HTTPException:
            ok = False
        _ready.update(at=time.time(), ok=ok)
    return _ready["ok"]


# ---------------------------------------------------------------- counting, in one database statement each

def rpc(name: str, args: dict):
    return c.sb_any("POST", "rpc/" + name, None, args)


def hit_rate(key: str, limit: int, seconds: int) -> bool:
    """True while this key is within its limit. The key is hashed, so no address or email is stored."""
    return bool(rpc("agent_hit_rate", {"p_key": hashlib.sha256((c.env("SESSION_SECRET") + key).encode()).hexdigest()[:40],
                                       "p_limit": limit, "p_seconds": seconds}))


def need_rate(key: str, limit: int, seconds: int) -> None:
    if not hit_rate(key, limit, seconds):
        raise HTTPException(429, f"Too many attempts. Please try again in {max(1, seconds // 60)} minutes.")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def use_quota(p, kind: str, amount: int = 1) -> str:
    limit = int(plans().get(p.plan, plans()["free"])[kind])
    if rpc("agent_take_quota", {"p_user": p.uid, "p_day": today(), "p_kind": kind, "p_amount": amount, "p_limit": limit}) == -1:
        return f"Today's limit of your plan is reached ({limit} {LIMIT_WORDS[kind]}). It starts again at midnight UTC."
    if kind == "steps":  # a ceiling for the whole service, so a mistake or an attack cannot create an unlimited AI bill
        ceiling = int(c.env("DAILY_AI_CEILING", "20000"))
        if rpc("agent_take_quota", {"p_user": "service", "p_day": today(), "p_kind": kind, "p_amount": amount, "p_limit": ceiling}) == -1:
            log.critical("DAILY_AI_CEILING of %s is reached: the AI is paused until midnight UTC", ceiling)
            return "The service is very busy today and is paused for new requests. Please try again tomorrow."
    return ""


# ---------------------------------------------------------------- accounts

_accounts: dict[str, tuple[float, dict | None]] = {}


def account(uid: str, fresh: bool = False) -> dict | None:
    """The account row. Remembered for 15 seconds, so a suspension or a plan change reaches every server within that time."""
    hit = _accounts.get(uid)
    if hit and not fresh and time.time() - hit[0] < 15:
        return hit[1]
    rows = c.sb_any("GET", "agent_accounts", {"user_id": f"eq.{uid}", "select": "*"})
    if len(_accounts) > 5000:
        _accounts.clear()
    _accounts[uid] = (time.time(), rows[0] if rows else None)
    return rows[0] if rows else None


def change_account(uid: str, values: dict) -> None:
    c.sb_any("PATCH", "agent_accounts", {"user_id": f"eq.{uid}"}, values, prefer="return=minimal")
    _accounts.pop(uid, None)


def when(iso: str | None) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() if iso else 0.0


def current_plan(acc: dict) -> str:
    """A paid plan ends by itself three days after the paid time, even if no message from the payment service arrives."""
    if acc["plan"] == "free" or not acc.get("paid_until"):  # without a date: given by an administrator
        return acc["plan"]
    return acc["plan"] if when(acc["paid_until"]) + 3 * 86400 > time.time() else "free"


def as_person(acc: dict, device: str = ""):
    return c.Person(acc["user_id"], acc["name"], acc["timezone"], current_plan(acc), device)


def refuse(status: int, text: str) -> JSONResponse:
    return JSONResponse({"detail": text}, status_code=status)


def identify(request: Request):
    """The person behind a request, or the refusal."""
    if missing_settings():
        return refuse(503, "This service is not set up completely yet.")
    tok, path = c._bearer(request), request.url.path
    try:
        if tok.startswith("dev_"):
            if path not in DEVICE_PATHS:
                return refuse(403, "A paired PC cannot do this.")
            rows = c.sb_any("GET", "agent_devices", {"token_hash": f"eq.{token_hash(tok)}", "select": "id,user_id,last_seen"})
            acc = account(rows[0]["user_id"]) if rows else None
            if not acc or acc["status"] != "active":
                return refuse(401, "This PC is no longer connected. Connect it again from your account page.")
            if time.time() - when(rows[0]["last_seen"]) > 300:
                c.sb_any("PATCH", "agent_devices", {"id": f"eq.{rows[0]['id']}"}, {"last_seen": datetime.now(timezone.utc).isoformat()}, prefer="return=minimal")
            return as_person(acc, rows[0]["id"])
        tid = c._token_id(tok)
        uid, _, number = tid.partition("~")
        if not number or c._is_signed_out(tid):
            return refuse(401, "Login required")
        if path in DEVICE_PATHS:
            return refuse(403, "Only a paired PC can do this.")
        acc = account(uid)
        if not acc or acc["status"] == "deleting" or issued_at(tok) < when(acc["sessions_after"]):
            return refuse(401, "Login required")
        if acc["status"] != "active":
            return refuse(403, "This account is suspended. Please contact support.")
        return as_person(acc)
    except HTTPException as e:
        return refuse(e.status_code, e.detail)


def issued_at(tok: str) -> float:
    return int(base64.urlsafe_b64decode(tok.encode()).decode().split(".")[0]) - c.TOKEN_DAYS * 86400


def audit(uid: str, event: str, request: Request | None = None, detail: str = "") -> None:
    """Best effort: the log must never stop the action itself."""
    try:
        c.sb_any("POST", "agent_audit", None, {"user_id": uid, "event": event, "ip": c.client_ip(request)[:60] if request else "", "detail": detail[:300]},
                 prefer="return=minimal")
    except HTTPException:
        log.error("could not write the activity log: %s", event)


# ---------------------------------------------------------------- Supabase Auth

def auth_call(method: str, path: str, body: dict | None = None, token: str = "", admin: bool = False, params: dict | None = None) -> httpx.Response:
    key = c.env("SUPABASE_SERVICE_KEY" if admin else "SUPABASE_ANON_KEY")
    try:
        return c._http.request(method, c.supabase_url() + "/auth/v1" + path, params=params, json=body,
                               headers={"apikey": key, "Authorization": "Bearer " + (token or key)}, timeout=15)
    except httpx.HTTPError as e:
        log.error("sign-in service not reachable: %s", type(e).__name__)
        raise HTTPException(503, "The sign-in service is not answering. Please try again in a moment.")


def error_code(r: httpx.Response) -> str:
    try:
        d = r.json()
        return str(d.get("error_code") or d.get("error") or d.get("msg") or "")
    except ValueError:
        return ""


class SignupIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL)
    password: str = Field(min_length=8, max_length=72)  # bcrypt ignores everything after 72 bytes
    name: str = Field(default="", max_length=60)
    accept_terms: bool


class LoginIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL)
    password: str = Field(max_length=200)


class EmailIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL)


class ExchangeIn(BaseModel):
    access_token: str = Field(max_length=4000)
    claim: str = Field(default="", max_length=100)


class ResetIn(BaseModel):
    access_token: str = Field(max_length=4000)
    password: str = Field(min_length=8, max_length=72)


def check_password(password: str, email: str) -> None:
    if len(password.encode()) > 72:
        raise HTTPException(400, "This password is too long.")
    low = password.lower()
    if low in COMMON or len(set(low)) < 4 or low == email.lower() or low == email.split("@")[0].lower():
        raise HTTPException(400, "This password is too easy to guess. Please choose another one.")


COMMON = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123", "qwertyuiop", "11111111", "iloveyou",
          "welcome123", "admin123", "india123", "krishna123", "abcd1234", "abc12345", "letmein123", "sunshine", "football", "princess"}


def start_session(user: dict, request: Request, event: str, email_proof: bool = False) -> dict:
    """Supabase has confirmed this user: sign them in here. An account is only created after a link from the email, never after a
    password alone: the password could have been chosen by a stranger who signed up with this address first."""
    uid, meta = user["id"], user.get("user_metadata") or {}
    if not re.fullmatch(r"[0-9a-f-]{36}", uid) or not (user.get("email_confirmed_at") or user.get("confirmed_at")):
        raise HTTPException(403, "Please confirm your email address first. We have sent you a link.")
    if not email_proof and not account(uid, fresh=True):
        raise HTTPException(403, "Please finish signing up: choose “Forgot password?” and open the link we send you.")
    c.sb_any("POST", "agent_accounts", {"on_conflict": "user_id"},
             {"user_id": uid, "email": user["email"], "name": str(meta.get("name") or "")[:60], "terms_version": str(meta.get("terms") or "")[:20],
              "terms_at": datetime.now(timezone.utc).isoformat() if meta.get("terms") else None},
             prefer="resolution=ignore-duplicates,return=minimal")
    acc = account(uid, fresh=True)
    if acc["status"] != "active":
        raise HTTPException(403, "This account is suspended. Please contact support.")
    if acc["email"] != user["email"]:
        change_account(uid, {"email": user["email"]})
    audit(uid, event, request)
    return {"ok": True, "token": c.make_token(uid)}


@router.post("/api/auth/signup")
def signup(body: SignupIn, request: Request):
    if missing_settings():
        raise HTTPException(503, "This service is not set up completely yet.")
    if c.env("SIGNUPS", "1") == "0":
        raise HTTPException(403, "New accounts are closed at the moment.")
    if not body.accept_terms:
        raise HTTPException(400, "Please accept the terms and the privacy policy.")
    need_rate("signup:" + c.client_ip(request), 10, 3600)
    need_rate("signup:all", int(c.env("SIGNUPS_PER_HOUR", "300")), 3600)
    check_password(body.password, body.email)
    claim = secrets.token_urlsafe(24)  # stays in this browser and shows later that the password was chosen here, see exchange()
    r = auth_call("POST", "/signup", {"email": body.email.strip().lower(), "password": body.password, "data": {"name": body.name.strip(), "terms": TERMS_VERSION, "claim": token_hash(claim)}},
                  params={"redirect_to": c.env("SITE_URL")})
    if r.status_code == 422 and "weak" in error_code(r):
        raise HTTPException(400, "This password is too easy to guess. Please choose another one.")
    if r.status_code >= 500 or r.status_code == 429:
        log.error("sign-up failed: %s %s", r.status_code, error_code(r))
        raise HTTPException(503, "We could not send the email right now. Please try again in a few minutes.")
    # the same answer whether or not the address already has an account, so nobody can find out who is a customer
    return {"ok": True, "claim": claim, "message": "Please check your email and open the link we sent you. Look in the spam folder too."}


@router.post("/api/auth/login")
def login(body: LoginIn, request: Request):
    email, ip = body.email.strip().lower(), c.client_ip(request)
    need_rate("login:ip:" + ip, 30, 900)
    need_rate(f"login:{email}:{ip}", 8, 900)
    need_rate("login:email:" + email, 50, 900)  # many addresses guessing one password
    r = auth_call("POST", "/token", {"email": email, "password": body.password}, params={"grant_type": "password"})
    if r.status_code == 200:
        return start_session(r.json()["user"], request, "signed in")
    if "not_confirmed" in error_code(r) or "not confirmed" in error_code(r).lower():
        auth_call("POST", "/resend", {"type": "signup", "email": email}, params={"redirect_to": c.env("SITE_URL")})
        raise HTTPException(403, "Please confirm your email address first. We have just sent you a new link.")
    if r.status_code >= 500 or r.status_code == 429:
        raise HTTPException(503, "The sign-in service is busy. Please try again in a moment.")
    raise HTTPException(401, "The email address or the password is not correct.")


def user_of(access_token: str) -> dict:
    r = auth_call("GET", "/user", token=access_token)
    if r.status_code != 200:
        raise HTTPException(401, "This link has expired or was already used. Please ask for a new one.")
    return r.json()


@router.post("/api/auth/exchange")
def exchange(body: ExchangeIn, request: Request):
    """After the link in the confirmation email: Supabase's proof becomes our sign-in."""
    need_rate("exchange:" + c.client_ip(request), 30, 900)
    user = user_of(body.access_token)
    if not from_email(body.access_token):
        raise HTTPException(401, "Please open the link in the email.")
    known = str((user.get("user_metadata") or {}).get("claim") or "")
    if not account(user["id"], fresh=True) and not hmac.compare_digest(token_hash(body.claim).encode(), known.encode()):
        # opened on another device, or somebody else signed up with this address before: the owner of the address chooses the password
        return {"ok": True, "need_password": True}
    return start_session(user, request, "confirmed email", email_proof=True)


def from_email(access_token: str) -> bool:
    """Did this proof come from a link in an email? (Supabase has checked the signature before, see user_of.)"""
    part = access_token.split(".")[1]
    methods = {m.get("method") for m in json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("amr", [])}
    return bool(methods) and "password" not in methods


@router.post("/api/auth/forgot")
def forgot(body: EmailIn, request: Request):
    email = body.email.strip().lower()
    need_rate("forgot:ip:" + c.client_ip(request), 10, 3600)
    if hit_rate("forgot:" + email, 4, 3600):
        r = auth_call("POST", "/recover", {"email": email}, params={"redirect_to": c.env("SITE_URL")})
        if r.status_code >= 500:
            log.error("password email failed: %s", r.status_code)
    return {"ok": True, "message": "If there is an account with this address, we have sent it a link to choose a new password."}


@router.post("/api/auth/reset")
def reset(body: ResetIn, request: Request):
    need_rate("reset:" + c.client_ip(request), 20, 900)
    user = user_of(body.access_token)
    if not from_email(body.access_token):
        raise HTTPException(401, "Please open the link in the email.")
    check_password(body.password, user["email"])
    r = auth_call("PUT", "/user", {"password": body.password}, token=body.access_token)
    if r.status_code != 200:
        raise HTTPException(400, "Please choose a password you have not used before." if "same" in error_code(r) else "The password could not be changed.")
    auth_call("POST", "/logout", token=body.access_token, params={"scope": "global"})
    out = start_session(user, request, "new password by email", email_proof=True)
    return {**out, "token": sign_out_everywhere(user["id"])}


def sign_out_everywhere(uid: str) -> str:
    """Ends every sign-in up to and including this second. Returns the one new token that is valid from then on."""
    start = int(max(time.time(), when(account(uid, fresh=True)["sessions_after"]))) + 1
    change_account(uid, {"sessions_after": datetime.fromtimestamp(start, timezone.utc).isoformat()})
    return c.make_token(uid, at=start)


# ---------------------------------------------------------------- the account page

class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    password: str = Field(min_length=8, max_length=72)


class SettingsIn(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    timezone: str | None = Field(default=None, max_length=60)
    email_reminders: bool | None = None


class DeleteIn(BaseModel):
    password: str = Field(max_length=200)


def confirm_password(uid: str, password: str) -> dict:
    need_rate("password:" + uid, 8, 900)
    acc = account(uid, fresh=True)
    r = auth_call("POST", "/token", {"email": acc["email"], "password": password}, params={"grant_type": "password"})
    if r.status_code != 200:
        raise HTTPException(400, "The current password is not correct.")
    return acc


@router.get("/api/account")
def show_account():
    p = c.person()
    acc, all_plans = account(p.uid, fresh=True), plans()
    plan = current_plan(acc)
    used = {r["kind"]: r["n"] for r in c.sb_any("GET", "agent_usage", {"user_id": f"eq.{p.uid}", "day": f"eq.{today()}", "select": "kind,n"})}
    from saas import billing, mailer
    return {
        "email_reminders": acc["email_reminders"] if mailer.enabled() else None,  # None: this service sends none
        "email": acc["email"], "name": acc["name"], "timezone": acc["timezone"], "created_at": acc["created_at"], "admin": is_admin(acc),
        "plan": plan, "plans": {k: {x: v[x] for x in ("label", "messages", "steps", "voice", "pcs", "price")} for k, v in all_plans.items()},
        "usage": {k: {"used": used.get(k, 0), "limit": all_plans[plan][k]} for k in LIMIT_WORDS},
        "billing": {"enabled": billing.enabled(), "status": acc["subscription_status"], "paid_until": acc["paid_until"]},
        "devices": c.sb("GET", "agent_devices", {"select": "id,name,created_at,last_seen", "order": "created_at.asc"}),
        "activity": c.sb("GET", "agent_audit", {"select": "at,event,ip", "order": "id.desc", "limit": "15"}),
    }


@router.post("/api/account")
def save_account(body: SettingsIn):
    values = {}
    if body.name is not None:
        values["name"] = " ".join(body.name.split())
    if body.timezone is not None:
        if body.timezone not in available_timezones():
            raise HTTPException(400, "This time zone is not known.")
        values["timezone"] = body.timezone
    if body.email_reminders is not None:
        values["email_reminders"] = body.email_reminders
    if values:
        change_account(c.person().uid, values)
    return {"ok": True}


@router.post("/api/account/password")
def change_password(body: PasswordIn, request: Request):
    uid = c.person().uid
    acc = confirm_password(uid, body.current)
    check_password(body.password, acc["email"])
    r = auth_call("PUT", f"/admin/users/{uid}", {"password": body.password}, admin=True)
    if r.status_code != 200:
        raise HTTPException(400, "The password could not be changed. Please choose another one.")
    tok = sign_out_everywhere(uid)
    audit(uid, "changed password", request)
    return {"ok": True, "token": tok}  # this browser stays signed in, all others do not


@router.post("/api/account/signout-all")
def signout_all(request: Request):
    uid = c.person().uid
    tok = sign_out_everywhere(uid)
    audit(uid, "signed out everywhere", request)
    return {"ok": True, "token": tok}


@router.post("/api/account/delete")
def delete_account(body: DeleteIn, request: Request):
    """Everything goes: payments first (so nobody pays for a deleted account), then data, then the sign-in itself.
    If a step fails the account stays closed and the daily job finishes the work."""
    uid = c.person().uid
    confirm_password(uid, body.password)
    change_account(uid, {"status": "deleting"})
    audit(uid, "asked to delete the account", request)
    try:
        finish_deletion(uid)
    except HTTPException as e:
        log.error("deleting an account is not finished yet: %s", e.detail)
        return {"ok": True, "message": "Your account is closed. Your data will be removed completely within a day."}
    return {"ok": True, "message": "Your account and all its data have been deleted."}


def finish_deletion(uid: str) -> None:
    from saas import billing
    acc = account(uid, fresh=True)
    if acc and acc["subscription_id"]:
        billing.cancel(acc["subscription_id"], now=True)
    mark = c._person.set(c.Person(uid))
    try:
        tok = c.unseal(c.kv_get("google")).get("refresh_token")
        if tok:
            try:
                c._http.post("https://oauth2.googleapis.com/revoke", data={"token": tok}, timeout=8)
            except httpx.HTTPError:
                log.warning("Google access could not be withdrawn")
    finally:
        c._person.reset(mark)
    r = auth_call("DELETE", f"/admin/users/{uid}", admin=True)
    if r.status_code not in (200, 204, 404):
        raise HTTPException(502, "The sign-in could not be deleted.")
    rpc("agent_delete_user", {"p_user": uid})
    _accounts.pop(uid, None)


# ---------------------------------------------------------------- paired PCs

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


class PairIn(BaseModel):
    code: str = Field(max_length=20)
    name: str = Field(default="PC", max_length=60)


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def code_key(code: str) -> str:
    clean = re.sub(r"[^A-Z0-9]", "", code.upper())
    return "pair:" + hmac.new(c._secret(), clean.encode(), hashlib.sha256).hexdigest()[:40]


@router.post("/api/devices/code")
def pairing_code():
    """A code for connecting a PC. It works once, for ten minutes."""
    p = c.person()
    need_rate("code:" + p.uid, 20, 3600)
    if len(c.sb("GET", "agent_devices", {"select": "id"})) >= plans()[p.plan]["pcs"]:
        raise HTTPException(400, "Your plan has no free place for another PC. Remove one first, or choose a larger plan.")
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    c.kv_set(code_key(code), {"uid": p.uid, "until": time.time() + 600})
    return {"code": f"{code[:4]}-{code[4:]}", "minutes": 10}


@router.post("/api/devices/pair")
def pair(body: PairIn, request: Request):
    need_rate("pair:" + c.client_ip(request), 10, 900)
    need_rate("pair:all", 600, 900)
    # deleting and reading in one step: of two simultaneous tries only one gets the row
    rows = c.sb_any("DELETE", "agent_kv", {"key": f"eq.{code_key(body.code)}"})
    acc = account(rows[0]["value"]["uid"], fresh=True) if rows and rows[0]["value"]["until"] > time.time() else None
    if not acc or acc["status"] != "active":
        raise HTTPException(400, "This code is not valid any more. Create a new one on your account page.")
    mark = c._person.set(as_person(acc))
    try:
        tok = "dev_" + secrets.token_urlsafe(32)
        row = c.sb("POST", "agent_devices", body={"name": " ".join(body.name.split()) or "PC", "token_hash": token_hash(tok)})[0]
        places = plans()[current_plan(acc)]["pcs"]
        mine = [d["id"] for d in c.sb("GET", "agent_devices", {"select": "id", "order": "created_at.asc,id.asc"})]
        if row["id"] not in mine[:places]:  # two codes used at the same moment
            c.sb("DELETE", "agent_devices", {"id": f"eq.{row['id']}"}, prefer="return=minimal")
            raise HTTPException(400, "Your plan has no free place for another PC.")
        audit(acc["user_id"], "connected a PC", request, row["name"])
        return {"ok": True, "token": tok, "email": acc["email"]}
    finally:
        c._person.reset(mark)


@router.delete("/api/devices/{device_id}")
def remove_device(device_id: str, request: Request):
    if not re.fullmatch(r"[0-9a-f-]{36}", device_id):
        raise HTTPException(404, "This PC is not in your account.")
    gone = c.sb("DELETE", "agent_devices", {"id": f"eq.{device_id}"})
    if not gone:
        raise HTTPException(404, "This PC is not in your account.")
    audit(c.person().uid, "removed a PC", request, gone[0]["name"])
    return {"ok": True}


# ---------------------------------------------------------------- the AI for paired PCs (OpenAI format, so app/llm_router.py can use it)

@router.post("/api/llm/v1/chat/completions")
def llm_for_pc(body: dict):
    """A paired PC needs no AI key of its own. Only the conversation and its tools are passed on; the model is ours to choose."""
    if not isinstance(body.get("messages"), list) or not body["messages"] or body.get("stream"):
        raise HTTPException(400, "Send the messages without streaming.")
    # a long conversation costs more than a short one, so it counts as more steps
    refusal = use_quota(c.person(), "steps", 1 + len(json.dumps(body, ensure_ascii=False)) // STEP_CHARS)
    if refusal:
        raise HTTPException(429, refusal)
    clean = {"messages": body["messages"], "temperature": 0.4, "max_tokens": 4096}
    if body.get("tools"):
        clean["tools"] = body["tools"]
    tries = []
    if c.env("LLM_ROUTER_URL") and c.env("LLM_ROUTER_KEY"):
        tries.append((c.env("LLM_ROUTER_URL").rstrip("/") + "/chat/completions", c.env("LLM_ROUTER_KEY"), c.env("LLM_ROUTER_MODEL", "auto")))
    if c.env("GEMINI_API_KEY"):
        base = c.env("GEMINI_OPENAI_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
        names = dict.fromkeys(m for m in (c._GOOD_MODEL["name"], c.env("GEMINI_MODEL"), *c.MODEL_FALLBACKS) if m)
        tries += [(base + "/chat/completions", c.env("GEMINI_API_KEY"), m) for m in list(names)[:3]]
    end = time.time() + 50
    for url, key, model in tries:
        if end - time.time() < 3:
            break
        try:
            r = c._http.post(url, json={**clean, "model": model}, headers={"Authorization": "Bearer " + key}, timeout=min(30, end - time.time()))
        except httpx.HTTPError as e:
            log.warning("AI not reachable: %s", type(e).__name__)
            continue
        if r.status_code == 200:
            return Response(r.content, media_type="application/json")
        log.warning("AI answered %s: %s", r.status_code, r.text[:200])
    raise HTTPException(503, "The AI service is busy right now. Please try again in a minute.")


# ---------------------------------------------------------------- administration and the daily job

def is_admin(acc: dict) -> bool:
    return acc["email"].lower() in {e.strip().lower() for e in c.env("ADMIN_EMAILS").split(",") if e.strip()}


def need_admin() -> str:
    uid = c.person().uid
    if not is_admin(account(uid, fresh=True)):
        raise HTTPException(404, "Not Found")  # do not even confirm that this page exists
    return uid


class AdminIn(BaseModel):
    status: str | None = Field(default=None, pattern="^(active|suspended)$")
    plan: str | None = Field(default=None, max_length=20)


@router.get("/api/admin/users")
def admin_users(q: str = "", before: str = ""):
    """Accounts and today's use. Never what people wrote: an administrator has no way to read chats or notes here."""
    need_admin()
    params = {"select": "user_id,email,name,plan,status,created_at,subscription_status,paid_until", "order": "created_at.desc", "limit": "50"}
    clean = re.sub(r"[^A-Za-z0-9@._+-]", "", q)[:80]
    if clean:
        params["email"] = f"ilike.*{clean}*"
    if before:
        params["created_at"] = f"lt.{before[:40]}"
    users = c.sb_any("GET", "agent_accounts", params)
    used = {}
    if users:
        for r in c.sb_any("GET", "agent_usage", {"user_id": "in.(" + ",".join(f'"{u["user_id"]}"' for u in users) + ")", "day": f"eq.{today()}", "select": "user_id,kind,n"}):
            used.setdefault(r["user_id"], {})[r["kind"]] = r["n"]
    total = c.sb_any("GET", "agent_usage", {"user_id": "eq.service", "day": f"eq.{today()}", "select": "n"})
    return {"users": [{**u, "used": used.get(u["user_id"], {})} for u in users], "steps_today": total[0]["n"] if total else 0,
            "ceiling": int(c.env("DAILY_AI_CEILING", "20000"))}


@router.post("/api/admin/users/{uid}")
def admin_change(uid: str, body: AdminIn, request: Request):
    me = need_admin()
    target = account(uid, fresh=True)
    if not target or target["status"] == "deleting":
        raise HTTPException(404, "There is no such account.")
    values = {}
    if body.status:
        if uid == me:
            raise HTTPException(400, "You cannot suspend yourself.")
        values["status"] = body.status
    if body.plan:
        if body.plan not in plans():
            raise HTTPException(400, "There is no such plan.")
        if target["subscription_id"] and target["subscription_status"] == "active":
            raise HTTPException(400, "This account pays by subscription. Its plan follows the payment.")
        values.update(plan=body.plan, paid_until=None)
    if values:
        change_account(uid, values)
        audit(uid, "changed by an administrator", None, json.dumps(values))
        audit(me, "administrator action", request, f"{uid}: {json.dumps(values)}")
    return {"ok": True}


def need_cron(request: Request) -> None:
    secret = c.env("CRON_SECRET")
    if len(secret) < 16 or not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "Login required")


@router.api_route("/api/cron/reminders", methods=["GET", "POST"])
def cron_reminders(request: Request):
    """Every minute: reminders by email for people who were not there."""
    need_cron(request)
    from saas import mailer
    return mailer.send_due_reminders()


@router.get("/api/cron")
def cron(request: Request):
    """Once a day (cloud/vercel.json): clean up, and finish deletions that were interrupted."""
    need_cron(request)
    rpc("agent_daily_cleanup", {})
    open_, done = c.sb_any("GET", "agent_accounts", {"status": "eq.deleting", "select": "user_id", "limit": "50"}), 0
    for row in open_:
        try:
            finish_deletion(row["user_id"])
            done += 1
        except HTTPException as e:
            log.critical("an account could not be deleted: %s", e.detail)
    return {"ok": done == len(open_), "deleted": done}


from saas import billing as _billing  # noqa: E402

router.include_router(_billing.router)

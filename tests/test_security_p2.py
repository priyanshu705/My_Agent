"""Sign-out, cross-site requests, unencrypted access, reminders, WhatsApp schedule and delivery, all-day events, phone jobs,
card numbers, data copies, the cloud's time limit and settings. Nothing real is touched."""

import base64
import json
import os
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("DEMO_MODE", "1")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_cloud import FakeDB, cloud  # noqa: E402

from app import backup, contacts_tools, daily_tools, dashboard, google_tools, main, memory_tools as mem, pc_tools, relay, reminders, ui_build  # noqa: E402
from app import web_tools, whatsapp_tools as wa  # noqa: E402
from app.util import local_now  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def pc(monkeypatch, tmp_path):
    monkeypatch.setenv("ACCESS_PIN", "123456")
    for mod, name in ((mem, "DATA_FILE"), (daily_tools, "PROFILE_FILE"), (contacts_tools, "CONTACTS_FILE"), (dashboard, "TOKEN_FILE"), (dashboard, "HISTORY_FILE")):
        monkeypatch.setattr(mod, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(dashboard, "_tokens", None)
    monkeypatch.setattr(dashboard, "_fails", {})
    monkeypatch.setattr(backup, "DATA", tmp_path)
    return TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")


@pytest.fixture()
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setenv("ACCESS_PIN", "123456")
    monkeypatch.setattr(cloud, "sb", fake)
    monkeypatch.setattr(cloud, "rate_ok", lambda *a: True)
    monkeypatch.setattr(cloud, "google_connected", lambda: False)
    monkeypatch.setattr(cloud, "_signed_out", {})
    monkeypatch.setitem(cloud._side_work, "at", 0.0)
    return fake


@pytest.fixture()
def api(db):
    return TestClient(cloud.app, headers={"Authorization": "Bearer " + cloud.make_token()})


# ---------- sign-out ----------
def test_pc_sign_out_ends_token_and_cookie(pc):
    phone = TestClient(main.app, client=("192.168.1.9", 1), base_url="http://pc:8000")
    tok = phone.post("/api/login", json={"pin": "123456"}).json()["token"]
    assert phone.get("/api/sessions").status_code == 200
    phone.post("/api/logout")
    other = TestClient(main.app, client=("192.168.1.9", 1), base_url="http://pc:8000", headers={"Authorization": "Bearer " + tok})
    assert phone.get("/api/sessions").status_code == 401 == other.get("/api/sessions").status_code


def test_cloud_sign_out_ends_only_that_sign_in(api, db):
    second = TestClient(cloud.app, headers={"Authorization": "Bearer " + cloud.make_token()})
    assert api.get("/api/sessions").status_code == 200 == second.get("/api/sessions").status_code
    assert api.post("/api/logout").status_code == 200
    cloud._signed_out.clear()  # another server instance, which only has the database
    assert api.get("/api/sessions").status_code == 401 and second.get("/api/sessions").status_code == 200


def test_cloud_token_cannot_be_changed(db):
    exp, tid, sig = base64.urlsafe_b64decode(cloud.make_token()).decode().split(".")
    for bad in (f"{int(exp) + 9}.{tid}.{sig}", f"{exp}.{'0' * 24}.{sig}", f"{exp}.{sig}", "x"):
        assert not cloud.valid_token(base64.urlsafe_b64encode(bad.encode()).decode())


# ---------- other websites, unencrypted access, odd links ----------
def test_nothing_changes_through_a_plain_link(pc):
    mem.add_reminder("pill", 5)
    assert {pc.get(f"/api/reminders/{x}").status_code for x in ("poll", "due")} <= {404, 405}
    evil = {"origin": "https://evil.example"}
    for path in ("/api/reminders/poll", "/api/todos/clear_done", "/api/import"):
        assert pc.post(path, json={}, headers=evil).status_code == 401
    assert not mem._load()["reminders"][0]["fired"]


def test_unencrypted_devices_cannot_sign_in(pc, monkeypatch):
    monkeypatch.setenv("ALLOW_LAN_HTTP", "0")
    phone = TestClient(main.app, client=("192.168.1.9", 1), base_url="http://pc:8000")
    r = phone.post("/api/login", json={"pin": "123456"})
    assert r.status_code == 403 and "not encrypted" in r.json()["detail"]
    tunnel = TestClient(main.app, client=("127.0.0.1", 1), base_url="https://a.trycloudflare.com", headers={"cf-connecting-ip": "9.9.9.9"})
    assert tunnel.post("/api/login", json={"pin": "123456"}).status_code == 200
    assert pc.get("/api/sessions").status_code == 200


@pytest.mark.parametrize("peer,status", [("127.0.0.1", 200), ("192.168.1.9", 403)])
def test_tunnel_works_behind_uvicorn_and_cannot_be_imitated(pc, monkeypatch, peer, status):
    """Uvicorn puts the phone's address in place of the tunnel's. The real tunnel must get in; a device on the network that
    only claims to be a tunnel must not."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    monkeypatch.setenv("ALLOW_LAN_HTTP", "0")
    c = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts="127.0.0.1"), client=(peer, 1), base_url="http://a.trycloudflare.com",
                   headers={"x-forwarded-for": "9.9.9.9", "x-forwarded-proto": "https", "cf-connecting-ip": "9.9.9.9"})
    assert c.post("/api/login", json={"pin": "123456"}).status_code == status


def test_checks_that_used_to_be_skipped(monkeypatch):
    monkeypatch.setattr(pc_tools, "IS_WINDOWS", True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not start"))
    assert "characters" in pc_tools.open_app("notepad & calc") and "characters" in pc_tools.close_app('x" & y')
    assert web_tools.is_public_url("https://example.com/?a=1&b=2%20c")
    assert not web_tools.is_public_url('https://example.com/" --flag') and not web_tools.is_public_url("https://example.com\\@evil.example/")


# ---------- reminders ----------
def test_reminder_counts_only_once_a_page_showed_it(pc):
    at = (local_now() - timedelta(minutes=3)).strftime("%Y-%m-%d %H:%M")
    mem.add_reminder("tea", 5); old = mem._load(); old["reminders"][0]["due"] = at; mem._save(old)
    first = pc.post("/api/reminders/poll", json={}).json()["items"]
    assert first == pc.post("/api/reminders/poll", json={}).json()["items"]  # a lost answer loses nothing
    pc.post("/api/reminders/poll", json={"seen": [first[0]["key"], "999@x"]})
    assert mem._load()["reminders"][0]["fired"] and mem.due_reminders() == first  # another device still gets it
    db = mem._load(); db["reminders"][0]["due"] = "2020-01-01 09:00"; mem._save(db)
    assert mem.due_reminders() == []
    mem.snooze_reminder("tea", 1)
    mem.mark_seen([first[0]["key"]])  # an old report must not swallow the snoozed one
    assert not mem._load()["reminders"][0]["fired"]


def test_pc_shows_a_reminder_nobody_saw_once(pc, monkeypatch):
    shown = []
    monkeypatch.setattr(reminders.platform, "system", lambda: "Windows")
    monkeypatch.setattr(reminders, "notify", lambda text, title="": shown.append(text))
    mem.add_reminder("tea", 5); old = mem._load(); old["reminders"][0]["due"] = (local_now() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"); mem._save(old)
    mem.add_reminder("just now", at_time=local_now().strftime("%Y-%m-%d %H:%M"))
    reminders.tick(); reminders.tick()
    assert shown == ["tea"] and {r["text"] for r in mem.due_reminders()} == {"tea", "just now"}


def test_cloud_reminders_follow_the_same_rules(api, db):
    due = (cloud.now() - timedelta(minutes=2)).isoformat()
    db("POST", "agent_reminders", body={"text": "tea", "due_at": due})
    items = api.post("/api/reminders/poll", json={}).json()["items"]
    assert [i["text"] for i in items] == ["tea"] and not db.t["agent_reminders"][0]["delivered"]
    assert api.post("/api/reminders/poll", json={"seen": [items[0]["key"]]}).json()["items"] == []
    assert db.t["agent_reminders"][0]["delivered"] and api.post("/api/reminders/poll", json={}).json()["items"] == items


# ---------- WhatsApp ----------
@pytest.fixture()
def sched(monkeypatch, tmp_path):
    monkeypatch.setattr(wa, "SCHEDULE_FILE", tmp_path / "s.json")
    wa._notices.clear()
    sent = []
    monkeypatch.setattr(wa, "whatsapp_send", lambda to, message: sent.append(message) or f"WhatsApp message sent: {to}.")

    def add(minutes_ago, message, **extra):
        due = (local_now() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M")
        wa._save_sched(wa._load_sched() + [{"to": "Mom", "message": message, "file": "", "due": due, "status": "pending", **extra}])
    return add, sent, lambda: [i["status"] for i in wa._load_sched()]


def test_late_and_interrupted_messages_are_reported_not_sent(sched):
    add, sent, status = sched
    add(1, "a"); add(1, "b"); add(300, "late"); add(5, "cut", status="sending", started=time.time() - 9999); add(5, "busy", status="sending", started=time.time())
    wa._scheduler_tick(); wa._scheduler_tick()
    assert sent == ["a", "b"] and status() == ["sent", "sent", "missed", "unclear", "sending"]
    text = " ".join(wa.pop_notices())
    assert "was not sent" in text and "interrupted" in text


def test_unconfirmed_send_is_not_called_sent(sched, monkeypatch):
    add, _, status = sched
    add(1, "x")
    monkeypatch.setattr(wa, "whatsapp_send", lambda *a: "I pressed send, but ... Do not send it again; check")
    wa._scheduler_tick()
    assert status() == ["unclear"] and "please check" in wa.pop_notices()[0]


CHAT = """<div id="main"><div class="message-out">old</div></div><footer><div contenteditable="true" style="width:200px;height:20px"></div></footer>
<script>document.querySelector('footer div').addEventListener('keydown', e => { if (e.key !== 'Enter') return; e.preventDefault();
 if (MODE === 'broken') return; const d = document.createElement('div'); d.className = 'message-out'; d.innerHTML = '<span></span>' + (MODE === 'offline' ? '<i data-icon="msg-time"></i>' : '');
 d.firstChild.textContent = e.target.innerText; document.getElementById('main').append(d); e.target.innerText = ''; })</script>"""


@pytest.mark.parametrize("mode,expect", [("ok", "sent: Mom"), ("offline", "not gone out yet"), ("broken", "could not see it")])
def test_sent_is_only_said_when_the_message_is_in_the_chat(monkeypatch, mode, expect):
    from playwright.sync_api import sync_playwright

    def go():
        with sync_playwright() as pw:
            for kw in ({}, {"executable_path": "/opt/pw-browsers/chromium"}, {"channel": "chrome"}, {"channel": "msedge"}):
                try:
                    b = pw.chromium.launch(**kw)
                    break
                except Exception:
                    continue
            else:
                return None
            page = b.new_page()
            page.set_content(CHAT.replace("<script>", f"<script>const MODE = '{mode}';"))
            monkeypatch.setattr(wa, "_launch", lambda: page)
            monkeypatch.setattr(wa, "_ready", lambda p: "ok")
            monkeypatch.setattr(wa, "_check_rate", lambda: None)
            monkeypatch.setattr(wa, "_open_chat", lambda p, t: "Mom")
            monkeypatch.setattr(wa, "_debug", lambda p: None)
            real = wa._wait_sent
            monkeypatch.setattr(wa, "_wait_sent", lambda p, t, s: real(p, t, 2))
            try:
                return wa._do_send({"name": "Mom", "label": "Mom"}, "Hello 😀 mom!")
            finally:
                b.close()
    out = wa._pool.submit(go).result(60)
    if out is None:
        pytest.skip("no browser here")
    assert expect in out and (mode == "ok" or "Do not send it again" in out)


# ---------- all-day events ----------
class FakeCalendar:
    def __init__(self, event):
        self.event = event

    def events(self):
        return self

    def get(self, **k):
        return self

    def update(self, body=None, **k):
        self.event = body
        return self

    def execute(self):
        return self.event


@pytest.mark.parametrize("kw,start,end", [
    ({"new_start": "2027-03-10"}, {"date": "2027-03-10"}, {"date": "2027-03-12"}),
    ({"new_start": "2027-03-10 15:00", "new_duration_minutes": 30}, "2027-03-10T15:00:00", "2027-03-10T15:30:00"),
])
def test_all_day_event_can_be_moved(monkeypatch, kw, start, end):
    cal = FakeCalendar({"id": "1", "start": {"date": "2027-03-01"}, "end": {"date": "2027-03-03"}})
    monkeypatch.setattr(google_tools, "_calendar", lambda: cal)
    assert "Event updated" in google_tools.calendar_update_event("1", **kw)
    for got, want in ((cal.event["start"], start), (cal.event["end"], end)):
        assert got == want if isinstance(want, dict) else got["dateTime"].startswith(want) and "date" not in got


def test_all_day_events_count_unless_marked_free(monkeypatch):
    day = lambda d: {"date": f"2099-01-0{d}"}  # noqa: E731
    monkeypatch.setattr(google_tools, "_events_between", lambda *a: [
        {"summary": "Leave", "start": day(5), "end": day(6)}, {"summary": "Holiday", "start": day(6), "end": day(7), "transparency": "transparent"}])
    out = google_tools.calendar_find_free_time("2099-01-05", days=2)
    slots, note = out.split("All-day events:")
    assert "05 Jan" not in slots and "06 Jan" in slots and "Leave" in note and "Holiday" in note


# ---------- phone jobs ----------
def test_old_job_cannot_touch_a_newer_question(api, db):
    def job(result):
        return db("POST", "agent_jobs", body={"session_id": "s", "kind": "chat", "payload": {}, "status": "done", "result": result})[0]["id"]
    q = lambda i: {"reply": "sure?", "confirm": {"id": i, "tool": "t", "args": {}}}  # noqa: E731
    db("POST", "agent_sessions", body={"id": "s"})
    old, first, second = job({"reply": "ok"}), job(q("one")), job(q("two"))
    assert api.get(f"/api/jobs/{first}").json()["confirm"]["id"] == "one" and api.get(f"/api/jobs/{second}").json()["confirm"]["id"] == "two"
    api.get(f"/api/jobs/{old}")
    assert "confirm" not in api.get(f"/api/jobs/{first}").json() and cloud.kv_get("pcpend:s")["cid"] == "two"
    cloud.kv_set("pcpend:s", {"last": second})  # answered: asking again must not bring the question back
    assert "confirm" not in api.get(f"/api/jobs/{second}").json() and not cloud.kv_get("pcpend:s").get("cid")


class Http:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def request(self, method, url, json=None, **k):
        self.sent.append(json)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return httpx.Response(a)


def make_relay(*answers):
    r = relay.Relay("http://localhost", "p", object(), threading.Event())
    r.stop.wait = lambda s=0: False
    r.http = Http(*answers)
    return r


def test_relay_shortens_retries_and_never_stays_silent():
    r = make_relay(httpx.ConnectError("x"), 502, 200)
    assert r.send_result({"job_id": 1, "reply": "x" * 9000}) and len(r.http.sent) == 3
    cloud.PcResultIn(**r.http.sent[-1])  # what the cloud really accepts
    r = make_relay(422, 200)
    assert r.send_result({"job_id": 1, "reply": "x"}) and "could not be transferred" in r.http.sent[-1]["reply"]


# ---------- card numbers ----------
@pytest.mark.parametrize("save", [cloud._holds_card_or_id, daily_tools._holds_card_or_id])
@pytest.mark.parametrize("field,value,refused", [
    ("full_name", "4111-1111-1111-1111", True), ("phone", "4111 1111 1111 1111", True), ("address", "card 4111.1111.1111.1111", True),
    ("phone", "3782 822463 10005", True), ("email", "1234 5678 9012", True), ("phone", "+91 98765 43210", False), ("phone", "+44 7700 900123", False),
    ("address", "Flat 1204, Sector 56, Gurgaon 122011", False), ("pincode", "122001", False), ("full_name", "Om Kumar", False),
])
def test_card_numbers_are_refused_however_written(save, field, value, refused):
    assert save(field, value) is refused


# ---------- copies of the data ----------
def fill():
    mem.add_note("n1"); mem.add_todo("t1"); mem.add_reminder("r1", 600); mem.remember_fact("likes tea"); mem.add_summary("talked about Goa")
    daily_tools.save_profile("city", "Pune"); contacts_tools.save_contact("Mom", "9876543210")


def test_copy_can_be_restored_after_losing_everything(pc, tmp_path):
    fill()
    copy = pc.get("/api/export").json()
    for f in tmp_path.glob("*.json*"):
        f.unlink()
    mem.add_note("new since then")
    assert "Restored 7" in pc.post("/api/import", json=copy).json()["message"]
    again = pc.get("/api/export").json()
    assert [n["text"] for n in again["notes"]] == ["new since then", "n1"]
    assert {k: again[k] for k in ("todos", "reminders", "facts", "profile", "contacts")} == {k: copy[k] for k in ("todos", "reminders", "facts", "profile", "contacts")}
    assert "already here" in pc.post("/api/import", json=copy).json()["message"]
    assert pc.post("/api/import", json={"app": "other", "version": 1}).status_code == 422
    big = {**copy, "notes": [{"text": f"note {i} " + "x" * 100} for i in range(2000)]}
    assert pc.post("/api/import", json=big).status_code == 200


def test_pc_copy_works_in_the_cloud_and_back(pc, api, db):
    fill()
    msg = api.post("/api/import", json=pc.get("/api/export").json()).json()["message"]
    assert "Restored 6" in msg and "Contacts" in msg and "already here" in api.post("/api/import", json=pc.get("/api/export").json()).json()["message"]
    back = api.get("/api/export").json()
    assert (back["facts"], back["profile"], back["todos"]) == (["likes tea"], {"city": "Pune"}, [{"text": "t1", "done": False}])
    backup.Copy(**back)


def test_daily_copy_keeps_a_week(pc, tmp_path):
    backup.daily()
    assert not (tmp_path / "backups").exists()  # nothing saved yet, nothing to copy
    fill()
    (tmp_path / "old.tmp").write_text("x"); os.utime(tmp_path / "old.tmp", (1, 1)); (tmp_path / "new.tmp").write_text("x")
    (tmp_path / "backups").mkdir()
    for d in range(1, 10):
        (tmp_path / "backups" / f"my_agent-2020-01-0{d}.json").write_text("{}")
    backup.daily()
    names = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert not (tmp_path / "old.tmp").exists() and (tmp_path / "new.tmp").exists()
    assert len(names) == 7 and names[-1] == backup.file_name() and pc.get("/api/health").json()["last_backup"] in names[-1]


# ---------- cloud limits and settings ----------
def test_chat_ends_before_the_server_is_stopped(api, db, monkeypatch):
    clock = [time.time()]
    monkeypatch.setattr(cloud.time, "time", lambda: clock[0])
    monkeypatch.setattr(cloud, "pc_online", lambda: False)

    def slow(body, emit=None, t_end=None):
        clock[0] += 20
        return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "add_note", "args": {"text": "x"}}}]}}]}
    monkeypatch.setattr(cloud, "llm", slow)
    r = api.post("/api/chat", json={"text": "hi", "session_id": "s"}).json()
    assert "too long" in r["reply"] and "Saving a note" in r["reply"] and len(db.t["agent_notes"]) == 3


def test_all_ai_calls_share_one_time_limit(monkeypatch):
    clock, used = [1000.0], []
    monkeypatch.setattr(cloud.time, "time", lambda: clock[0])

    def router(body, timeout=0):
        used.append(timeout); clock[0] += timeout

    def direct(body, budget=0):
        used.append(budget)
        return {}
    monkeypatch.setattr(cloud, "router_call", router)
    monkeypatch.setattr(cloud, "gemini", direct)
    cloud.llm({}, None, t_end=1020.0)
    assert sum(used) <= 20


@pytest.mark.parametrize("error", [ValueError("x"), HTTPException(502, "Database error")])
def test_every_message_gets_an_answer(api, db, monkeypatch, error):
    def broken(*a, **k):
        raise error
    monkeypatch.setattr(cloud, "pc_online", lambda: False)
    monkeypatch.setattr(cloud, "llm", broken)
    assert api.post("/api/chat", json={"text": "hi", "session_id": "s"}).status_code == 200
    assert [m["role"] for m in db.t["agent_messages"]] == ["user", "bot"]


def test_database_address_is_never_guessed(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "sb_secret_abc")
    monkeypatch.setattr(cloud._http, "request", lambda *a, **k: pytest.fail("the key must not leave"))
    with pytest.raises(HTTPException) as e:
        cloud.sb("GET", "agent_kv")
    assert "SUPABASE_URL" in e.value.detail and not TestClient(cloud.app).get("/api/ping").json()["ready"]
    body = base64.urlsafe_b64encode(json.dumps({"ref": "abcdefghijklmnopqrst"}).encode()).decode().rstrip("=")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", f"eyJx.{body}.sig")
    assert cloud.supabase_url() == "https://abcdefghijklmnopqrst.supabase.co"
    assert "supabase.co" not in (ROOT / "cloud/api/index.py").read_text(encoding="utf-8").replace("{ref}.supabase.co", "")


# ---------- web page rebuild, Windows notification ----------
def test_page_is_rebuilt_after_an_update(tmp_path):
    (tmp_path / "app").mkdir(); (tmp_path / "out").mkdir()
    (tmp_path / "app/page.tsx").write_text("a"); (tmp_path / "out/index.html").write_text("x")
    assert not ui_build.is_current(tmp_path)
    (tmp_path / "out/.built-from").write_text(ui_build.fingerprint(tmp_path))
    assert ui_build.is_current(tmp_path)
    (tmp_path / "app/page.tsx").write_text("b")
    assert not ui_build.is_current(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_notification_script_is_valid():
    script = "$null = [scriptblock]::Create($env:AGENT_SCRIPT); 'ok'"  # parses it without showing anything
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], env={**os.environ, "AGENT_SCRIPT": reminders._TOAST}, capture_output=True, text=True)
    assert "ok" in r.stdout, r.stderr

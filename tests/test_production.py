"""What keeps it working day after day: size limits, restarts, old questions, deleted chats, clean-up, the phone relay,
Google tools, and that the PC and cloud versions follow the same rules. Nothing real is touched."""

import base64
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("DEMO_MODE", "1")

from fastapi.testclient import TestClient  # noqa: E402
from google.genai import types  # noqa: E402
from test_cloud import cloud  # noqa: E402
from test_security_p2 import api, db, pc  # noqa: E402, F401

from app import agent, daily_tools, dashboard, demo_agent, google_tools, main, memory_tools as mem, relay, speech_text  # noqa: E402
from app.util import local_now  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# ---------- request size ----------
def chunks(size):
    yield b'{"text":"'
    for _ in range(size // 1000):
        yield b"a" * 1000
    yield b'"}'


def test_size_limit_counts_what_arrives(pc, api):  # noqa: F811
    h = {"content-type": "application/json"}
    for c in (pc, api):
        assert c.post("/api/notes", content=chunks(200_000), headers=h).status_code == 413
        assert c.post("/api/notes", content=chunks(2_000), headers=h).status_code == 200
        assert c.post("/api/notes", json={"text": "x" * 6000}).status_code == 422
    assert TestClient(cloud.app).post("/api/login", content=chunks(5_000_000), headers=h).status_code == 413


# ---------- restarts, old questions, deleted chats ----------
def bare_agent():
    ag = agent.Agent.__new__(agent.Agent)
    ag.sessions, ag._locks, ag._guard = {}, {}, threading.Lock()
    ag._loop = lambda s, actions=None, **kw: {"reply": "finished", "actions": actions or []}
    return ag


def waiting(ag, monkeypatch, ran):
    monkeypatch.setitem(agent.TOOL_MAP, "close_app", lambda app_name: ran.append(app_name) or "closed")
    p = {"remaining": [types.FunctionCall(name="close_app", args={"app_name": "chrome"})], "responses": [], "actions": []}
    return ag._run_calls(ag._session("s"), p)["confirm"]["id"]


def test_an_old_question_cannot_be_confirmed(monkeypatch):
    ran, ag = [], bare_agent()
    cid = waiting(ag, monkeypatch, ran)
    ag.sessions["s"]["pending"]["at"] -= agent.ASK_SECONDS + 1
    assert ag.pending_ask("s") is None
    assert "too old" in ag.confirm("s", True, cid)["reply"] and ran == []
    last = ag.sessions["s"]["contents"][-1].parts[0].function_response
    assert last.name == "close_app" and "Nothing was done" in last.response["result"]  # the history stays valid
    waiting(ag, monkeypatch, ran)
    ag.sessions["s"]["pending"]["at"] -= agent.ASK_SECONDS + 1
    assert ag.chat("s", "confirm")["reply"] == "finished" and ran == []  # an ordinary message now
    demo = demo_agent.DemoAgent()
    demo.chat("s", "chrome band karo")
    demo._asked["s"] -= agent.ASK_SECONDS + 1
    assert demo.pending_ask("s") is None and "pending nahi" in demo.confirm("s", True, "x")["reply"]


def test_the_chat_is_still_known_after_a_restart(pc):  # noqa: F811
    dashboard.record("s", "My dog is Bruno", {"reply": "Nice name!"})
    ag = bare_agent()
    ag.history = dashboard.recent_messages
    ag.chat("s", "What is my dog called?")
    assert [(c.role, c.parts[0].text) for c in ag.sessions["s"]["contents"]] == [
        ("user", "My dog is Bruno"), ("model", "Nice name!"), ("user", "What is my dog called?")]


def test_reset_and_delete_really_forget(pc, monkeypatch):  # noqa: F811
    forgotten = []

    class A:
        def reset(self, sid): pass
        def forget(self, sid): forgotten.append(sid)
    monkeypatch.setattr(main, "_agent", A())
    dashboard.record("s", "secret", {"reply": "ok"})
    pc.post("/api/reset", json={"session_id": "s"})
    assert dashboard.recent_messages("s") == []
    pc.delete("/api/sessions/s")
    assert forgotten == ["s"]


def test_memory_use_stays_bounded():
    ag = bare_agent()
    for i in range(agent.MAX_SESSIONS * 3):
        ag._session(f"s{i}")
    assert len(ag.sessions) <= agent.MAX_SESSIONS


# ---------- small corrections ----------
def test_a_reminder_in_the_past_is_refused(pc):  # noqa: F811
    assert "already passed" in mem.add_reminder("x", at_time="2020-01-01 09:00") and mem._load()["reminders"] == []
    assert "Reminder set" in mem.add_reminder("x", at_time=(local_now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"))


def test_ticking_a_task_checks_which_one(pc, api, db):  # noqa: F811
    mem.add_todo("a")
    assert pc.post("/api/todos/0/toggle", params={"expect": "b"}).status_code == 409 and not mem._load()["todos"][0]["done"]
    assert pc.post("/api/todos/0/toggle", params={"expect": "a"}).status_code == 200 and mem._load()["todos"][0]["done"]
    cloud.add_todo("c")
    assert api.post("/api/todos/1/toggle", params={"expect": "x"}).status_code == 409 and api.post("/api/todos/1/toggle", params={"expect": "c"}).status_code == 200


@pytest.mark.parametrize("text,spoken", [("₹1.5 lakh", "1.5 lakh rupees"), ("Rs 2 crore", "2 crore rupees"), ("₹20k", "20 thousand rupees"),
                                         ("₹1,500", "1500 rupees"), ("₹50/kg", "50 rupees per kilo"), ("veg/non-veg", "veg or non-veg"), ("₹2 लाख", "2 लाख रुपये")])
def test_money_is_read_naturally(text, spoken):
    assert speech_text.for_speech(text) == spoken


# ---------- cloud housekeeping ----------
def test_cloud_config_tells_strangers_nothing(api):  # noqa: F811
    assert TestClient(cloud.app).get("/api/config").json() == {"cloud": True, "needs_setup": []}
    assert api.get("/api/config").json()["user_name"]


def test_old_rows_are_removed_once_a_day(db):  # noqa: F811
    for k, age in (("rate:x", 3), ("act:x", 3), ("rate:new", 0), ("google", 300), ("signedout:x", 20)):
        db("POST", "agent_kv", body={"key": k, "value": {}, "updated_at": (cloud.now() - timedelta(days=age)).isoformat()})
    for status, age in (("done", 40), ("done", 1), ("pending", 40)):
        db("POST", "agent_jobs", body={"status": status, "created_at": (cloud.now() - timedelta(days=age)).isoformat()})
    cloud.clean_up()
    assert {r["key"] for r in db.t["agent_kv"]} == {"rate:new", "google", "signedout:x", "cleaned"} and len(db.t["agent_jobs"]) == 2
    db("POST", "agent_kv", body={"key": "rate:y", "value": {}, "updated_at": "2020-01-01T00:00:00+05:30"})
    cloud.clean_up()
    assert any(r["key"] == "rate:y" for r in db.t["agent_kv"])  # not again on the same day


def test_pc_is_given_cloud_reminders_nobody_saw(api, db):  # noqa: F811
    at = lambda s: (cloud.now() - timedelta(seconds=s)).isoformat()  # noqa: E731
    db("POST", "agent_reminders", body={"text": "tea", "due_at": at(200)})
    db("POST", "agent_reminders", body={"text": "fresh", "due_at": at(5)})
    assert api.get("/api/pc/poll").json() == {"job": None, "reminders": ["tea"]}
    assert cloud.unseen_reminders() == [] and not db.t["agent_reminders"][0]["delivered"]


# ---------- the phone relay, start to finish ----------
def test_relay_runs_a_job_and_reports_back(db, monkeypatch):  # noqa: F811
    server, shown, stop = TestClient(cloud.app), [], threading.Event()

    class PcAgent:
        def _execute(self, call): return "done"
        def chat(self, sid, text):
            self._execute(type("C", (), {"name": "open_app"}))
            return {"reply": f"did {text}", "actions": [{"tool": "open_app", "result": "ok"}]}
        def confirm(self, sid, approved, cid): raise ValueError("boom")

    r = relay.Relay("http://localhost", "wrong-first", PcAgent(), stop)

    class Http:  # the relay's HTTP client, wired straight to the cloud app
        def post(self, url, **k): return self.request("POST", url, **k)
        def request(self, method, url, timeout=None, **k):
            if url.endswith("/api/pc/poll") and len(done) >= 3:
                stop.set()
                raise httpx.ConnectError("end of test")
            if url.endswith("/api/pc/result"):
                done.append(k["json"])
            return server.request(method, url.replace("http://localhost", ""), **k)
    done = []
    r.http = Http()
    monkeypatch.setattr(relay, "notify", shown.append)
    with pytest.raises(RuntimeError, match="CLOUD_PIN"):
        r.login()
    r.pin, r.token = "123456", "expired"
    for kind, payload in (("chat", {"text": "x"}), ("confirm", {"approved": True, "confirm_id": "1"}), ("odd", {})):
        db("POST", "agent_jobs", body={"session_id": "s", "kind": kind, "payload": payload, "status": "pending", "created_at": cloud.now().isoformat()})
    db("POST", "agent_reminders", body={"text": "tea", "due_at": (cloud.now() - timedelta(minutes=3)).isoformat()})
    r.loop()
    results = [j["result"] for j in db.t["agent_jobs"]]
    assert results[0]["reply"] == "did x" and "boom" in results[1]["reply"] and "Unknown job" in results[2]["reply"] and shown == ["tea"]
    assert cloud.kv_get("actpc:s")["steps"][0]["tool"] == "open_app"


def test_relay_refuses_an_unencrypted_address():
    with pytest.raises(SystemExit):
        relay.Relay("http://example.com", "p", object())


# ---------- Google ----------
class G:
    """A stand-in for Google's client: any chain of calls works, execute() answers by the last method name."""

    def __init__(self, answers, log=None, name=""):
        self.answers, self.log, self.name = answers, log if log is not None else [], name

    def __getattr__(self, name):
        def call(**k):
            if k:
                self.log.append((name, k))
            return G(self.answers, self.log, name)
        return call

    def execute(self):
        a = self.answers[self.name]
        if isinstance(a, Exception):
            raise a
        return a


def b64(s): return base64.urlsafe_b64encode(s.encode()).decode()


def test_gmail_tools(monkeypatch):
    head = [{"name": "From", "value": 'Riya Shah <riya@example.com>'}, {"name": "Subject", "value": "Hello"}, {"name": "To", "value": "me@example.com"}]
    g = G({"list": {"messages": [{"id": "m1"}]}, "get": {"snippet": "hi", "payload": {"headers": head, "mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<b>html</b>")}}, {"mimeType": "text/plain", "body": {"data": b64("नमस्ते plain")}}]}},
        "create": {"id": "d1"}, "send": {}})
    monkeypatch.setattr(google_tools, "_gmail", lambda: g)
    assert "[id:m1] Riya Shah: Hello" in google_tools.gmail_list_unread() and "riya@example.com" in google_tools.find_email_address("riya")
    assert "नमस्ते plain" in google_tools.gmail_read("m1")
    assert "Draft created" in google_tools.gmail_create_draft("a@b.co", "s", "b") and "Email sent" in google_tools.gmail_send("A <a@b.co>, c@d.in", "s", "b")
    assert "valid email" in google_tools.gmail_send("riya", "s", "b")
    raw = base64.urlsafe_b64decode([k for n, k in g.log if n == "send"][0]["body"]["raw"]).decode()
    assert "to: A <a@b.co>, c@d.in" in raw
    assert "error" in google_tools.gmail_send("a@b.co", "s\nBcc: evil@x.co", "b").lower()  # no smuggled headers
    monkeypatch.setattr(google_tools, "_gmail", lambda: G({"list": RuntimeError("quota")}))
    assert "quota" in google_tools.gmail_search("x")


@pytest.mark.parametrize("read", [google_tools._body_text, cloud._body_text])
def test_mail_that_is_only_html_can_be_read(read):
    page = "<html><head><title>T</title><style>p{color:red}</style></head><body><p>Hi&nbsp;Om,</p><p>Fee: &#8377;500</p><script>x()</script></body></html>"
    part = {"mimeType": "multipart/mixed", "parts": [{"mimeType": "text/plain", "filename": "log.txt", "body": {"data": b64("attached")}},
                                                     {"mimeType": "text/html", "body": {"data": b64(page).rstrip("=")}}]}
    assert read(part) == "Hi Om,\nFee: ₹500"
    assert read({}) == ""


def test_calendar_tools(monkeypatch):
    ev = {"id": "e1", "summary": "Sync", "start": {"dateTime": "2099-01-05T10:00:00+05:30"}, "end": {"dateTime": "2099-01-05T11:00:00+05:30"}}
    c = G({"list": {"items": [ev]}, "insert": ev, "get": ev, "update": ev, "delete": {}})
    monkeypatch.setattr(google_tools, "_calendar", lambda: c)
    assert "Sync" in google_tools.calendar_list_events("2099-01-05")
    google_tools.calendar_add_event("Sync", "2099-01-05 10:00", 30, attendees="a@b.co")
    sent = [k for n, k in c.log if n == "insert"][0]
    assert sent["sendUpdates"] == "all" and sent["body"]["end"]["dateTime"].startswith("2099-01-05T10:30")
    free = google_tools.calendar_find_free_time("2099-01-05", days=1)
    assert "09:00 AM - 10:00 AM" in free and "11:00 AM - 09:00 PM" in free
    assert "Event cancelled" in google_tools.calendar_delete_event("e1") and "format" in google_tools.calendar_add_event("x", "tomorrow")


def test_google_clients_are_not_shared_between_threads(monkeypatch):
    import googleapiclient.discovery as d
    monkeypatch.setattr(google_tools, "get_credentials", lambda *a: object())
    monkeypatch.setattr(d, "build", lambda *a, **k: object())
    barrier = threading.Barrier(2)

    def one():
        barrier.wait(5)
        a = google_tools._service("gmail", "v1")
        return a, a is google_tools._service("gmail", "v1")
    with ThreadPoolExecutor(2) as ex:
        (a, same1), (b, same2) = [f.result() for f in [ex.submit(one), ex.submit(one)]]
    assert a is not b and same1 and same2


# ---------- the PC and the cloud follow the same rules ----------
def test_pc_and_cloud_agree():
    assert cloud.PROFILE_FIELDS == daily_tools.PROFILE_FIELDS and cloud.MAX_FACTS == mem.MAX_FACTS and cloud._FILLER == mem._FILLER
    facts = ["likes tea", "Om likes tea", "likes no tea", "Riya likes tea", "Flat 12", "Flat 14", "चाय पसंद है", ""]
    for a in facts:
        for b in facts:
            assert cloud._same(a, b) == mem._same(a, b) and cloud._similar(a, b) == mem._similar(a, b), (a, b)
    for f in ("phone", "address", "full_name"):
        for v in ("4111 1111 1111 1111", "+91 98765 43210", "1234 5678 9012", "122001"):
            assert cloud._holds_card_or_id(f, v) == daily_tools._holds_card_or_id(f, v)
    pc_paths, cloud_paths = main.app.openapi()["paths"], cloud.app.openapi()["paths"]
    ui = (ROOT / "web/lib/store.ts").read_text(encoding="utf-8")
    used = set(re.findall(r'"(/api/[a-z_/]+?)/?["?]', ui)) - {"/api/jobs", "/api/google/start", "/api/cancel", "/api/wake"}  # one-sided by design
    for path in used:
        assert any(p.startswith(path) for p in pc_paths) and any(p.startswith(path) for p in cloud_paths), path
    assert len(used) > 12


def test_every_package_has_an_exact_version():
    for name in ("constraints.txt", "constraints-extra.txt", "cloud/requirements.txt"):
        lines = [x for x in (ROOT / name).read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        assert lines and all("==" in x for x in lines), name
    listed = {re.split(r"[>=<\[ ;]", x)[0].lower() for x in (ROOT / "requirements.txt").read_text().splitlines() if x}
    pinned = {x.split("==")[0].split("[")[0].lower() for x in (ROOT / "constraints.txt").read_text().splitlines()}
    assert listed <= pinned

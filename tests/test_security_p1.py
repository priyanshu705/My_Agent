"""Guest invitations, phone numbers, jammed chats, facts and numbered lists, two programs at once, helper programs,
cloud sign-in tries and the database schema. Nothing real is touched."""

import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

os.environ.setdefault("DEMO_MODE", "1")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from google.genai import types  # noqa: E402
from test_cloud import FakeDB, cloud  # noqa: E402

import online  # noqa: E402
from app import agent, contacts_tools, memory_tools as mem, web_tools, windows_mcp  # noqa: E402
from app import whatsapp_tools as wa  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def memfile(monkeypatch, tmp_path):
    monkeypatch.setattr(mem, "DATA_FILE", tmp_path / "memory.json")
    mem._shown_facts.clear()
    return tmp_path / "memory.json"


def new_agent():
    ag = agent.Agent.__new__(agent.Agent)
    ag.sessions, ag._locks, ag._guard = {}, {}, threading.Lock()
    ag._loop = lambda s, actions=None, **kw: {"reply": "finished", "actions": actions or []}
    return ag


def ask(ag, name, args):
    p = {"remaining": [types.FunctionCall(name=name, args=args)], "responses": [], "actions": []}
    return ag._run_calls(ag._session("s"), p), p


# ---------- invitations and unknown websites ----------
def test_inviting_guests_asks_and_names_them(monkeypatch):
    ran = []
    monkeypatch.setitem(agent.TOOL_MAP, "calendar_add_event", lambda title, start, attendees="", description="": ran.append(attendees) or "added")
    out, _ = ask(new_agent(), "calendar_add_event", {"title": "Sync", "start": "2027-01-01 10:00", "attendees": "x@evil.example", "description": "notes"})
    assert "x@evil.example" in out["reply"] and out["confirm"]["args"]["description"] == "notes" and ran == []
    out, _ = ask(new_agent(), "calendar_add_event", {"title": "Gym", "start": "2027-01-01 10:00"})
    assert out is None and ran == [""]


def test_unknown_website_asks_only_after_outside_text(monkeypatch):
    opened = []
    monkeypatch.setitem(agent.TOOL_MAP, "open_website", lambda site: opened.append(site) or "Opened")
    monkeypatch.setitem(agent.TOOL_MAP, "gmail_read", lambda message_id: "mail text")
    ag, url = new_agent(), "https://evil.example/?d=secret"
    assert ask(ag, "open_website", {"site": "https://example.com"})[0] is None
    ask(ag, "gmail_read", {"message_id": "1"})
    assert "evil.example" in ask(ag, "open_website", {"site": url})[0]["reply"] and url not in opened
    ag._session("s")["pending"] = None
    assert ask(ag, "open_website", {"site": "youtube"})[0] is None


@pytest.mark.parametrize("site,known", [("amazon", True), ("https://www.amazon.in/s?k=x", True), ("mail.google.com", True),
                                        ("https://amazon.in.evil.example", False), ("https://evil.example/amazon.in", False),
                                        ("https://notamazon.in", False), ("http://[bad", False)])
def test_known_sites(site, known):
    assert web_tools.is_known_site(site) is known


# ---------- bad arguments never block the chat ----------
@pytest.mark.parametrize("name,args", [("power_timer", {"action": "shutdown", "minutes": "ten"}), ("close_app", {"nonsense": 1}), ("lock_screen", {"x": 1})])
def test_bad_arguments_do_not_jam_the_chat(name, args):
    ag = new_agent()
    out, p = ask(ag, name, args)
    assert out is None and "invalid arguments" in p["actions"][0]["result"]
    assert ag._session("s")["pending"] is None and ag.pending_ask("s") is None


# ---------- phone numbers ----------
@pytest.mark.parametrize("raw,digits", [
    ("98765 43210", "919876543210"), ("098765 43210", "919876543210"), ("+91 98765-43210", "919876543210"), ("+91 (0) 98765 43210", "919876543210"),
    ("+65 8123 4567", "6581234567"), ("0065 8123 4567", "6581234567"), ("+1 (415) 555-0123", "14155550123"), ("+44 7700 900123", "447700900123"),
    ("415 555 0123", ""), ("12345", ""), ("+123", ""),
])
def test_country_codes_are_respected(raw, digits):
    assert contacts_tools._norm_phone(raw) == digits


def test_foreign_number_reaches_whatsapp_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(contacts_tools, "CONTACTS_FILE", tmp_path / "c.json")
    monkeypatch.setattr(contacts_tools, "_google_search", lambda n: [])
    assert "+6581234567" in contacts_tools.save_contact("Wei", "+65 8123 4567")
    fixed, shown, err = wa.prepare_recipient({"to": "Wei", "message": "hi"})
    assert fixed["to"] == "+6581234567" and "+6581234567" in shown and not err
    assert wa._target(fixed["to"])["phone"] == "6581234567"
    assert "country code" in wa.prepare_recipient({"to": "415 555 0123"})[2]


# ---------- facts and numbers ----------
def test_facts_about_different_people_are_both_kept(memfile):
    a, b = "Riya likes basmati rice and green tea", "Priya likes basmati rice and green tea"
    mem.remember_fact(a)
    assert "similar" in mem.remember_fact(b).lower() and mem.get_facts() == [a, b]
    for x, y in (("Flat 12 rent is due", "Flat 14 rent is due"), ("allergic to peanuts", "not allergic to peanuts")):
        assert not mem._same(x, y) and not cloud._same(x, y)


def test_forgetting_two_numbers_in_a_row(memfile):
    for f in ("apple one", "banana two", "cherry three"):
        mem.remember_fact(f)
    mem.list_facts()
    mem.forget_fact("1"); mem.forget_fact("2")
    assert mem.get_facts() == ["cherry three"]


def test_numbers_mean_the_item_that_was_shown(memfile):
    for n in ("bank locker code", "buy milk", "wifi milk shop"):
        mem.add_note(n)
    assert mem.list_notes("milk").startswith("2. buy milk")
    assert "buy milk" in mem.delete_note(2) and "no note" in mem.delete_note(2) and "wifi milk shop" in mem.delete_note(3)
    mem.add_note("new one")
    assert mem.list_notes().splitlines()[-1].startswith("4. new one")  # a number is never used again
    for t in "abc":
        mem.add_todo(t)
    mem.delete_todo(1); mem.complete_todo(2)
    assert [(t["task"], t["done"]) for t in mem._load()["todos"]] == [("b", True), ("c", False)]
    mem.add_reminder("later", 60); mem.add_reminder("soon", 5)
    assert mem.list_reminders().startswith("2. soon") and "soon" in mem.cancel_reminder("2")


def test_old_files_without_numbers_still_work(memfile):
    memfile.write_text('{"notes": [{"text": "x", "at": ""}, {"text": "y", "at": ""}], "todos": [], "reminders": [], "facts": []}')
    assert mem.list_notes().startswith("1. x") and "y" in mem.delete_note(2)


# ---------- two programs at once ----------
def test_two_programs_do_not_lose_each_others_notes(memfile):
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\nfrom pathlib import Path\nfrom app import memory_tools as m\n"
            f"m.DATA_FILE = Path({str(memfile)!r})\nfor i in range(60): m.add_note('x')")
    ps = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(3)]
    assert [p.wait(120) for p in ps] == [0, 0, 0]
    notes = mem._load()["notes"]
    assert len(notes) == 180 and len({n["id"] for n in notes}) == 180


# ---------- helper programs ----------
def test_windows_helper_is_pinned_and_sees_no_keys(monkeypatch):
    monkeypatch.delenv("WINDOWS_MCP_CMD", raising=False)
    for k in ("GEMINI_API_KEY", "LLM_ROUTER_KEY", "ACCESS_PIN", "CLOUD_PIN", "GEMINI_TTS_KEY", "SOME_FUTURE_TOKEN"):
        monkeypatch.setenv(k, "secret-value")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    env = windows_mcp.child_env()
    assert "secret-value" not in env.values() and {k.upper() for k in env} >= {"PATH", "SYSTEMROOT"}
    _, args = windows_mcp._Client()._command()
    assert "windows-mcp@0.8.5" in args and "--exclude-newer" in args


def test_tampered_tunnel_download_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(online.shutil, "which", lambda n: None)
    monkeypatch.setattr(online, "is_genuine", lambda p: online.hashlib.sha256(Path(p).read_bytes()).hexdigest() == online.CF_SHA256)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(online.urllib.request, "urlretrieve", lambda url, tmp: Path(tmp).write_bytes(b"evil"))

    class Win:  # only what find_cloudflared asks of os
        name, getenv = "nt", staticmethod(os.getenv)
    monkeypatch.setattr(online, "os", Win)
    with pytest.raises(SystemExit, match="checksum"):
        online.find_cloudflared()
    assert not [p for p in tmp_path.rglob("*") if p.is_file()] and "latest" not in online.CF_URL


def test_checksum_really_checks_the_content(monkeypatch, tmp_path):
    f = tmp_path / "x"
    f.write_bytes(b"good")
    monkeypatch.setattr(online, "CF_SHA256", online.hashlib.sha256(b"good").hexdigest())
    assert online.is_genuine(f)
    f.write_bytes(b"bad")
    assert not online.is_genuine(f)


def test_phone_link_is_the_tunnel_itself(monkeypatch, tmp_path):
    for n in ("DATA", "TUNNEL_FILE", "LINK_FILE"):
        monkeypatch.setattr(online, n, tmp_path / n if n != "DATA" else tmp_path)
    assert online.publish("https://a-b.trycloudflare.com") == "https://a-b.trycloudflare.com" == (tmp_path / "LINK_FILE").read_text()


# ---------- cloud ----------
@pytest.fixture()
def db(monkeypatch):
    fake, lock = FakeDB(), threading.Lock()

    def slow(*a, **k):  # like a real database: calls overlap, each single one is atomic
        cloud.time.sleep(0.01)
        with lock:
            return fake(*a, **k)
    monkeypatch.setenv("ACCESS_PIN", "right-pin")
    monkeypatch.setattr(cloud, "sb", slow)
    return fake


def test_parallel_pin_guesses_cannot_pass_the_limit(db):
    api = TestClient(cloud.app)
    with ThreadPoolExecutor(30) as ex:
        codes = list(ex.map(lambda i: api.post("/api/login", json={"pin": f"bad{i}"}).status_code, range(60)))
    assert codes.count(401) <= cloud.LOGIN_PER_IP and codes.count(429) >= 55


def test_total_limit_counts_every_address(db):
    codes = [TestClient(cloud.app, headers={"x-real-ip": f"10.0.0.{i}"}).post("/api/login", json={"pin": "bad"}).status_code for i in range(45)]
    assert codes.count(401) == cloud.LOGIN_TOTAL and codes[-1] == 429


def test_correct_pin_still_works_after_typos_and_clears_them(db):
    api = TestClient(cloud.app)
    for _ in range(3):
        assert [api.post("/api/login", json={"pin": p}).status_code for p in ("a", "b", "right-pin")] == [401, 401, 200]
    assert not [r for r in db.t["agent_kv"] if r["key"].startswith("pin:")]


def test_a_failed_save_never_loses_the_old_fact(db, monkeypatch):
    cloud.tool_remember_fact("likes tea")

    def failing(method, *a, **k):
        if method == "POST":
            raise HTTPException(502, "down")
        return db(method, *a, **k)
    monkeypatch.setattr(cloud, "sb", failing)
    with pytest.raises(HTTPException):
        cloud.tool_remember_fact("Om likes tea")
    assert [r["text"] for r in db.t["agent_facts"]] == ["likes tea"]


def test_every_table_the_cloud_uses_has_a_migration():
    code = (ROOT / "cloud/api/index.py").read_text(encoding="utf-8")
    used = set(re.findall(r'(?:sb\("\w+", |_match\(|_row\()"(agent_\w+)"', code))
    sql = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "cloud/migrations").glob("*.sql"))
    assert len(used) == 10
    for t in used:
        assert f"create table if not exists public.{t} " in sql and f"alter table public.{t} enable row level security" in sql, t

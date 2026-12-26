"""The approval gate, who counts as "this PC", WhatsApp recipients, expired phone commands and damaged data files.
Nothing real is touched: test pages, a fake database and temporary files only."""

import json
import os
from datetime import timedelta

import pytest

os.environ.setdefault("DEMO_MODE", "1")

from fastapi.testclient import TestClient  # noqa: E402
from test_cloud import FakeDB, cloud  # noqa: E402

from app import agent, browser_tools as bt, contacts_tools, dashboard, demo_agent, main, memory_tools as mem, util  # noqa: E402
from app import whatsapp_tools as wa  # noqa: E402


# ---------- 1. money and submissions always ask ----------
@pytest.mark.parametrize("label", [
    "Place order", "Buy Now", "Pay ₹500", "Order now", "Checkout", "Proceed to checkout", "Continue", "Easy Apply", "Apply", "Reserve",
    "Donate", "Transfer", "Place bid", "Post", "Proceed", "Swipe to order", "ऑर्डर करें", "भुगतान करें", "Send message",
    "Complete checkout", "Delete", "Bestellen", "Yes", "",
])
def test_unknown_or_final_buttons_ask(label):
    assert bt.click_risk(label, tag="button", type_="submit")


@pytest.mark.parametrize("label", ["Search", "Add to cart", "ADD", "Filters", "Apply filters", "Next", "Show more", "Continue shopping",
                                   "Accept all cookies", "Select seat", "25", "+"])
def test_harmless_buttons_do_not_ask(label):
    assert bt.click_risk(label, tag="button", type_="submit") is None


def test_links_open_pages_but_final_or_scripted_ones_ask():
    assert bt.click_risk("Basmati Rice 5 kg", tag="a", href="/dp/1") is None
    assert bt.click_risk("Order now", tag="a", href="/order")
    assert bt.click_risk("Go", tag="a", href="/x", scripted=True) and bt.click_risk("Go", tag="a", href="#")
    assert bt.click_risk("Add to Cart", hint="submit.add-to-cart", tag="input", type_="submit") is None


PAGE = """<script>window.hits=[]</script>
<form onsubmit="hits.push('SUBMITTED');return false"><input aria-label="Quantity" value="1"><button>Place order</button></form>
<button onclick="hits.push('ORDERED')">Order now</button>
<form onsubmit="hits.push('SEARCHED');return false"><input type="search" aria-label="Search products"><button>Search</button></form>"""


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright

    def start():
        pw = sync_playwright().start()
        for kw in ({}, {"executable_path": "/opt/pw-browsers/chromium"}, {"channel": "chrome"}, {"channel": "msedge"}):
            try:
                ctx = pw.chromium.launch(**kw).new_context()
                bt._state.update(pw=pw, ctx=ctx, page=ctx.new_page())
                return bt._state["page"]
            except Exception:
                continue
        pw.stop()
        return None
    p = bt._run(start)
    if p is None:
        pytest.skip("no browser here")
    yield p

    def stop():
        bt._state["ctx"].browser.close()
        bt._state["pw"].stop()
        bt._state.update(pw=None, ctx=None, page=None)
    bt._run(stop)


@pytest.fixture()
def shop(page):
    bt._run(lambda: page.set_content(PAGE))
    return lambda: bt._run(lambda: page.evaluate("() => window.hits"))


def test_no_keyboard_or_click_way_around_the_question(shop):
    assert "Blocked" in bt.browser_click(2) and "Blocked" in bt.browser_click(3)
    assert "Blocked" in bt.browser_type(1, "2", True)
    bt.browser_type(1, "2")
    for key in ("Enter", "NumpadEnter", "Space", " ", "Control+Enter"):
        assert "Blocked" in bt.browser_press(key), key
    bt.browser_press("Tab")
    assert shop() == []
    bt.browser_type(4, "rice", True)  # searching still works
    assert shop() == ["SEARCHED"]


def test_final_click_needs_the_button_the_user_saw(shop, page):
    assert "nothing was clicked" in bt.browser_click_final(3, "x") and shop() == []  # never shown to the user
    assert bt.confirm_context({"element": 3})["button"] == "Order now"
    bt._run(lambda: page.evaluate("() => { document.querySelectorAll('button')[1].innerText = 'Pay 9999' }"))
    assert "nothing was clicked" in bt.browser_click_final(3, "x") and shop() == []
    bt.confirm_context({"element": 3})
    bt.browser_click_final(3, "x")
    assert shop() == ["ORDERED"]


# ---------- 2 + 3. only the app's own page on this PC skips the login ----------
@pytest.fixture()
def pc(monkeypatch, tmp_path):
    monkeypatch.setenv("ACCESS_PIN", "123456")
    monkeypatch.setattr(mem, "DATA_FILE", tmp_path / "memory.json")

    def call(host="localhost:8000", **headers):
        c = TestClient(main.app, client=("127.0.0.1", 50000), base_url=f"http://{host}")
        return c.post("/api/todos", json={"text": "x"}, headers={k.replace("_", "-"): v for k, v in headers.items()}).status_code
    return call


def test_own_page_needs_no_login(pc):
    assert pc() == 200 and pc(origin="http://localhost:8000") == 200 and pc("127.0.0.1:8000") == 200 and pc("[::1]:8000") == 200


@pytest.mark.parametrize("host,origin", [
    ("evil.example:8000", None), ("evil.example:8000", "http://evil.example:8000"), ("localhost:8000", "https://evil.example"),
    ("localhost:8000", "https://my-agent-ui-three.vercel.app"), ("localhost:8000", "null"), ("localhost:8000", "http://localhost:3000"),
    ("localhost.evil.example", None),
])
def test_other_websites_are_not_the_user(pc, host, origin):
    assert pc(host, **({"origin": origin} if origin else {})) == 401


def test_no_website_is_trusted_by_default(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    assert dashboard.allowed_origins() == []


# ---------- 4. WhatsApp names the exact person, or asks ----------
def test_pick_chat_prefers_the_exact_name_and_never_guesses():
    assert wa.pick_chat(["Rahul Sharma (Boss)", "Rahul"], "rahul") == "Rahul"
    assert wa.pick_chat(["Rahul Sharma"], "Rahul") == "Rahul Sharma"
    with pytest.raises(LookupError, match="Several"):
        wa.pick_chat(["Rahul Sharma", "Rahul Verma"], "Rahul")
    with pytest.raises(LookupError, match="not found"):
        wa.pick_chat(["Mom"], "Rahul")


def test_chat_list_ignores_message_previews(page):
    html = """<div id="pane-side"><div role="row"><span title="Office">Office</span><span title="Rahul">Rahul</span></div>
    <div role="row"><span title="Rahul Sharma">Rahul Sharma</span></div>
    <div role="row"><span title="Rahul" onclick="document.title='right'">Rahul</span></div></div>
    <input aria-label="Search chats"><footer><div contenteditable="true" style="width:90px;height:20px"></div></footer>"""

    def go():
        page.set_content(html)
        return wa._open_chat_by_name(page, "Rahul"), page.title()
    assert bt._run(go) == ("Rahul", "right")


@pytest.fixture()
def contacts(monkeypatch, tmp_path):
    monkeypatch.setattr(contacts_tools, "CONTACTS_FILE", tmp_path / "contacts.json")
    monkeypatch.setattr(contacts_tools, "_google_search", lambda name: [])
    return contacts_tools.save_contact


def _agent_ask(args):
    import threading

    from google.genai import types
    ag = agent.Agent.__new__(agent.Agent)
    ag.sessions, ag._locks, ag._guard = {}, {}, threading.Lock()
    ag._loop = lambda s, actions=None, **kw: {"reply": "finished", "actions": actions or []}
    p = {"remaining": [types.FunctionCall(name="whatsapp_send", args=args)], "responses": [], "actions": []}
    return ag, ag._run_calls(ag._session("s"), p), p


def test_question_shows_the_number_and_sending_uses_it(contacts, monkeypatch):
    contacts("Rahul Sharma", "9876543210")
    sent = []
    monkeypatch.setattr(wa, "_run", lambda fn, *a, **k: sent.append(a[0]) or "WhatsApp message sent")
    ag, ask, _ = _agent_ask({"to": "Rahul", "message": "hi"})
    assert "Rahul Sharma (+919876543210)" in ask["reply"] and ask["confirm"]["args"]["to"] == "Rahul Sharma (+919876543210)"
    contacts("Rahul", "9000000000")  # a later contact change must not redirect the confirmed message
    ag.chat("s", "confirm")
    assert [t["phone"] for t in sent] == ["919876543210"]


def test_several_people_means_no_question_and_nothing_sent(contacts, monkeypatch):
    contacts("Rahul Sharma", "9876543210")
    contacts("Rahul Verma", "9876543211")
    monkeypatch.setattr(wa, "_run", lambda *a, **k: pytest.fail("must not open WhatsApp"))
    _, ask, p = _agent_ask({"to": "Rahul", "message": "hi"})
    assert ask is None and "Several contacts" in p["actions"][0]["result"] and "Rahul Verma" in p["actions"][0]["result"]
    out = demo_agent.DemoAgent().chat("s", "Rahul ko whatsapp karo ki hello")
    assert "Several contacts" in out["reply"] and "confirm" not in out


def test_chat_name_is_fixed_before_the_question(contacts, monkeypatch):
    monkeypatch.setattr(wa, "_run", lambda fn, *a, **k: ("Rahul Sharma (Boss)", ""))
    _, ask, p = _agent_ask({"to": "Rahul", "message": "hi"})
    assert "Rahul Sharma (Boss)" in ask["reply"] and p["remaining"][0].args["to"] == "chat:Rahul Sharma (Boss)"
    assert wa._target("chat:Rahul Sharma (Boss)")["exact"]


# ---------- 5. damaged files are kept and restored ----------
def test_damaged_memory_is_restored_from_its_backup(monkeypatch, tmp_path):
    f = tmp_path / "memory.json"
    monkeypatch.setattr(mem, "DATA_FILE", f)
    util.pop_warnings()
    mem.add_note("important")
    f.write_text(f.read_text(encoding="utf-8")[:-20], encoding="utf-8")
    mem.add_note("new")
    assert [n["text"] for n in mem._load()["notes"]] == ["important", "new"]
    assert len(list(tmp_path.glob("memory.json.corrupt-*"))) == 1 and "restored" in util.pop_warnings()[0]


@pytest.mark.parametrize("junk", [b"", b"\x00" * 50, b"\xff\xfe{", b"[1, 2]"])
def test_damaged_file_without_backup_is_kept(tmp_path, junk):
    f = tmp_path / "x.json"
    f.write_bytes(junk)
    assert util.read_json(f, {"a": []}) == {"a": []}
    assert next(tmp_path.glob("x.json.corrupt-*")).read_bytes() == junk and "no usable backup" in util.pop_warnings()[0]


def test_deleted_data_does_not_stay_in_the_backup(monkeypatch, tmp_path):
    monkeypatch.setattr(mem, "DATA_FILE", tmp_path / "memory.json")
    mem.remember_fact("private thing")
    mem.forget_fact("private thing")
    assert not any("private" in p.read_text(encoding="utf-8") for p in tmp_path.iterdir())


def test_unreadable_file_is_an_error_not_an_empty_one(monkeypatch, tmp_path):
    f = tmp_path / "memory.json"
    monkeypatch.setattr(mem, "DATA_FILE", f)
    mem.add_note("important")
    before = f.read_bytes()

    def locked(*a):
        raise PermissionError("locked")
    monkeypatch.setattr(util, "_parse", locked)
    with pytest.raises(PermissionError):
        mem.add_note("new")
    assert f.read_bytes() == before


def test_the_user_is_told(monkeypatch):
    util._warnings[:] = ["file was damaged"]
    c = TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")
    assert "file was damaged" in c.post("/api/reminders/poll", json={}).json()["notices"]


# ---------- 6. an expired phone command never runs ----------
@pytest.fixture()
def jobs(monkeypatch):
    db = FakeDB()
    monkeypatch.setenv("ACCESS_PIN", "123456")
    monkeypatch.setattr(cloud, "sb", db)
    monkeypatch.setattr(cloud, "rate_ok", lambda *a: True)
    monkeypatch.setitem(cloud._side_work, "at", 0.0)
    clock = iter(range(0, 10**6, 30))
    monkeypatch.setattr(cloud.time, "sleep", lambda s: next(clock))
    api = TestClient(cloud.app, headers={"Authorization": "Bearer " + cloud.make_token()})

    def add(age):
        at = (cloud.now() - timedelta(seconds=age)).isoformat()
        return db("POST", "agent_jobs", body={"session_id": "s", "kind": "chat", "payload": {}, "status": "pending", "result": None, "created_at": at})[0]["id"]
    return api, db, add


def test_poll_skips_and_closes_old_jobs(jobs):
    api, db, add = jobs
    old, fresh = add(9 * 3600), add(5)
    assert api.get("/api/pc/poll").json()["job"]["id"] == fresh
    row = next(r for r in db.t["agent_jobs"] if r["id"] == old)
    assert row["status"] == "done" and row["result"]["error"] == "expired"


def test_telling_the_user_it_expired_also_cancels_it(jobs):
    api, db, add = jobs
    jid = add(200)
    cloud.kv_set("pcpend:s", {"cid": "newer"})
    for _ in range(2):
        r = api.get(f"/api/jobs/{jid}").json()
        assert r["status"] == "expired" and "will not run" in r["reply"]
    assert db.t["agent_jobs"][0]["status"] == "done" and cloud.kv_get("pcpend:s") == {"cid": "newer"}
    assert json.dumps(db.t["agent_jobs"][0]["result"])


def test_a_waiting_job_is_still_running(jobs):
    api, _, add = jobs
    assert api.get(f"/api/jobs/{add(20)}").json() == {"status": "running"}

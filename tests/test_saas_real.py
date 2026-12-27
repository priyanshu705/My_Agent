"""The version with accounts, against a real Supabase stack: Postgres, PostgREST and Supabase Auth with a mailbox.

Set SAAS_STACK to the file that `tests/stack/stack.py up` writes. Without it these tests are skipped.
"""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

STACK = os.getenv("SAAS_STACK", "")
if not STACK:
    pytest.skip("no Supabase stack (see tests/stack)", allow_module_level=True)

import importlib.util  # noqa: E402

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = f"{int(time.time() * 100) % 10**8}{os.getpid()}"
ENV = json.loads(Path(STACK).read_text())
os.environ.update(ENV, ACCOUNTS="1", SESSION_SECRET="s" * 40, DATA_KEY="data-key", SITE_URL="http://127.0.0.1:3112", GEMINI_API_KEY="k", PROXY_SECRET="proxy-secret",
                  ADMIN_EMAILS=f"boss{RUN}@example.com", CRON_SECRET="cron-secret-123456", SIGNUPS_PER_HOUR="100000", RAZORPAY_KEY_ID="rid",
                  RAZORPAY_KEY_SECRET="rs", RAZORPAY_WEBHOOK_SECRET="hook", RAZORPAY_PLAN_PRO="plan_pro", GOOGLE_CLIENT_ID="gid",
                  GOOGLE_CLIENT_SECRET="gs", GOOGLE_REDIRECT_URI="https://app.example.com/api/google/callback")
spec = importlib.util.spec_from_file_location("cloud_index", ROOT / "cloud/api/index.py")
c = importlib.util.module_from_spec(spec)
sys.modules["cloud_index"] = c
spec.loader.exec_module(c)
from saas import accounts, billing  # noqa: E402

counter = iter(range(1, 10**6))


def web(ip="", **headers):
    return TestClient(c.app, headers={"x-real-ip": ip or f"visitor-{RUN}-{next(counter)}", **headers})


def mail(to, wait=8):
    end = time.time() + wait
    while time.time() < end:
        hits = [m for m in httpx.get(ENV["SUPABASE_URL"] + "/_mail").json() if m["to"] == to]
        if hits:
            return hits
        time.sleep(0.1)
    return []


def open_link(message):
    """What the browser does with the link in the email. Returns what the page gets after the #."""
    url = re.search(r'href="([^"]+)"', message["body"]).group(1).replace("&amp;", "&")
    r = httpx.get(url, follow_redirects=False)
    return dict(httpx.QueryParams(r.headers["location"].partition("#")[2]))


def new_user(name="Asha", email=None, password="Correct-Horse-9"):
    email = email or f"u{RUN}x{next(counter)}@example.com"
    w = web()
    r = w.post("/api/auth/signup", json={"email": email, "password": password, "name": name, "accept_terms": True})
    assert r.status_code == 200, r.text
    tok = w.post("/api/auth/exchange", json={"access_token": open_link(mail(email)[-1])["access_token"], "claim": r.json()["claim"]}).json()["token"]
    u = web(Authorization="Bearer " + tok)
    u.email, u.password, u.token = email, password, tok
    u.uid = c._token_id(tok).split("~")[0]
    return u


def pair_pc(u, name="PC"):
    code = u.post("/api/devices/code").json()["code"]
    tok = web().post("/api/devices/pair", json={"code": code, "name": name}).json()["token"]
    return web(Authorization="Bearer " + tok)


@pytest.fixture(scope="module")
def two():
    return new_user("Asha"), new_user("Bilal")


@pytest.fixture(autouse=True)
def fake_ai(monkeypatch):
    monkeypatch.setattr(c, "llm", lambda body, emit=None, t_end=None: {"candidates": [{"content": {"role": "model", "parts": [{"text": "ok " + body["contents"][-1]["parts"][0]["text"]}]}}]})
    accounts._accounts.clear()


# ------------------------------------------------------------ signing up and in
def test_sign_up_confirm_sign_in_and_wrong_password():
    email, w = f"flow{RUN}@example.com", web()
    body = {"email": email, "password": "Correct-Horse-9", "name": "Asha", "accept_terms": True}
    assert w.post("/api/auth/signup", json={**body, "accept_terms": False}).status_code == 400
    assert w.post("/api/auth/signup", json={**body, "password": "password123"}).status_code == 400
    assert w.post("/api/auth/signup", json={**body, "email": "no"}).status_code == 422
    first = w.post("/api/auth/signup", json=body)
    login = lambda pw: w.post("/api/auth/login", json={"email": email, "password": pw})  # noqa: E731
    assert first.status_code == 200 and login("Correct-Horse-9").status_code == 403  # not confirmed yet
    proof = open_link(mail(email)[-1])
    tok = w.post("/api/auth/exchange", json={"access_token": proof["access_token"], "claim": first.json()["claim"]}).json()["token"]
    me = web(Authorization="Bearer " + tok).get("/api/account").json()
    assert (me["email"], me["name"], me["plan"], me["admin"]) == (email, "Asha", "free", False)
    assert login("wrong-password").status_code == 401 and login("Correct-Horse-9").status_code == 200
    again = web().post("/api/auth/signup", json={**body, "password": "Another-Pass-77"})
    assert again.json().keys() == first.json().keys() and again.json()["message"] == first.json()["message"] and login("Another-Pass-77").status_code == 401  # says nothing, changes nothing


def test_links_and_tokens_of_others_do_not_work(two):
    a, _ = two
    for bad in ("x", ENV["SUPABASE_ANON_KEY"], a.token):
        assert web().post("/api/auth/exchange", json={"access_token": bad}).status_code == 401
    for tok in ("", "x", a.token[:-3] + "AAA", ENV["SUPABASE_ANON_KEY"], ENV["SUPABASE_SERVICE_KEY"], "dev_x", c.make_token(), c.make_token("owner")):
        assert web(Authorization="Bearer " + tok).get("/api/sessions").status_code in (401, 403), tok[:12]
    assert web().post("/api/login", json={"pin": "123456"}).status_code == 404


def test_a_stranger_cannot_prepare_an_account_for_somebody_else():
    """Mallory signs up with the address of a victim, who opens the link. Mallory's password must be worthless."""
    email, mallory = f"victim{RUN}@example.com", web()
    def up(w, pw):
        return w.post("/api/auth/signup", json={"email": email, "password": pw, "name": "x", "accept_terms": True}).json()["claim"]
    claim = up(mallory, "Mallory-Pass-1")
    time.sleep(1.1)
    mine = up(web(), "Victims-Pass-2")
    proof = open_link(mail(email)[-1])["access_token"]
    assert mallory.post("/api/auth/login", json={"email": email, "password": "Mallory-Pass-1"}).status_code == 403  # confirmed by the victim meanwhile
    direct = httpx.post(ENV["SUPABASE_URL"] + "/auth/v1/token?grant_type=password", headers={"apikey": ENV["SUPABASE_ANON_KEY"]}, json={"email": email, "password": "Mallory-Pass-1"})
    if direct.status_code == 200:
        got = direct.json()["access_token"]
        assert mallory.post("/api/auth/exchange", json={"access_token": got, "claim": claim}).status_code == 401
        assert mallory.post("/api/auth/reset", json={"access_token": got, "password": "Mallory-Pass-3"}).status_code == 401
    r = web().post("/api/auth/exchange", json={"access_token": proof, "claim": mine}).json()
    assert r == {"ok": True, "need_password": True}
    assert web().post("/api/auth/reset", json={"access_token": proof, "password": "Victims-Pass-3"}).json()["token"]
    assert mallory.post("/api/auth/login", json={"email": email, "password": "Mallory-Pass-1"}).status_code == 401
    assert web().post("/api/auth/login", json={"email": email, "password": "Victims-Pass-3"}).status_code == 200


def test_forgotten_password_ends_all_sign_ins():
    u = new_user()
    assert web().post("/api/auth/forgot", json={"email": "nobody@example.com"}).json() == web().post("/api/auth/forgot", json={"email": u.email}).json()
    time.sleep(1.1)
    proof = open_link(mail(u.email)[-1])
    assert proof["type"] == "recovery"
    r = web().post("/api/auth/reset", json={"access_token": proof["access_token"], "password": "Brand-New-Pass-5"})
    assert r.status_code == 200, r.text
    accounts._accounts.clear()
    assert u.get("/api/account").status_code == 401 and web(Authorization="Bearer " + r.json()["token"]).get("/api/account").status_code == 200
    assert web().post("/api/auth/login", json={"email": u.email, "password": u.password}).status_code == 401
    assert web().post("/api/auth/login", json={"email": u.email, "password": "Brand-New-Pass-5"}).status_code == 200


def test_change_password_and_sign_out_everywhere():
    u = new_user()
    other = web(Authorization="Bearer " + web().post("/api/auth/login", json={"email": u.email, "password": u.password}).json()["token"])
    assert u.post("/api/account/password", json={"current": "wrong", "password": "Brand-New-Pass-5"}).status_code == 400
    r = u.post("/api/account/password", json={"current": u.password, "password": "Brand-New-Pass-5"})
    accounts._accounts.clear()
    assert other.get("/api/account").status_code == 401 and web(Authorization="Bearer " + r.json()["token"]).get("/api/account").status_code == 200
    fresh = web(Authorization="Bearer " + r.json()["token"])
    last = web(Authorization="Bearer " + fresh.post("/api/account/signout-all").json()["token"])
    accounts._accounts.clear()
    assert fresh.get("/api/account").status_code == 401 and last.get("/api/account").status_code == 200  # in the same second


def test_visitors_behind_the_website_are_told_apart():
    def ip(**h):
        return c.client_ip(type("R", (), {"headers": {"x-real-ip": "76.76.21.21", **h}, "client": None}))
    ours = {"x-proxy-secret": "proxy-secret"}
    assert ip(**ours, **{"x-visitor-ip": "1.1.1.1"}) == "1.1.1.1" and ip(**{"x-visitor-ip": "1.1.1.1", "x-proxy-secret": "guess"}) == "76.76.21.21"


def test_one_account_cannot_fill_the_database():
    u = new_user()
    mark = c._person.set(c.Person(u.uid))
    c.sb("POST", "agent_notes", body=[{"text": "x"}] * 5000, prefer="return=minimal")
    c._person.reset(mark)
    r = u.post("/api/notes", json={"text": "one more"})
    assert r.status_code == 400 and "full" in r.json()["detail"]


def test_guessing_a_password_in_parallel_is_limited(two):
    a, _ = two
    ip = "9.9.9.9-" + RUN
    with ThreadPoolExecutor(16) as ex:
        same = list(ex.map(lambda i: web(ip).post("/api/auth/login", json={"email": a.email, "password": f"guess-{i}"}).status_code, range(40)))
    assert same.count(401) <= 8 and same.count(429) >= 32
    assert web().post("/api/auth/login", json={"email": a.email, "password": a.password}).status_code == 200  # the owner still gets in


# ------------------------------------------------------------ nobody reaches another one's data
def fill(u, word):
    u.post("/api/chat", json={"text": f"chat {word}", "session_id": "same-id"})
    for path, body in (("/api/notes", {"text": f"note {word}"}), ("/api/todos", {"text": f"todo {word}"}), ("/api/reminders", {"text": f"rem {word}", "minutes": 60}),
                       ("/api/facts", {"text": f"fact {word}"}), ("/api/profile", {"field": "city", "value": word})):
        assert u.post(path, json=body).status_code == 200, path


READS = ["/api/sessions", "/api/sessions/same-id", "/api/dashboard/local", "/api/memory", "/api/export", "/api/account", "/api/config",
         "/api/dashboard/calendar", "/api/dashboard/mail", "/api/activity?session_id=same-id"]


def test_two_people_never_see_each_other(two):
    a, b = two
    fill(a, "ALPHA"), fill(b, "BRAVO")
    for path in READS:
        ra, rb = a.get(path), b.get(path)
        assert ra.status_code == rb.status_code == 200, path
        assert "BRAVO" not in ra.text and b.email not in ra.text and "ALPHA" not in rb.text and a.email not in rb.text, path
    assert "ALPHA" in a.get("/api/export").text and "chat ALPHA" in a.get("/api/sessions/same-id").text


def test_ids_of_another_person_are_unknown(two):
    a, b = two
    fill(b, "BRAVO")
    ids = {t: c.sb_any("GET", t, {"user_id": f"eq.{b.uid}", "select": "id", "limit": "1"})[0]["id"] for t in ("agent_notes", "agent_todos", "agent_reminders", "agent_facts")}
    before = b.get("/api/export").json()
    for call in (lambda: a.delete(f"/api/notes/{ids['agent_notes']}"), lambda: a.delete(f"/api/todos/{ids['agent_todos']}"),
                 lambda: a.post(f"/api/todos/{ids['agent_todos']}/toggle"), lambda: a.delete(f"/api/reminders/{ids['agent_reminders']}"),
                 lambda: a.post(f"/api/reminders/{ids['agent_reminders']}/snooze", json={"minutes": 5}),
                 lambda: a.post(f"/api/facts/{ids['agent_facts']}", json={"text": "hacked"}), lambda: a.delete(f"/api/facts/{ids['agent_facts']}")):
        assert call().status_code == 404
    a.delete("/api/sessions/same-id"); a.post("/api/reset", json={"session_id": "same-id"}); a.delete("/api/summaries"); a.post("/api/todos/clear_done")
    after = b.get("/api/export").json()
    before.pop("created"), after.pop("created")
    assert before == after and "chat BRAVO" in b.get("/api/sessions/same-id").text


def test_the_owner_cannot_be_chosen_in_a_request(two):
    a, b = two
    n = len(b.get("/api/export").json()["notes"])
    a.post("/api/notes", json={"text": "x", "user_id": b.uid})
    a.post("/api/import", json={"app": "my_agent", "version": 1, "notes": [{"text": "y", "user_id": b.uid}]})
    a.get(f"/api/export?user_id=eq.{b.uid}")
    assert len(b.get("/api/export").json()["notes"]) == n


def test_the_database_layer_ignores_a_foreign_owner(two):
    a, b = two
    mark = c._person.set(c.Person(a.uid))
    row = c.sb("POST", "agent_notes", body={"text": "x", "user_id": b.uid})[0]
    changed = c.sb("PATCH", "agent_notes", {"id": f"eq.{row['id']}", "user_id": f"eq.{b.uid}"}, {"text": "y", "user_id": b.uid})[0]
    c._person.reset(mark)
    assert row["user_id"] == changed["user_id"] == a.uid


def test_an_unconfirmed_address_gets_no_account():
    for user in ({"id": "0" * 8 + "-0000-0000-0000-" + "0" * 12, "email": "x@example.com"}, {"id": "owner", "email": "x@example.com", "confirmed_at": "2026-01-01"}):
        with pytest.raises(Exception) as e:
            accounts.start_session(user, None, "x", email_proof=True)
        assert e.value.status_code == 403


def test_monitoring_notices_a_dead_database(monkeypatch):
    accounts._ready["at"] = 0
    assert web().get("/api/ping").json()["ready"] is True
    accounts._ready["at"] = 0
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:9")
    assert web().get("/api/ping").json()["ready"] is False
    r = web(Authorization="Bearer " + c.make_token("0" * 36)).get("/api/sessions")
    assert r.status_code == 503 and "127.0.0.1" not in r.text
    accounts._ready["at"] = 0


def test_code_without_a_user_reads_nothing():
    with pytest.raises(Exception) as e:
        c.sb("GET", "agent_notes")
    assert e.value.status_code == 401
    with pytest.raises(Exception):
        c.kv_get("google")


def test_database_is_closed_to_browsers(two):
    for key in (ENV["SUPABASE_ANON_KEY"], httpx.post(ENV["SUPABASE_URL"] + "/auth/v1/token?grant_type=password", headers={"apikey": ENV["SUPABASE_ANON_KEY"]},
                                                     json={"email": two[0].email, "password": two[0].password}).json()["access_token"]):
        h = {"apikey": ENV["SUPABASE_ANON_KEY"], "Authorization": "Bearer " + key}
        for t in sorted(c.USER_TABLES | {"agent_accounts", "agent_kv", "agent_usage", "agent_rates"}):
            r = httpx.get(f"{ENV['SUPABASE_URL']}/rest/v1/{t}", headers=h)
            assert r.json() == [] or r.status_code in (401, 403), t
            assert httpx.post(f"{ENV['SUPABASE_URL']}/rest/v1/{t}", headers=h, json={}).status_code >= 400, t
        for f in ("agent_delete_user", "agent_take_quota", "agent_hit_rate", "agent_daily_cleanup", "agent_claim_reminders"):
            assert httpx.post(f"{ENV['SUPABASE_URL']}/rest/v1/rpc/{f}", headers=h, json={"p_user": two[0].uid} if f == "agent_delete_user" else {}).status_code >= 400, f


def test_many_people_at_once_get_their_own_answers():
    users = [new_user(f"P{i}") for i in range(6)]

    def work(i):
        u, word = users[i % 6], f"W{i % 6}W"
        r = u.post("/api/chat/stream", json={"text": f"{word} {i}", "session_id": "same-id"})
        got = json.loads(r.text.splitlines()[-1])["result"]["reply"]
        u.post("/api/notes", json={"text": word})
        text = u.get("/api/export").text + u.get("/api/sessions/same-id").text
        return word in got and not any(f"W{k}W" in text for k in range(6) if k != i % 6)
    with ThreadPoolExecutor(12) as ex:
        assert all(ex.map(work, range(60)))


# ------------------------------------------------------------ paired PCs
def test_a_pc_works_only_for_its_own_account(two):
    a, b = two
    pa, pb = pair_pc(a, "Asha's PC"), pair_pc(b)
    for path in ("/api/sessions", "/api/export", "/api/account", "/api/memory"):
        assert pa.get(path).status_code == 403
    assert a.get("/api/pc/poll?v=2").status_code == 403 and a.post("/api/devices/code").status_code == 400  # the free plan has one place
    token = c._person.set(c.Person(b.uid))
    job = c.sb("POST", "agent_jobs", body={"session_id": "s", "kind": "chat", "payload": {"text": "secret of b"}})[0]["id"]
    c._person.reset(token)
    assert pa.get("/api/pc/poll?v=2").json()["job"] is None
    pa.post("/api/pc/result", json={"job_id": job, "reply": "forged"})
    assert a.get(f"/api/jobs/{job}").status_code == 404 and b.get(f"/api/jobs/{job}").json()["status"] == "running"
    assert pb.get("/api/pc/poll?v=2").json()["job"]["payload"]["text"] == "secret of b"
    assert a.get("/api/dashboard/local").json()["status"]["pc"] is True
    dev = b.get("/api/account").json()["devices"][0]["id"]
    assert a.delete(f"/api/devices/{dev}").status_code == 404 and b.delete(f"/api/devices/{dev}").status_code == 200
    assert pb.get("/api/pc/poll?v=2").status_code == 401 and pa.get("/api/pc/poll?v=2").status_code == 200
    a.delete(f"/api/devices/{a.get('/api/account').json()['devices'][0]['id']}")


def test_a_pairing_code_works_once_and_only_for_free_places():
    u = new_user()
    codes = [u.post("/api/devices/code").json()["code"] for _ in range(3)]
    with ThreadPoolExecutor(12) as ex:
        r = list(ex.map(lambda i: web().post("/api/devices/pair", json={"code": codes[i % 3]}).status_code, range(12)))
    late = new_user()
    code = late.post("/api/devices/code").json()["code"]
    c.sb_any("PATCH", "agent_kv", {"key": f"eq.{accounts.code_key(code)}"}, {"value": {"uid": late.uid, "until": time.time() - 1}})
    assert web().post("/api/devices/pair", json={"code": code}).status_code == 400  # older than ten minutes
    assert r.count(200) == 1 and len(u.get("/api/account").json()["devices"]) == 1
    ip = "7.7.7.7-" + RUN
    assert [web(ip).post("/api/devices/pair", json={"code": f"AAAA-{i:04}"}).status_code for i in range(12)][-1] == 429


def test_pc_program_end_to_end(tmp_path, monkeypatch):
    from app import connect, relay
    u = new_user()
    env = tmp_path / ".env"
    env.write_text("USER_NAME=Asha\nGEMINI_API_KEY=paste_your_key_here\n")
    server = web()
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("LLM_ROUTER_URL", "")
    monkeypatch.setattr(accounts, "missing_settings", lambda: [])  # server and PC share this process
    monkeypatch.setattr(connect.httpx, "post", lambda url, **k: server.post(url.replace("https://svc.example", ""), json=k["json"]))
    assert connect.connect("svc.example/", u.post("/api/devices/code").json()["code"], env) == u.email
    saved = dict(x.split("=", 1) for x in env.read_text().splitlines())
    assert saved["LLM_ROUTER_URL"] == "https://svc.example/api/llm/v1" and saved["LLM_ROUTER_KEY"] == saved["CLOUD_TOKEN"] and saved["USER_NAME"] == "Asha"
    with pytest.raises(SystemExit):
        connect.connect("http://svc.example", "x", env)
    with pytest.raises(SystemExit, match="not valid"):
        connect.connect("svc.example", "AAAA-AAAA", env)

    class A:
        def chat(self, sid, text): return {"reply": "pc did " + text, "actions": []}
    said = []
    monkeypatch.setattr(relay, "notify", lambda *a: said.append(a[0]))
    monkeypatch.setattr(relay, "log", lambda m: None)
    r = relay.Relay("http://localhost", "", A(), token=saved["CLOUD_TOKEN"])

    class Http:
        n = 0

        def request(self, method, url, **k):
            Http.n += 1
            if Http.n == 4:  # removed on the account page while running
                u.delete("/api/devices/" + u.get("/api/account").json()["devices"][0]["id"])
            k.pop("timeout", None)
            return server.request(method, url.replace("http://localhost", ""), **k)
    r.http = Http()
    r.stop.wait = lambda s=0: False
    mark = c._person.set(c.Person(u.uid))
    c.sb("POST", "agent_jobs", body={"session_id": "s", "kind": "chat", "payload": {"text": "it"}})
    r.loop()
    assert c.sb("GET", "agent_jobs")[0]["result"]["reply"] == "pc did it" and "no longer connected" in said[-1]
    c._person.reset(mark)


# ------------------------------------------------------------ limits and the AI for PCs
def test_limits_hold_under_parallel_use(monkeypatch):
    monkeypatch.setenv("PLANS_JSON", '{"free": {"messages": 5, "steps": 100}}')
    monkeypatch.setitem(c._RATE, "/api/chat", 1000)
    u = new_user()
    with ThreadPoolExecutor(16) as ex:
        r = [x.json() for x in ex.map(lambda i: u.post("/api/chat", json={"text": "hi", "session_id": f"s{i}"}), range(24))]
    assert sum(not x.get("limit") for x in r) == 5 and u.get("/api/account").json()["usage"]["messages"] == {"used": 5, "limit": 5}
    monkeypatch.setenv("DAILY_AI_CEILING", "0")
    assert "busy" in new_user().post("/api/chat", json={"text": "hi", "session_id": "s"}).json()["reply"]


def test_rate_limit_is_per_person(two):
    a, b = two
    monkey = c._RATE["/api/reset"]
    codes = [a.post("/api/reset", json={"session_id": "zz"}).status_code for _ in range(monkey + 3)]
    assert codes[-1] == 429 and b.post("/api/reset", json={"session_id": "zz"}).status_code == 200


def test_ai_for_a_paired_pc(monkeypatch):
    u = new_user()
    pc = pair_pc(u)
    sent, answers = [], [httpx.Response(429, text="busy"), httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})]
    real = c._http.post
    monkeypatch.setattr(c._http, "post", lambda url, **k: (sent.append((url, k)), answers.pop(0))[1] if "openai" in url else real(url, **k))
    body = {"model": "very-expensive", "messages": [{"role": "user", "content": "x"}], "n": 50, "max_tokens": 10**6}
    r = pc.post("/api/llm/v1/chat/completions", json=body)
    assert r.json()["choices"][0]["message"]["content"] == "hi" and len(sent) == 2
    assert sent[1][1]["json"]["model"] != "very-expensive" and "n" not in sent[1][1]["json"] and sent[1][1]["json"]["max_tokens"] <= 4096
    assert u.get("/api/account").json()["usage"]["steps"]["used"] == 1
    answers.append(httpx.Response(200, json={"choices": []}))
    pc.post("/api/llm/v1/chat/completions", json={"messages": [{"role": "user", "content": "x" * 300_000}]})
    assert u.get("/api/account").json()["usage"]["steps"]["used"] == 7  # long requests cost more
    assert u.post("/api/llm/v1/chat/completions", json=body).status_code == 403 and web().post("/api/llm/v1/chat/completions", json=body).status_code == 401


# ------------------------------------------------------------ Google
def test_google_sign_in_belongs_to_one_browser_and_is_encrypted(two, monkeypatch):
    a, b = two
    r = a.get("/api/google/start")
    state = dict(httpx.QueryParams(r.json()["url"].partition("?")[2]))["state"]
    nonce = re.search(r"g_nonce=(\w+)", r.headers["set-cookie"]).group(1)
    assert "HttpOnly" in r.headers["set-cookie"] and "Secure" in r.headers["set-cookie"]
    real = c._http.post
    monkeypatch.setattr(c._http, "post", lambda url, **k: httpx.Response(200, json={"refresh_token": "REFRESH", "access_token": "ACCESS", "expires_in": 3000}) if "google" in url else real(url, **k))
    victim = web()
    assert "another browser" in victim.get(f"/api/google/callback?code=x&state={state}").text and not a.get("/api/config").json()["google_connected"]
    ok = web(Cookie=f"g_nonce={nonce}").get(f"/api/google/callback?code=x&state={state}")
    assert "is connected" in ok.text
    assert a.get("/api/config").json()["google_connected"] and not b.get("/api/config").json()["google_connected"]
    raw = c.sb_any("GET", "agent_kv", {"key": f"eq.u/{a.uid}/google", "select": "value"})
    assert raw and "REFRESH" not in json.dumps(raw) and "ACCESS" not in json.dumps(raw)
    c._cache.clear()
    monkeypatch.setattr(c, "calendar_events", lambda: [{"title": "private meeting of a"}])
    mark = c._person.set(c.Person(b.uid))
    c.kv_set("google", c.seal({"refresh_token": "OTHER"}))
    c._person.reset(mark)
    assert "private meeting" in a.get("/api/dashboard/calendar").text
    monkeypatch.setattr(c, "calendar_events", lambda: [{"title": "meeting of b"}])
    assert "meeting of b" in b.get("/api/dashboard/calendar").text and "private" not in b.get("/api/dashboard/calendar").text


# ------------------------------------------------------------ payments
class Razorpay:
    """Razorpay's side: the state that its API reports."""

    def __init__(self):
        self.subs, self.calls = {}, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/subscriptions":
            s = {"id": f"sub_T{RUN}{next(counter)}", "status": "created", "plan_id": body["plan_id"], "short_url": "https://rzp.io/i/x", "paid_count": 0, "current_end": None}
            self.subs[s["id"]] = s
            return s
        sid = path.split("/")[2]
        if path.endswith("/cancel"):
            self.subs[sid]["status"] = "active" if body["cancel_at_cycle_end"] else "cancelled"
            self.subs[sid]["cancel_at_cycle_end"] = True
        return self.subs[sid]


@pytest.fixture()
def rzp(monkeypatch):
    r = Razorpay()
    monkeypatch.setattr(billing, "call", r)
    return r


def hook(sid, secret="hook", event="subscription.charged"):
    import hashlib
    import hmac
    raw = json.dumps({"event": event, "payload": {"subscription": {"entity": {"id": sid, "status": "active", "plan_id": "plan_pro"}}}}).encode()
    return web().post("/api/billing/webhook", content=raw, headers={"x-razorpay-signature": hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()})


def plan(u):
    accounts._accounts.clear()
    return u.get("/api/account").json()["plan"]


def test_paying_gives_the_plan_and_only_paying(rzp):
    u, other = new_user(), new_user()
    assert u.post("/api/billing/checkout").json()["url"] == "https://rzp.io/i/x" == u.post("/api/billing/checkout").json()["url"]
    sid = next(iter(rzp.subs))
    assert len(rzp.subs) == 1  # clicking twice does not create two
    assert hook(sid, "wrong").status_code == 400 and hook(sid).status_code == 200 and plan(u) == "free"  # the message says active, Razorpay does not
    rzp.subs[sid].update(status="active", paid_count=1, current_end=int(time.time()) + 86400 * 30)
    for _ in range(3):
        assert hook(sid).status_code == 200
    assert plan(u) == "pro" and plan(other) == "free" and u.post("/api/billing/checkout").status_code == 400
    u.post("/api/billing/cancel")
    assert plan(u) == "pro"  # until the paid time is over
    rzp.subs[sid].update(status="cancelled", current_end=int(time.time()) - 86400 * 4)
    hook(sid)
    assert plan(u) == "free"
    rzp.subs[sid].update(plan_id="plan_cheap", status="active", current_end=int(time.time()) + 10**7)
    hook(sid)
    assert plan(u) == "free"  # a subscription of another plan gives nothing


def test_a_failed_second_payment_gives_no_free_month(rzp):
    u = new_user()
    u.post("/api/billing/checkout")
    s = next(iter(rzp.subs.values()))
    s.update(status="active", paid_count=1, current_end=int(time.time()) - 86400 * 4)
    hook(s["id"])
    for status in ("pending", "halted", "cancelled"):
        s.update(status=status, current_end=int(time.time()) + 86400 * 26)
        hook(s["id"])
        assert plan(u) == "free", status
    s.update(status="active", paid_count=2)
    hook(s["id"])
    assert plan(u) == "pro"


def test_paying_on_the_other_of_two_payment_pages(rzp):
    u = new_user()
    u.post("/api/billing/checkout")
    first = next(iter(rzp.subs.values()))
    accounts.change_account(u.uid, {"subscription_id": "sub_second" + RUN, "subscription_status": "created"})
    first.update(status="active", paid_count=1, current_end=int(time.time()) + 10**6)
    hook(first["id"])
    assert plan(u) == "free"  # a page without our note is never given to anybody
    first["notes"] = {"user_id": u.uid}
    hook(first["id"])
    assert plan(u) == "pro"


def test_starts_the_way_vercel_starts_it():
    code = ("import importlib.util as u; s = u.spec_from_file_location('vc', 'cloud/api/index.py'); m = u.module_from_spec(s); s.loader.exec_module(m);"
            "from fastapi.testclient import TestClient as T; c = T(m.app); assert c.get('/api/ping').json()['ready']; assert c.get('/api/account').status_code == 401;"
            "t = m.make_token('0' * 36); assert c.get('/api/account', headers={'Authorization': 'Bearer ' + t}).status_code == 401; print('fine')")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert "fine" in out.stdout, out.stderr[-800:]


def test_deleting_an_account_stops_payments_and_leaves_nothing(rzp):
    u = new_user()
    fill(u, "GONE"), pair_pc(u), u.post("/api/billing/checkout")
    sid = next(iter(rzp.subs))
    rzp.subs[sid].update(status="active", paid_count=1, current_end=int(time.time()) + 10**6)
    assert u.post("/api/account/delete", json={"password": "wrong"}).status_code == 400
    r = u.post("/api/account/delete", json={"password": u.password})
    assert "have been deleted" in r.json()["message"] and rzp.subs[sid]["status"] == "cancelled"
    for t in sorted(c.USER_TABLES | {"agent_accounts", "agent_usage"}):
        assert c.sb_any("GET", t, {"user_id": f"eq.{u.uid}"}) == [], t
    assert c.sb_any("GET", "agent_kv", {"key": f"like.u/{u.uid}/*"}) == []
    accounts._accounts.clear()
    assert u.get("/api/account").status_code == 401 and web().post("/api/auth/login", json={"email": u.email, "password": u.password}).status_code == 401
    assert new_user(email=u.email).get("/api/export").json()["notes"] == []  # the address can start again, empty


def test_an_interrupted_deletion_is_finished_by_the_daily_job(monkeypatch, rzp):
    u = new_user()
    fill(u, "LATER")
    real = accounts.auth_call
    monkeypatch.setattr(accounts, "auth_call", lambda m, p, *a, **k: httpx.Response(500) if m == "DELETE" else real(m, p, *a, **k))
    assert "within a day" in u.post("/api/account/delete", json={"password": u.password}).json()["message"]
    accounts._accounts.clear()
    assert u.get("/api/export").status_code == 401
    monkeypatch.setattr(accounts, "auth_call", real)
    assert web().get("/api/cron").status_code == 401 and web(Authorization="Bearer x").get("/api/cron").status_code == 401
    assert web(Authorization="Bearer cron-secret-123456").get("/api/cron").json()["ok"]
    assert c.sb_any("GET", "agent_notes", {"user_id": f"eq.{u.uid}"}) == []


# ------------------------------------------------------------ reminders by email
def test_a_missed_reminder_arrives_once_by_email(monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("MAIL_FROM", "My Agent <agent@example.com>")
    port = str(httpx.URL(ENV["SUPABASE_URL"]).port + 3)
    monkeypatch.setenv("SMTP_PORT", port)
    away, seen, off = new_user(), new_user(), new_user()
    ago = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat()  # noqa: E731
    for u, rows in ((away, [("दवा लो\r\nBcc: x@example.com", 5, False), ("not yet", 1, False), ("very old", 3000, False)]), (seen, [("seen", 5, True)]), (off, [("off", 5, False)])):
        c.sb_any("POST", "agent_reminders", None, [{"user_id": u.uid, "text": t, "due_at": ago(m), "delivered": d} for t, m, d in rows])
    off.post("/api/account", json={"email_reminders": False})
    cron = lambda: web(Authorization="Bearer cron-secret-123456").post("/api/cron/reminders")  # noqa: E731
    assert web().post("/api/cron/reminders").status_code == 401
    monkeypatch.setenv("SMTP_PORT", "9")
    assert cron().json()["ok"] is False  # the mail server is down: tried again below
    monkeypatch.setenv("SMTP_PORT", port)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda _: cron(), range(6)))
    got = {u.email: [m for m in httpx.get(ENV["SUPABASE_URL"] + "/_mail").json() if m["to"] == u.email and "Confirm" not in (m["subject"] or "")] for u in (away, seen, off)}
    assert [len(x) for x in got.values()] == [1, 0, 0] and "दवा लो" in got[away.email][0]["body"]
    assert not mail("x@example.com", 0)  # a reminder's text cannot add recipients


# ------------------------------------------------------------ administration
def test_administration(two):
    a, b = two
    boss = new_user(email=f"boss{RUN}@example.com")
    assert boss.get("/api/account").json()["admin"]
    assert a.get("/api/admin/users").status_code == 404 and a.post(f"/api/admin/users/{b.uid}", json={"plan": "pro"}).status_code == 404
    seen = boss.get(f"/api/admin/users?q={a.email}").json()["users"]
    assert [u["email"] for u in seen] == [a.email] and "ALPHA" not in json.dumps(seen)
    victim = new_user()
    pc = pair_pc(victim)
    assert boss.post(f"/api/admin/users/{victim.uid}", json={"status": "suspended"}).status_code == 200
    accounts._accounts.clear()
    assert victim.get("/api/export").status_code == 403 and pc.get("/api/pc/poll?v=2").status_code == 401
    assert web().post("/api/auth/login", json={"email": victim.email, "password": victim.password}).status_code == 403
    boss.post(f"/api/admin/users/{victim.uid}", json={"status": "active", "plan": "pro"})
    assert plan(victim) == "pro" and boss.post(f"/api/admin/users/{boss.uid}", json={"status": "suspended"}).status_code == 400
    assert boss.post(f"/api/admin/users/{victim.uid}", json={"plan": "gold"}).status_code == 400


def test_missing_settings_close_the_service(monkeypatch, two):
    monkeypatch.setenv("DATA_KEY", "")
    assert two[0].get("/api/export").status_code == 503 and web().get("/api/ping").json()["ready"] is False


def test_personal_time_zone_and_name(two):
    a, _ = two
    assert a.post("/api/account", json={"timezone": "Mars/Base"}).status_code == 400
    a.post("/api/account", json={"timezone": "America/New_York", "name": "  Asha  K "})
    accounts._accounts.clear()
    now = a.get("/api/dashboard/local").json()["now"]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    assert now[:13] == datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H") and a.get("/api/config").json()["user_name"] == "Asha K"
    a.post("/api/account", json={"timezone": "Asia/Kolkata"})


def test_python_files_compile():
    assert subprocess.run([sys.executable, "-m", "compileall", "-q", str(ROOT / "cloud/saas")]).returncode == 0

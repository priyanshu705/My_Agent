"""Cloud backend (cloud/api/index.py) against an in-memory fake of Supabase's REST API: memory editing,
the booking profile, weather tools, the PC hand-off with the profile, and the NDJSON stream."""

import importlib.util
import json
import os
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("ACCESS_PIN", "123456")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-key")

_spec = importlib.util.spec_from_file_location("cloud_index", Path(__file__).resolve().parent.parent / "cloud" / "api" / "index.py")
cloud = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cloud)


class FakeDB:
    """Just enough PostgREST: eq./gt./lte. filters, select, order, limit, upsert with on_conflict, DELETE returning rows."""

    def __init__(self):
        self.t, self.seq = {}, 0

    def _ok(self, row, params):
        for k, v in params.items():
            if k in ("select", "order", "limit", "on_conflict") or not isinstance(v, str) or "." not in v:
                continue
            op, val = v.split(".", 1)
            cur = row.get(k)
            if isinstance(cur, bool):
                val = val == "true"
            elif isinstance(cur, int):
                val = int(val)
            if op == "like" and not str(cur).startswith(val.rstrip("*")) or op == "eq" and cur != val or op == "gt" and not cur > val or op == "lte" and not str(cur) <= str(val):
                return False
        return True

    def __call__(self, method, table, params=None, body=None, prefer=""):
        params, rows = params or {}, self.t.setdefault(table, [])
        if method == "POST" and isinstance(body, list):
            return [self(method, table, params, b, prefer)[0] for b in body]
        if method == "POST":
            key = params.get("on_conflict")
            old = [r for r in rows if key and r.get(key) == body.get(key)]
            if old:
                old[0].update(body)
                return [old[0]]
            self.seq += 1
            row = {"id": self.seq, "created_at": "2026-12-25T10:00:00+05:30", "done": False, "delivered": False, **body}
            rows.append(row)
            return [row]
        hit = [r for r in rows if self._ok(r, params)]
        if method == "GET":
            order = params.get("order", "")
            if order:
                col, _, d = order.partition(".")
                hit = sorted(hit, key=lambda r: str(r.get(col)) if col != "id" else r["id"], reverse=d == "desc")
            return [dict(r) for r in hit[: int(params.get("limit", 1000))]]
        if method == "PATCH":
            for r in hit:
                r.update(body)
            return hit
        if method == "DELETE":
            self.t[table] = [r for r in rows if r not in hit]
            return hit
        raise AssertionError(method)


@pytest.fixture()
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(cloud, "sb", fake)
    monkeypatch.setattr(cloud, "rate_ok", lambda *a: True)
    monkeypatch.setattr(cloud, "google_connected", lambda: False)
    return fake


@pytest.fixture()
def api(db):
    c = TestClient(cloud.app)
    c.headers["Authorization"] = "Bearer " + cloud.make_token()
    return c


def test_every_memory_path_needs_login(db):
    anon = TestClient(cloud.app)
    for method, path in [("get", "/api/memory"), ("post", "/api/facts"), ("delete", "/api/facts/1"), ("post", "/api/profile"),
                         ("delete", "/api/summaries"), ("post", "/api/chat/stream"), ("post", "/api/todos/clear_done")]:
        assert getattr(anon, method)(path).status_code == 401, path


def test_facts_dedupe_forget_and_page_edits(api, db):
    assert "Saved" in cloud.tool_remember_fact("likes basmati rice")
    assert "Updated" in cloud.tool_remember_fact("Om likes basmati rice")
    cloud.tool_remember_fact("Sister lives in Pune")
    assert [r["text"] for r in cloud.facts_rows()] == ["Om likes basmati rice", "Sister lives in Pune"]
    assert "Forgot" in cloud.tool_forget_fact("Pune")
    m = api.get("/api/memory").json()
    fid = m["facts"][0]["id"]
    assert m["editable"] and m["counts"]["facts"] == 1
    assert api.post(f"/api/facts/{fid}", json={"text": "x", "expect": "stale text"}).status_code == 409
    assert api.post(f"/api/facts/{fid}", json={"text": "Likes red", "expect": "Om likes basmati rice"}).status_code == 200
    assert api.post("/api/facts", json={"text": "Works at Acme"}).status_code == 200
    assert api.delete(f"/api/facts/{fid}", params={"expect": "Likes red"}).status_code == 200
    assert [r["text"] for r in cloud.facts_rows()] == ["Works at Acme"]
    assert api.delete("/api/facts/999").status_code == 404


def test_notes_todos_reminders_edit(api, db):
    db("POST", "agent_notes", body={"text": "buy milk"})
    db("POST", "agent_todos", body={"text": "pay rent"})
    db("POST", "agent_todos", body={"text": "call mom", "done": True})
    db("POST", "agent_reminders", body={"text": "stretch", "due_at": "2026-12-25T11:00:00+05:30"})
    assert "Deleted" in cloud.tool_delete_note("milk") and db.t["agent_notes"] == []
    assert "Removed 1" in api.post("/api/todos/clear_done").json()["message"]
    dash = api.get("/api/dashboard/local").json()
    rid = dash["reminders"][0]["i"]
    assert "Moved" in api.post(f"/api/reminders/{rid}/snooze", json={"minutes": 30}, params={"expect": "stretch"}).json()["message"]
    assert "Snoozed" in cloud.tool_snooze_reminder("stretch", 5)
    assert "Cancelled" in cloud.tool_cancel_reminder("stretch") and db.t["agent_reminders"] == []
    tid = dash["todos"][0]["i"]
    assert api.delete(f"/api/todos/{tid}", params={"expect": "pay rent"}).status_code == 200


def test_profile_allow_list_and_pc_handoff(api, db, monkeypatch):
    assert api.post("/api/profile", json={"field": "berth_preference", "value": "Lower"}).status_code == 200
    assert api.post("/api/profile", json={"field": "upi_pin", "value": "1234"}).status_code == 400
    assert "card or ID" in cloud.tool_save_profile("full_name", "4111 1111 1111 1111")
    assert api.get("/api/memory").json()["profile"] == {"berth_preference": "Lower"}
    sent = {}

    def fake_pc_run(sid, kind, payload, wait):
        sent.update(payload)
        return {"status": "done", "reply": "Booked tatkal form filled, waiting for you to pay.", "job_id": 7}

    calls = [
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "run_on_pc", "args": {"task": "book train to Pune"}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Form filled on your PC, please pay there."}]}}]},
    ]
    monkeypatch.setattr(cloud, "llm", lambda body, emit=None, **k: calls.pop(0))
    monkeypatch.setattr(cloud, "pc_online", lambda: True)
    monkeypatch.setattr(cloud, "pc_run", fake_pc_run)
    r = api.post("/api/chat", json={"text": "Pune ki train book karo", "session_id": "s1"}).json()
    assert "berth_preference=Lower" in sent["text"] and "book train to Pune" in sent["text"]
    assert "pay" in r["reply"]


def test_memory_reaches_the_system_prompt(db):
    cloud.tool_remember_fact("Home city is Indore")
    cloud.add_summary("User planned a trip to Goa.")
    p = cloud.system_prompt(False, "weather")
    assert "Home city is Indore" in p and "trip to Goa" in p


def test_weather_uses_profile_city(db, monkeypatch):
    seen = []

    class R:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    def get(url, params=None, timeout=None):
        seen.append(params)
        if "geocoding" in url:
            return R({"results": [{"name": "Indore", "admin1": "Madhya Pradesh", "latitude": 22.7, "longitude": 75.8}]})
        return R({"current": {"temperature_2m": 24, "apparent_temperature": 25, "relative_humidity_2m": 40, "weather_code": 2},
                  "daily": {"time": ["2026-12-25"], "temperature_2m_min": [12], "temperature_2m_max": [27], "weather_code": [0],
                            "precipitation_probability_max": [5]}})

    monkeypatch.setattr(cloud._http, "get", get)
    assert cloud.tool_get_weather().startswith("Which city")
    cloud.tool_save_profile("city", "Indore")
    out = cloud.tool_get_weather()
    assert seen[0]["name"] == "Indore" and "Indore, Madhya Pradesh" in out and "partly cloudy" in out
    brief = cloud.tool_daily_briefing()
    assert "Weather:" in brief and "Open to-dos (0)" in brief and "not connected" in brief


def test_stream_sends_text_then_done(api, db, monkeypatch):
    def fake_llm(body, emit=None, **k):
        if emit:
            emit({"type": "delta", "text": "Namaste! "})
            emit({"type": "delta", "text": "Kaise ho?"})
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": "Namaste! Kaise ho?"}]}}]}

    monkeypatch.setattr(cloud, "llm", fake_llm)
    monkeypatch.setattr(cloud, "pc_online", lambda: False)
    r = api.post("/api/chat/stream", json={"text": "hi", "session_id": "s2"})
    assert r.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(x) for x in r.text.splitlines()]
    assert [e["type"] for e in events] == ["delta", "delta", "done"]
    assert events[-1]["result"]["reply"] == "Namaste! Kaise ho?"


def test_gemini_stream_merges_parts_and_keeps_signatures(monkeypatch):
    lines = [
        'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}',
        'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}]}',
        'data: {"candidates":[{"content":{"parts":[{"functionCall":{"name":"get_weather","args":{}},"thoughtSignature":"sig"}]}}]}',
    ]

    class Resp:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_lines(self):
            return iter(lines)

    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(cloud._http, "stream", lambda *a, **k: Resp())
    got = []
    d = cloud.gemini_stream({"contents": []}, got.append)
    parts = d["candidates"][0]["content"]["parts"]
    assert parts[0] == {"text": "Hello"} and parts[1]["thoughtSignature"] == "sig"
    assert "".join(e["text"] for e in got) == "Hello"


def test_reset_saves_a_summary(api, db, monkeypatch):
    for i in range(4):
        db("POST", "agent_messages", body={"session_id": "s3", "role": "user" if i % 2 == 0 else "bot",
                                           "content": f"message number {i} about planning the Goa trip in January"})
    monkeypatch.setattr(cloud, "router_call", lambda body, timeout=0: {"candidates": [{"content": {"parts": [{"text": "Planned a Goa trip."}]}}]})
    assert api.post("/api/reset", json={"session_id": "s3"}).json()["ok"]
    assert [r["text"] for r in db.t["agent_summaries"]] == ["Planned a Goa trip."]
    assert api.delete("/api/summaries").status_code == 200 and db.t["agent_summaries"] == []


def test_memory_prompt_survives_missing_tables(monkeypatch):
    def broken(*a, **k):
        raise HTTPException(502, "relation does not exist")

    monkeypatch.setattr(cloud, "sb", broken)
    assert cloud.memory_prompt("x") == ""

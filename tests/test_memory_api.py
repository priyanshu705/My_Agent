"""The Memory, Notes, Tasks and Reminders pages can edit what the agent remembers. Stale pages never change the wrong item,
and a device that has not logged in with the PIN can change nothing."""

import os

import pytest

os.environ.setdefault("DEMO_MODE", "1")
os.environ["ACCESS_PIN"] = "123456"

from fastapi.testclient import TestClient  # noqa: E402

from app import daily_tools, main, memory_tools as mem  # noqa: E402


@pytest.fixture()
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr(mem, "DATA_FILE", tmp_path / "memory.json")
    monkeypatch.setattr(daily_tools, "PROFILE_FILE", tmp_path / "profile.json")
    return TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")


def test_fact_add_edit_delete(pc):
    assert pc.post("/api/facts", json={"text": "fav colour is blue"}).status_code == 200
    pc.post("/api/facts", json={"text": "works at Acme"})
    m = pc.get("/api/memory").json()
    assert [f["text"] for f in m["facts"]] == ["fav colour is blue", "works at Acme"]
    assert pc.post("/api/facts/0", json={"text": "fav colour is green", "expect": "fav colour is blue"}).status_code == 200
    assert pc.post("/api/facts/0", json={"text": "x", "expect": "fav colour is blue"}).status_code == 409  # stale page
    assert pc.delete("/api/facts/1", params={"expect": "works at Acme"}).status_code == 200
    assert mem.get_facts() == ["fav colour is green"]
    assert pc.delete("/api/facts/5").status_code == 404
    assert pc.post("/api/facts", json={"text": "   "}).status_code == 400


def test_notes_todos_reminders(pc):
    mem.add_note("buy milk"); mem.add_note("call bank")
    assert pc.delete("/api/notes/0", params={"expect": "call bank"}).status_code == 409
    assert pc.delete("/api/notes/0", params={"expect": "buy milk"}).status_code == 200
    mem.add_todo("a"); mem.add_todo("b"); mem.complete_todo(1)
    assert "Removed 1" in pc.post("/api/todos/clear_done").json()["message"]
    assert pc.delete("/api/todos/0", params={"expect": "b"}).status_code == 200 and mem._load()["todos"] == []
    mem.add_reminder("stretch", minutes_from_now=60)
    rem = pc.get("/api/dashboard/local").json()["reminders"]
    assert rem[0]["i"] == 0
    assert "Moved" in pc.post("/api/reminders/0/snooze", json={"minutes": 5}, params={"expect": "stretch"}).json()["message"]
    assert pc.delete("/api/reminders/0", params={"expect": "stretch"}).status_code == 200
    assert mem._load()["reminders"] == []


def test_profile_and_summaries(pc):
    assert pc.post("/api/profile", json={"field": "berth_preference", "value": "Lower"}).status_code == 200
    assert pc.post("/api/profile", json={"field": "upi_pin", "value": "1234"}).status_code == 400
    m = pc.get("/api/memory").json()
    assert m["profile"] == {"berth_preference": "Lower"} and "full_name" in m["profile_fields"]
    mem.add_summary("first chat"); mem.add_summary("second chat")
    m = pc.get("/api/memory").json()
    assert [s["text"] for s in m["summaries"]] == ["second chat", "first chat"]  # newest first
    assert pc.delete(f"/api/summaries/{m['summaries'][0]['id']}").status_code == 200
    assert [s["text"] for s in mem._load()["summaries"]] == ["first chat"]
    assert pc.delete("/api/summaries").status_code == 200 and mem._load()["summaries"] == []


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/facts", {"text": "evil"}), ("delete", "/api/facts/0", None), ("post", "/api/profile", {"field": "phone", "value": "1"}),
    ("delete", "/api/summaries", None), ("delete", "/api/notes/0", None), ("post", "/api/todos/clear_done", None),
    ("get", "/api/memory", None),
])
def test_remote_device_without_pin_is_refused(pc, method, path, body):
    mem.remember_fact("keep me")
    remote = TestClient(main.app, client=("192.168.1.50", 50000))
    kw = {"json": body} if body is not None else {}
    assert getattr(remote, method)(path, **kw).status_code == 401
    assert mem.get_facts() == ["keep me"]

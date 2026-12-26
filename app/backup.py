"""A copy of what the user saved: download and restore it from Settings, plus one automatic copy a day in data/backups.

The same file works on the PC and in the cloud version (cloud/api/index.py reads and writes the same shape). Restoring only
adds what is missing: it never deletes or overwrites anything. Chats, keys, PINs and sign-ins are not part of a copy.
"""

import json
import os
import time
from pathlib import Path

from pydantic import BaseModel, Field

from . import contacts_tools, daily_tools, memory_tools as mem
from .util import atomic_write, data_lock, local_now

DATA = Path(__file__).resolve().parent.parent / "data"
KEEP_DAYS = 7


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    at: str = Field(default="", max_length=40)


class Todo(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    done: bool = False


class Reminder(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    due: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


class Copy(BaseModel):
    app: str = Field(pattern="^my_agent$")
    version: int = Field(ge=1, le=1)
    notes: list[Note] = Field(default=[], max_length=20000)
    todos: list[Todo] = Field(default=[], max_length=20000)
    reminders: list[Reminder] = Field(default=[], max_length=5000)
    facts: list[str] = Field(default=[], max_length=mem.MAX_FACTS)
    summaries: list[Note] = Field(default=[], max_length=100)
    profile: dict[str, str] = Field(default={}, max_length=50)
    contacts: dict[str, str] = Field(default={}, max_length=20000)


def file_name() -> str:
    return f"my_agent-{local_now():%Y-%m-%d}.json"


def collect() -> dict:
    with data_lock:
        db = mem._load()
        return {
            "app": "my_agent", "version": 1, "source": "pc", "created": local_now().isoformat(timespec="seconds"),
            "notes": [{"text": n["text"], "at": n.get("at", "")} for n in db["notes"]],
            "todos": [{"text": t["task"], "done": bool(t["done"])} for t in db["todos"]],
            "reminders": [{"text": r["text"], "due": r["due"]} for r in db["reminders"] if not r["fired"]],
            "facts": db["facts"], "summaries": [{"text": s["text"], "at": s.get("at", "")} for s in db["summaries"]],
            "profile": daily_tools._load_profile(), "contacts": contacts_tools._load(),
        }


def restore(copy: Copy) -> str:
    """Add everything from the copy that is not here yet."""
    now, added = local_now().strftime("%Y-%m-%d %H:%M"), 0
    with data_lock:
        db = mem._load()

        def add(kind: str, items: list[dict], same) -> None:
            nonlocal added
            have = {same(x) for x in db[kind]}
            for x in items:
                if same(x) not in have:
                    have.add(same(x))
                    db[kind].append(x)
                    added += 1
        add("notes", [{"text": n.text, "at": n.at} for n in copy.notes], lambda x: x["text"])
        add("todos", [{"task": t.text, "done": t.done, "at": now} for t in copy.todos], lambda x: x["task"])
        add("reminders", [{"text": r.text, "due": r.due, "fired": False} for r in copy.reminders if r.due > now], lambda x: (x["text"], x["due"]))
        add("summaries", [{"text": s.text[:600], "at": s.at} for s in copy.summaries], lambda x: x["text"])
        new = [f for f in (" ".join(f.split())[:300] for f in copy.facts) if f and f not in db["facts"]]
        new = new[: max(0, mem.MAX_FACTS - len(db["facts"]))]  # never push out a fact that is already here
        db["facts"] += list(dict.fromkeys(new))
        added += len(set(new))
        mem._save(db)
        have = daily_tools._load_profile()
        for k, v in copy.profile.items():
            if k not in have and daily_tools.save_profile(k, v).startswith("Saved"):
                added += 1
        contacts = contacts_tools._load()
        fresh = {n: p for n, p in copy.contacts.items() if n not in contacts and p.isdigit() and 8 <= len(p) <= 15}
        if fresh:
            contacts_tools._save({**contacts, **fresh})
            added += len(fresh)
    return f"Restored {added} items." if added else "Everything in that copy is already here."


def remove_leftovers() -> None:
    """Half-written files that a crash left behind. They hold private data and are never used again."""
    for f in DATA.glob("*.tmp"):
        try:
            if time.time() - f.stat().st_mtime > 3600:  # never one that is being written now
                f.unlink()
        except OSError:
            pass


def daily() -> None:
    """Keep one copy per day for a week, outside the files in use. Nothing is written while there is nothing to save."""
    folder = DATA / "backups"
    path = folder / file_name()
    if path.exists():
        return
    copy = collect()
    if not any(copy[k] for k in ("notes", "todos", "facts", "summaries", "profile", "contacts", "reminders")):
        return
    atomic_write(path, json.dumps(copy, ensure_ascii=False, indent=1))
    remove_leftovers()
    for old in sorted(folder.glob("my_agent-*.json"))[:-KEEP_DAYS]:
        old.unlink(missing_ok=True)


def last_backup() -> str:
    files = sorted((DATA / "backups").glob("my_agent-*.json"))
    return files[-1].stem.removeprefix("my_agent-") if files else ""


def data_writable() -> bool:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        probe = DATA / f".probe-{os.getpid()}"
        probe.write_text("ok")
        probe.unlink()
        return True
    except OSError:
        return False

"""Notes, to-dos, reminders, long-term facts and short summaries of past chats, saved in data/memory.json on the PC."""

import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from .util import data_lock, local_now, read_json, write_json

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "memory.json"
_lock = data_lock  # shared with other agent programs on this PC


def _load() -> dict:
    empty = {"notes": [], "todos": [], "reminders": [], "facts": [], "summaries": []}
    return _number({**empty, **read_json(DATA_FILE, empty)})


def _number(db: dict) -> dict:
    """Give every note, to-do and reminder a number that never changes and is never used again, so "delete number 3" always
    means the item the user was shown, also after a search or another delete."""
    seq = db.setdefault("seq", {})
    for kind in ("notes", "todos", "reminders"):
        top = max([seq.get(kind, 0), *(x.get("id", 0) for x in db[kind])])
        for x in db[kind]:
            if not x.get("id"):
                top += 1
                x["id"] = top
        seq[kind] = top
    return db


def _find(items: list, number) -> dict | None:
    try:
        return next((x for x in items if x["id"] == int(number)), None)
    except (TypeError, ValueError):
        return None


def _save(db: dict) -> None:
    write_json(DATA_FILE, db)


def _now() -> str:
    return local_now().strftime("%Y-%m-%d %H:%M")


def _words(text: str) -> set[str]:
    """Lower-case words of 3+ letters (Latin or Devanagari), for duplicate checks and relevance."""
    return {w for w in re.findall(r"[\w\u0900-\u097f]{3,}", (text or "").lower())}


_FILLER = {"user", "the", "a", "an", "i", "my", "me", "is", "am", "are", "mera", "meri", "mere", "mujhe", "hai", "ka", "ki", "ke", "ko"}


def _same(a: str, b: str) -> bool:
    """True only when two facts say the same thing, apart from filler and the user's own name ("likes basmati rice" and
    "Om likes basmati rice"). Any other difference, such as another person, number or "not", makes it a different fact."""
    skip = _FILLER | set(os.getenv("USER_NAME", "Om").lower().split())
    wa, wb = ({w for w in re.findall(r"[\w\u0900-\u097f]+", x.lower()) if w not in skip} for x in (a, b))
    return wa == wb if wa and wb else a.strip().lower() == b.strip().lower()


def _similar(a: str, b: str) -> bool:
    """Facts that may be about the same thing: used only to mention the older one, never to delete it."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.8 and abs(len(wa) - len(wb)) <= 2


# ---------------- Notes ----------------

def add_note(text: str) -> str:
    """Save a note for the user.

    Args:
        text: The note content.
    """
    with _lock:
        db = _load()
        db["notes"].append({"text": text, "at": _now()})
        _save(db)
    return "Note save kar liya."


def list_notes(search: str = "") -> str:
    """Read back saved notes, optionally filtered by a word.

    Args:
        search: Optional word to filter notes.
    """
    notes = [n for n in _load()["notes"] if search.lower() in n["text"].lower()]
    if not notes:
        return "No notes found."
    return "\n".join(f"{n['id']}. {n['text']} ({n['at']})" for n in notes[-20:])


# ---------------- To-dos ----------------

def add_todo(task: str) -> str:
    """Add a task to the user's to-do list.

    Args:
        task: The task to add.
    """
    with _lock:
        db = _load()
        db["todos"].append({"task": task, "done": False, "at": _now()})
        _save(db)
    return f"To-do mein add kiya: {task}"


def list_todos() -> str:
    """Show the user's to-do list with numbers."""
    todos = _load()["todos"]
    if not todos:
        return "The to-do list is empty."
    return "\n".join(f"{t['id']}. [{'x' if t['done'] else ' '}] {t['task']}" for t in todos)


def complete_todo(number: int) -> str:
    """Mark a to-do as done by its number from list_todos.

    Args:
        number: The number shown by list_todos.
    """
    with _lock:
        db = _load()
        todo = _find(db["todos"], number)
        if not todo:
            return "There is no task with that number."
        todo["done"] = True
        _save(db)
        return f"Done mark kiya: {todo['task']}"


# ---------------- Reminders ----------------

def add_reminder(text: str, minutes_from_now: int = 0, at_time: str = "") -> str:
    """Set a reminder. Give either minutes_from_now OR at_time.

    Args:
        text: What to remind about.
        minutes_from_now: Remind after this many minutes.
        at_time: Exact time as 'YYYY-MM-DD HH:MM' (24h) in the user's local time.
    """
    if at_time:
        try:
            due = datetime.strptime(at_time, "%Y-%m-%d %H:%M")
        except ValueError:
            return "Use the time format 'YYYY-MM-DD HH:MM'."
        if due < local_now() - timedelta(minutes=2):
            return f"That time ({due:%d %b %Y, %I:%M %p}) has already passed, so I set no reminder. Ask for a time in the future."
    elif minutes_from_now > 0:
        due = local_now() + timedelta(minutes=minutes_from_now)
    else:
        return "When should the reminder fire? Give minutes or a time."
    with _lock:
        db = _load()
        db["reminders"].append({"text": text, "due": due.strftime("%Y-%m-%d %H:%M"), "fired": False})
        _save(db)
    return f"Reminder set: '{text}' at {due:%d %b %I:%M %p}."


def list_reminders() -> str:
    """List upcoming reminders with their numbers."""
    rem = [r for r in _load()["reminders"] if not r["fired"]]
    if not rem:
        return "No upcoming reminders."
    return "\n".join(f"{r['id']}. {r['text']} at {r['due']}" for r in sorted(rem, key=lambda r: r["due"]))


def _key(r: dict) -> str:
    return f"{r['id']}@{r['due']}"  # the time is part of it: after a snooze it is a new reminder


def due_reminders() -> list[dict]:
    """Reminders to show now: every one nobody has seen yet, and for ten minutes also those another device showed."""
    now, recent = _now(), (local_now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")
    return [{"key": _key(r), "text": r["text"]} for r in _load()["reminders"]
            if r["due"] <= now and (not r["fired"] or r["due"] >= recent)]


def mark_seen(keys: list[str]) -> None:
    """A page showed these reminders to the user."""
    if not keys:
        return
    with _lock:
        db = _load()
        hits = [r for r in db["reminders"] if not r["fired"] and _key(r) in keys]
        for r in hits:
            r["fired"] = True
        if hits:
            _save(db)


def claim_unseen(seconds: int = 75) -> list[str]:
    """Due reminders no page has shown after this time: the PC itself must tell the user. Each is returned only once."""
    before = (local_now() - timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M")
    with _lock:
        db = _load()
        hits = [r for r in db["reminders"] if not r["fired"] and r["due"] <= before and r.get("popup") != r["due"]]
        for r in hits:
            r["popup"] = r["due"]  # stays unseen, so a page opened later still shows it
        if hits:
            _save(db)
    return [r["text"] for r in hits]


# ---------------- Long-term facts ----------------

def remember_fact(fact: str) -> str:
    """Remember a permanent fact about the user (preferences, people, details) for future chats.
    An older fact with the same words is replaced. A similar one is kept and mentioned: if the new fact replaces it,
    call forget_fact with its number.

    Args:
        fact: The fact to remember.
    """
    fact = " ".join(str(fact).split())[:300]
    if not fact:
        return "There was nothing to remember."
    with _lock:
        db = _load()
        facts = db.setdefault("facts", [])
        old = [f for f in facts if _same(f, fact)]
        db["facts"] = [f for f in facts if f not in old] + [fact]
        db["facts"] = db["facts"][-MAX_FACTS:]
        _save(db)
        like = [f for f in db["facts"][:-1] if _similar(f, fact)]
        if like:
            nums = _number_facts(db["facts"])
            return "Yaad rakh liya. A similar fact is still saved: " + "; ".join(f"{nums[f]}. {f}" for f in like[-3:]) + ". Forget it if it is out of date."
    return "Yaad rakh liya." if not old else "Updated what I remembered."


_shown_facts: dict[int, str] = {}


def _number_facts(facts: list[str]) -> dict[str, int]:
    """Number the facts and remember what each number meant, so forgetting "2 and 3" one after the other removes the right ones."""
    _shown_facts.clear()
    _shown_facts.update(enumerate(facts, 1))
    return {f: n for n, f in _shown_facts.items()}


def list_facts(search: str = "") -> str:
    """List the facts remembered about the user, with numbers (for forget_fact).

    Args:
        search: Optional word to filter facts.
    """
    facts = get_facts()
    rows = [(n, f) for f, n in _number_facts(facts).items() if search.lower() in f.lower()]
    if not rows:
        return "I have not saved any matching facts."
    return "\n".join(f"{n}. {f}" for n, f in rows[-40:])


def forget_fact(what: str) -> str:
    """Forget a remembered fact. Give its number from list_facts, or words from the fact ("mera fav color").

    Args:
        what: The fact number, or words that appear in the fact.
    """
    what = str(what).strip()
    with _lock:
        db = _load()
        facts = db.get("facts", [])
        if what.isdigit():
            if not _shown_facts:
                _number_facts(facts)
            gone = [f for f in facts if f == _shown_facts.get(int(what))]
            if not gone:
                return "There is no fact with that number. Use list_facts to see the numbers."
        else:
            ww = _words(what)
            gone = [f for f in facts if what.lower() in f.lower() or (ww and ww <= _words(f))]
            if len(gone) > 1:
                nums = _number_facts(facts)
                return "Several facts match, so I forgot nothing. Say which number: " + "; ".join(f"{nums[f]}. {f}" for f in gone[:6])
            if not gone:
                return "No remembered fact matches that."
        db["facts"] = [f for f in facts if f not in gone]
        _save(db)
    return f"Forgot: {gone[0]}"


def get_facts() -> list[str]:
    return _load().get("facts", [])


def relevant_facts(query: str = "", limit: int = 25) -> list[str]:
    """Facts for the system prompt: all of them while there are few, else the ones that share words with the
    recent conversation plus the newest ones. Keeps the prompt short and fast as memory grows."""
    facts = get_facts()
    if len(facts) <= limit:
        return facts
    q = _words(query)
    matching = [i for i in sorted(range(len(facts)), key=lambda i: (len(q & _words(facts[i])), i), reverse=True)
                if q & _words(facts[i])][: limit * 2 // 3]
    pick = set(matching)
    for i in range(len(facts) - 1, -1, -1):  # fill the rest with the newest facts
        if len(pick) >= limit:
            break
        pick.add(i)
    return [facts[i] for i in sorted(pick)]


# ---------------- Edit notes / to-dos / reminders ----------------

def delete_note(number: int) -> str:
    """Delete a saved note by its number from list_notes. The number of a note never changes.

    Args:
        number: The number shown by list_notes.
    """
    with _lock:
        db = _load()
        gone = _find(db["notes"], number)
        if not gone:
            return "There is no note with that number."
        db["notes"].remove(gone)
        _save(db)
    return f"Deleted the note: {gone['text'][:80]}"


def delete_todo(number: int = 0, clear_done: bool = False) -> str:
    """Remove a to-do by its number from list_todos, or remove every finished to-do with clear_done=True.

    Args:
        number: The number shown by list_todos.
        clear_done: True to remove all to-dos marked done.
    """
    with _lock:
        db = _load()
        if clear_done:
            before = len(db["todos"])
            db["todos"] = [t for t in db["todos"] if not t["done"]]
            _save(db)
            return f"Removed {before - len(db['todos'])} finished to-dos."
        gone = _find(db["todos"], number)
        if not gone:
            return "There is no task with that number."
        db["todos"].remove(gone)
        _save(db)
    return f"Removed from the to-do list: {gone['task']}"


def _match_reminder(rems: list, what: str):
    what = str(what).strip()
    live = [r for r in rems if not r["fired"]]
    live.sort(key=lambda r: r["due"])
    if what.isdigit():
        return [r for r in live if r["id"] == int(what)]
    return [r for r in live if what.lower() in r["text"].lower()]


def cancel_reminder(what: str) -> str:
    """Cancel an upcoming reminder. Give its number from list_reminders or words from its text.

    Args:
        what: Reminder number (from list_reminders) or words from the reminder.
    """
    with _lock:
        db = _load()
        hits = _match_reminder(db["reminders"], what)
        if len(hits) != 1:
            return "No upcoming reminder matches that." if not hits else "Several reminders match. Say the number from list_reminders."
        db["reminders"].remove(hits[0])
        _save(db)
    return f"Cancelled the reminder: {hits[0]['text']}"


def snooze_reminder(what: str, minutes: int = 10) -> str:
    """Move an upcoming reminder later, or bring back one that just fired ("5 minute baad phir yaad dilana").

    Args:
        what: Reminder number from list_reminders, or words from its text.
        minutes: How many minutes from now it should fire again.
    """
    minutes = max(1, min(int(minutes), 7 * 24 * 60))
    with _lock:
        db = _load()
        hits = _match_reminder(db["reminders"], what)
        if not hits and not str(what).strip().isdigit():  # a reminder that already fired can be snoozed too
            fired = [r for r in db["reminders"] if r["fired"] and str(what).lower() in r["text"].lower()]
            hits = fired[-1:]
        if len(hits) != 1:
            return "No reminder matches that." if not hits else "Several reminders match. Say the number from list_reminders."
        due = local_now() + timedelta(minutes=minutes)
        hits[0].update(due=due.strftime("%Y-%m-%d %H:%M"), fired=False)
        _save(db)
    return f"Snoozed '{hits[0]['text']}' to {due:%I:%M %p}."


# ---------------- Summaries of older conversation (written by the agent, not an AI tool) ----------------

def add_summary(text: str) -> None:
    text = " ".join(str(text).split())[:600]
    if not text:
        return
    with _lock:
        db = _load()
        db.setdefault("summaries", []).append({"text": text, "at": _now()})
        db["summaries"] = db["summaries"][-MAX_SUMMARIES:]
        _save(db)


def recent_summaries(n: int = 4) -> list[str]:
    return [f"{s['at']}: {s['text']}" for s in _load().get("summaries", [])[-n:]]


MAX_FACTS = 300
MAX_SUMMARIES = 20

MEMORY_TOOLS = [add_note, list_notes, delete_note, add_todo, list_todos, complete_todo, delete_todo,
                add_reminder, list_reminders, cancel_reminder, snooze_reminder, remember_fact, list_facts, forget_fact]

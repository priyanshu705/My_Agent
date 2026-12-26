"""Phase 3: WhatsApp on your personal number, by automating WhatsApp Web.

A separate browser window (Edge/Chrome) opens with WhatsApp Web. Scan the QR code
once (setup_whatsapp.bat); the login stays saved in data/wa_profile.

This is unofficial automation. Keep usage personal and low-volume: the agent
waits between messages and caps messages per hour to reduce the risk of a ban.
WhatsApp changes its web page often; if something stops working, the selectors
at the top of this file are the place to update.
"""

import logging
import os
import re
import secrets
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .contacts_tools import _norm_phone, find_matches

from .util import data_lock, local_now, read_json, write_json

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / "data" / "wa_profile"
DEBUG_SHOT = ROOT / "data" / "wa_debug.png"
SCHEDULE_FILE = ROOT / "data" / "wa_scheduled.json"
WA_URL = os.getenv("WA_URL", "https://web.whatsapp.com")

log = logging.getLogger("agent")
MIN_GAP_SECONDS = 5
MAX_PER_HOUR = 30
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".3gp", ".mov"}

# Selectors: several options each, because WhatsApp Web changes its markup.
SEL = {
    "logged_in": ["#pane-side", "[aria-label='Chat list']"],
    "qr": ["canvas[aria-label*='Scan']", "div[data-ref] canvas", "[data-testid='qrcode']", "canvas"],
    "search": ["div[contenteditable='true'][data-tab='3']", "input[aria-label*='Search']",
               "div[aria-label*='Search'][contenteditable='true']", "[role='textbox'][aria-label*='Search']"],
    "compose": ["footer div[contenteditable='true']", "#main div[contenteditable='true'][data-tab='10']",
                "#main [role='textbox']"],
    "chat_title": ["#main header span[title]", "#main header span[dir='auto']", "#main header"],
    "attach": ["[aria-label='Attach']", "span[data-icon='plus']", "span[data-icon='attach-menu-plus']",
               "span[data-icon='clip']", "[title='Attach']"],
    "media_send": ["[aria-label='Send']", "span[data-icon='send']", "div[role='button'] span[data-icon='wds-ic-send-filled']"],
    "invalid_number": ["text=Phone number shared via url is invalid", "text=invalid"],
}

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="whatsapp")  # Playwright must stay on one thread
_state = {"pw": None, "ctx": None, "page": None}
_sent_times: deque = deque()
_lock = data_lock


# ---------------- browser plumbing (runs on the worker thread) ----------------

def _launch():
    from playwright.sync_api import sync_playwright
    if _state["page"] and not _state["page"].is_closed():
        return _state["page"]
    if _state["pw"] is None:
        _state["pw"] = sync_playwright().start()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    headless = os.getenv("WA_HEADLESS", "0") == "1"
    last_err = None
    for channel in (os.getenv("WA_BROWSER", ""), "msedge", "chrome", None):
        if channel == "":
            continue
        try:
            kw = {"channel": channel} if channel else {}
            ctx = _state["pw"].chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=headless, viewport={"width": 1100, "height": 800}, **kw)
            break
        except Exception as e:
            last_err = e
    else:
        raise RuntimeError(f"The browser did not start (Edge or Chrome is required): {last_err}")
    _state["ctx"] = ctx
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(WA_URL, wait_until="domcontentloaded")
    _state["page"] = page
    return page


def _first(page, key, timeout=0, visible=True):
    """Return the first (visible) locator for a selector group, optionally waiting."""
    end = time.time() + timeout / 1000
    while True:
        for s in SEL[key]:
            loc = page.locator(s).first
            try:
                if loc.count() and (not visible or loc.is_visible()):
                    return loc
            except Exception:
                pass
        if time.time() >= end:
            return None
        page.wait_for_timeout(300)


def _ready(page, timeout=45000) -> str:
    """'ok' when logged in, 'qr' when waiting for the QR scan."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        if _first(page, "logged_in", visible=False):
            return "ok"
        if _first(page, "qr") and not _first(page, "logged_in", visible=False):
            page.wait_for_timeout(1500)
            if not _first(page, "logged_in", visible=False):
                return "qr"
        page.wait_for_timeout(500)
    return "timeout"


def _debug(page):
    try:
        page.screenshot(path=str(DEBUG_SHOT))
    except Exception:
        pass


def _check_rate():
    now = time.time()
    while _sent_times and now - _sent_times[0] > 3600:
        _sent_times.popleft()
    if len(_sent_times) >= MAX_PER_HOUR:
        raise RuntimeError(f"Safety limit: I will not send more than {MAX_PER_HOUR} messages per hour.")
    if _sent_times and now - _sent_times[-1] < MIN_GAP_SECONDS:
        time.sleep(MIN_GAP_SECONDS - (now - _sent_times[-1]))


def _type_message(page, box, message: str):
    box.click()
    for i, line in enumerate(message.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        page.keyboard.insert_text(line)


def _open_chat_by_number(page, phone: str) -> str:
    page.goto(f"{WA_URL}/send?phone={phone}", wait_until="domcontentloaded")
    box = None
    end = time.time() + 40
    while time.time() < end:
        box = _first(page, "compose")
        if box:
            break
        for s in SEL["invalid_number"]:
            if page.locator(s).count():
                raise RuntimeError(f"{phone} is not on WhatsApp or the number is wrong.")
        page.wait_for_timeout(500)
    if not box:
        _debug(page)
        raise RuntimeError("The chat did not open (WhatsApp Web did not load).")
    return phone


# Each chat row's own name: the first titled text in the row. Later ones can be the last message, which must never be
# mistaken for a person. With a wanted title it returns that element, else the list of names.
CHAT_ROWS_JS = """(want) => {
  const rows = [...document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]')];
  const all = rows.length ? rows.map(r => r.querySelector('span[title]')) : [...document.querySelectorAll('#pane-side span[title]')];
  const names = [...new Set(all.filter(Boolean))];
  return want === null ? names.map(e => e.getAttribute('title')) : names.find(e => e.getAttribute('title') === want) || null;
}"""


def pick_chat(titles: list[str], name: str) -> str:
    """The one chat this name means: the exact name if there is one, else the only chat containing it. Never a guess."""
    want = name.strip().lower()
    titles = list(dict.fromkeys(t for t in titles if t))
    exact = [t for t in titles if t.strip().lower() == want]
    hits = exact or [t for t in titles if want and want in t.lower()]
    if not hits:
        raise LookupError(f"'{name}' was not found in the WhatsApp chat list.")
    if len(hits) > 1:
        raise LookupError(f"Several WhatsApp chats match '{name}': " + "; ".join(hits[:6]) + ". Ask the user which one, then use that full name.")
    return hits[0]


def _find_chat(page, name: str) -> str:
    """Search the chat list and return the exact title of the one chat that matches."""
    search = _first(page, "search", 10000)
    if not search:
        _debug(page)
        raise RuntimeError("WhatsApp search box not found.")
    search.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.insert_text(name)
    page.wait_for_timeout(2000)
    try:
        return pick_chat(page.evaluate(CHAT_ROWS_JS, None), name)
    except LookupError:
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.press("Escape")
        raise


def _open_chat_by_name(page, name: str, exact: bool = False) -> str:
    title = _find_chat(page, name)
    if exact and title != name:
        raise LookupError(f"The chat '{name}' you confirmed is no longer in the list, so nothing was sent.")
    hit = page.evaluate_handle(CHAT_ROWS_JS, title).as_element()
    if hit is None:
        raise LookupError(f"The chat '{title}' disappeared from the list, so nothing was opened. Try again.")
    hit.click()
    if not _first(page, "compose", 10000):
        _debug(page)
        raise RuntimeError("The chat did not open.")
    return title


def _open_chat(page, target: dict) -> str:
    return _open_chat_by_number(page, target["phone"]) if target.get("phone") else _open_chat_by_name(page, target["name"], target.get("exact", False))


def _attach_file(page, path: Path, caption: str):
    btn = _first(page, "attach", 8000)
    if not btn:
        _debug(page)
        raise RuntimeError("Attach button not found.")
    btn.click()
    page.wait_for_timeout(800)
    is_media = path.suffix.lower() in IMAGE_EXT
    inputs = page.locator("input[type='file']")
    chosen = None
    for i in range(inputs.count()):
        accept = (inputs.nth(i).get_attribute("accept") or "").lower()
        if is_media and "image" in accept:
            chosen = inputs.nth(i)
            break
        if not is_media and (accept in ("", "*") or "image" not in accept):
            chosen = inputs.nth(i)
            break
    if chosen is None and inputs.count():
        chosen = inputs.first
    if chosen is None:
        _debug(page)
        raise RuntimeError("File upload option not found.")
    chosen.set_input_files(str(path))
    send = _first(page, "media_send", 20000)
    if not send:
        _debug(page)
        raise RuntimeError("Send button not found in the file preview.")
    if caption:
        page.keyboard.insert_text(caption)
    send.click()


MARK_LAST_JS = "() => { const o = document.querySelectorAll('#main .message-out'); window.__agentLast = o[o.length - 1] || null; }"
# The newest outgoing message, if it is a new one: does it hold our text, and is it still waiting (clock symbol)?
SENT_JS = """(text) => {
  const o = document.querySelectorAll('#main .message-out'), last = o[o.length - 1];
  if (!last || last === window.__agentLast) return 'no';
  const plain = s => (s || '').toLowerCase().replace(/[^\\p{L}\\p{N}]+/gu, '');
  if (!plain(last.innerText).includes(plain(text).slice(0, 60))) return 'no';
  return last.querySelector('[data-icon="msg-time"]') ? 'waiting' : 'sent';
}"""


def _wait_sent(page, text: str, seconds: float = 15) -> str:
    end, state = time.time() + seconds, "no"
    while time.time() < end:
        try:
            state = page.evaluate(SENT_JS, text)
        except Exception:
            state = "no"
        if state == "sent":
            break
        page.wait_for_timeout(500)
    return state


def _do_send(target: dict, message: str = "", file_path: str = "") -> str:
    page = _launch()
    status = _ready(page)
    if status == "qr":
        return "WhatsApp is not logged in. Scan the QR code in the open window with your phone, then ask again."
    if status != "ok":
        _debug(page)
        return "WhatsApp Web did not load. Check your internet connection."
    _check_rate()
    title = _open_chat(page, target)
    page.evaluate(MARK_LAST_JS)
    if file_path:
        _attach_file(page, Path(file_path), message)
    else:
        box = _first(page, "compose", 5000)
        _type_message(page, box, message)
        page.keyboard.press("Enter")
    _sent_times.append(time.time())
    what = f"file {Path(file_path).name}" if file_path else "message"
    who = target.get("label") or title
    state = _wait_sent(page, message, 60 if file_path else 15)
    if state == "sent":
        return f"WhatsApp {what} sent: {who}."
    if state == "waiting":
        return f"WhatsApp has the {what} for {who} but it has not gone out yet. Do not send it again: it goes when the connection is back."
    _debug(page)
    return f"I pressed send for the {what} to {who}, but could not see it in the chat. Do not send it again; ask the user to check the chat first."


def _do_unread(limit: int) -> str:
    page = _launch()
    status = _ready(page)
    if status != "ok":
        return "WhatsApp is not logged in. Scan the QR code in the window." if status == "qr" else "WhatsApp Web did not load."
    page.wait_for_timeout(1500)
    rows = page.evaluate("""(limit) => {
      const rows = [...document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]')];
      const out = [];
      for (const r of rows) {
        const badge = r.querySelector('[aria-label*="unread" i]');
        if (!badge) continue;
        const titles = [...r.querySelectorAll('span[title]')].map(s => s.getAttribute('title'));
        out.push({ name: titles[0] || '', last: titles[titles.length - 1] || '', count: (badge.innerText || '').trim() });
        if (out.length >= limit) break;
      }
      return out;
    }""", limit)
    if not rows:
        return "No unread WhatsApp messages."
    return "\n".join(f"- {r['name']} ({r['count'] or 'new'}): {r['last'] if r['last'] != r['name'] else ''}" for r in rows)


def _do_read_chat(target: dict, count: int) -> str:
    page = _launch()
    if _ready(page) != "ok":
        return "WhatsApp is not logged in. Scan the QR code in the window."
    title = _open_chat(page, target)
    page.wait_for_timeout(1500)
    msgs = page.evaluate("""(count) => {
      const nodes = [...document.querySelectorAll('#main [data-pre-plain-text]')].slice(-count);
      return nodes.map(n => {
        const meta = n.getAttribute('data-pre-plain-text') || '';
        const text = (n.querySelector('.selectable-text') || n).innerText || '';
        return (meta + ' ' + text).trim();
      });
    }""", count)
    if not msgs:
        return f"No text messages found in the chat with {title}."
    return f"{title} ke last messages:\n" + "\n".join(msgs)


def _run(fn, *args, timeout=150):
    try:
        return _pool.submit(fn, *args).result(timeout=timeout)
    except LookupError as e:
        return str(e)
    except Exception as e:
        return f"WhatsApp error: {e}"


CHAT = "chat:"  # a recipient the user already confirmed by its exact chat title


def recipient_name(to: str) -> str:
    return to.removeprefix(CHAT)


def _target(to: str) -> dict:
    """Turn 'Jyotish' or '98765 43210' into {'phone': ..} or {'name': ..}. Raises LookupError when several numbers match."""
    if to.startswith(CHAT):
        return {"name": recipient_name(to), "label": recipient_name(to), "exact": True}
    digits = re.sub(r"\D", "", to)
    if len(digits) >= 8 and len(digits) >= len(re.sub(r"\s", "", to)) - 2:
        phone = _norm_phone(to)
        if not phone:
            raise LookupError(f"{to} needs its country code. Ask the user for the full number, for example +1 415 555 0123.")
        return {"phone": phone, "label": f"+{phone}"}
    found = [m for m in find_matches(to) if m["phone"]]
    found = [m for m in found if m["name"].strip().lower() == to.strip().lower()] or found
    people = {m["phone"]: m["name"] for m in reversed(found)}
    if len(people) > 1:
        raise LookupError(f"Several contacts match '{to}': " + "; ".join(f"{n} (+{p})" for p, n in list(people.items())[:6])
                          + ". Ask the user which one, then use that phone number.")
    for phone, name in people.items():
        return {"phone": phone, "label": f"{name} (+{phone})"}
    return {"name": to, "label": to}


def prepare_recipient(args: dict) -> tuple[dict, str, str]:
    """Settle WHO gets a message before the user is asked. Returns (args with the fixed recipient, what to show, error).
    The confirmed recipient is then used as it is, so it cannot turn into somebody else between the question and sending."""
    to = str(args.get("to") or "").strip()
    if not to:
        return args, "", "Who should get it? Give a name or a phone number."
    try:
        target = _target(recipient_name(to))
    except LookupError as e:
        return args, "", str(e)
    if target.get("phone"):
        return {**args, "to": "+" + target["phone"]}, target["label"], ""

    def look():
        page = _launch()
        status = _ready(page)
        if status != "ok":
            return "", ("WhatsApp is not logged in. Scan the QR code in the open window with your phone, then ask again."
                        if status == "qr" else "WhatsApp Web did not load. Check your internet connection.")
        return _find_chat(page, target["name"]), ""
    found = _run(look)
    title, error = found if isinstance(found, tuple) else ("", found)
    return ({**args, "to": CHAT + title}, f"{title} (WhatsApp chat)", "") if title else (args, "", error)


# ---------------- AI tools ----------------

def whatsapp_send(to: str, message: str) -> str:
    """Send a WhatsApp text from the user's own number (needs user confirmation).

    Args:
        to: Contact name (as saved / in WhatsApp chats) or phone number.
        message: The message text.
    """
    if not message.strip():
        return "The message is empty."
    try:
        target = _target(to)
    except LookupError as e:
        return str(e)
    return _run(_do_send, target, message)


def whatsapp_send_file(to: str, file_path: str, caption: str = "") -> str:
    """Send a file or photo on WhatsApp (needs user confirmation). Get file_path from search_files first.

    Args:
        to: Contact name or phone number.
        file_path: Full path of the file on the PC.
        caption: Optional message with the file.
    """
    from .pc_tools import safe_path
    p = safe_path(file_path)
    if p is None:
        return "That file is outside the folders I am allowed to send from. Use search_files first."
    if not p.is_file():
        return f"File not found: {file_path}. Use search_files first to get the correct path."
    if p.stat().st_size > 100 * 1024 * 1024:
        return "The file is larger than 100 MB and cannot be sent on WhatsApp."
    try:
        target = _target(to)
    except LookupError as e:
        return str(e)
    return _run(_do_send, target, caption, str(p))


def whatsapp_unread(limit: int = 10) -> str:
    """List WhatsApp chats that have unread messages (name, count, last message).

    Args:
        limit: Max chats to list.
    """
    return _run(_do_unread, int(limit))


def whatsapp_read_chat(contact: str, count: int = 10) -> str:
    """Read the latest messages of one WhatsApp chat.

    Args:
        contact: Contact name or phone number.
        count: How many recent messages.
    """
    try:
        target = _target(contact)
    except LookupError as e:
        return str(e)
    return _run(_do_read_chat, target, int(count))


# ---------------- scheduled messages ----------------

def _load_sched() -> list:
    return read_json(SCHEDULE_FILE, [])


def _save_sched(items: list):
    write_json(SCHEDULE_FILE, items)


def whatsapp_schedule(to: str, message: str, at_time: str, file_path: str = "") -> str:
    """Schedule a WhatsApp message for later (needs user confirmation). The PC and this agent must be running then.

    Args:
        to: Contact name or phone number.
        message: Message text (or caption if a file is given).
        at_time: When to send, 'YYYY-MM-DD HH:MM' in local time.
        file_path: Optional file to send.
    """
    try:
        due = datetime.strptime(at_time.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        return "Use the time format 'YYYY-MM-DD HH:MM'."
    if due <= local_now():
        return "That time has already passed."
    if file_path:
        from .pc_tools import safe_path
        sp = safe_path(file_path)
        if sp is None or not sp.is_file():
            return "That file is missing or outside the folders I am allowed to send from."
        file_path = str(sp)
    with _lock:
        items = _load_sched()
        items.append({"to": to, "message": message, "file": file_path, "due": due.strftime("%Y-%m-%d %H:%M"),
                      "status": "pending"})
        _save_sched(items)
    return f"Scheduled: WhatsApp to {recipient_name(to)} on {due:%d %b at %I:%M %p} (the PC and agent must stay on)."


def whatsapp_list_scheduled() -> str:
    """List pending scheduled WhatsApp messages."""
    items = [i for i in _load_sched() if i["status"] == "pending"]
    if not items:
        return "No scheduled WhatsApp messages."
    return "\n".join(f"{n+1}. {i['due']} -> {recipient_name(i['to'])}: {i['message'][:60]}" for n, i in enumerate(items))


def whatsapp_cancel_scheduled(number: int) -> str:
    """Cancel a scheduled WhatsApp message by its number from whatsapp_list_scheduled.

    Args:
        number: 1-based number.
    """
    with _lock:
        items = _load_sched()
        pending = [i for i in items if i["status"] == "pending"]
        if not 1 <= number <= len(pending):
            return "There is no scheduled message with that number."
        pending[number - 1]["status"] = "cancelled"
        _save_sched(items)
    return "Scheduled message cancelled."


_notices: list[str] = []


def pop_notices() -> list[str]:
    out, _notices[:] = list(_notices), []
    return out


STUCK_AFTER = 600  # seconds: a send that started this long ago was cut off (crash, power loss)


def max_late_minutes() -> int:
    try:
        return max(1, int(os.getenv("WA_MAX_LATE_MINUTES", "60")))
    except ValueError:
        return 60


def _claim_due() -> list[dict]:
    """Take the messages to send now. Late ones are not sent, and cut-off ones are never repeated: the user is told instead."""
    now = local_now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    due, changed = [], False
    with _lock:
        items = _load_sched()
        for i in items:
            who = recipient_name(i["to"])
            if i["status"] == "sending" and time.time() - i.get("started", 0) > STUCK_AFTER:
                i["status"] = "unclear"
                _notices.append(f"The scheduled WhatsApp to {who} ({i['due']}) was interrupted. It may or may not have gone out: please check the chat.")
            elif i["status"] == "pending" and i["due"] <= stamp:
                late = (now - datetime.strptime(i["due"], "%Y-%m-%d %H:%M")).total_seconds() / 60
                if late > max_late_minutes():
                    i["status"] = "missed"
                    _notices.append(f"The WhatsApp to {who} planned for {i['due']} was not sent, because the PC was off or busy at that time.")
                else:
                    i.update(status="sending", started=time.time(), id=i.get("id") or secrets.token_hex(6))
                    due.append(dict(i))
            else:
                continue
            changed = True
        if changed:
            _save_sched(items)
    return due


def _scheduler_tick() -> None:
    for i in _claim_due():
        if i.get("file"):
            result = whatsapp_send_file(i["to"], i["file"], i["message"])
        else:
            result = whatsapp_send(i["to"], i["message"])
        ok = result.startswith("WhatsApp") and " sent:" in result
        with _lock:
            items = _load_sched()
            for j in items:
                if j.get("id") == i["id"]:
                    j["status"] = "sent" if ok else "unclear" if "Do not send it again" in result else "failed"
            _save_sched(items)
        _notices.append(("Scheduled WhatsApp: " if ok else "Scheduled WhatsApp, please check: ") + result)


def _scheduler_loop():
    while True:
        time.sleep(30)
        try:
            _scheduler_tick()
        except Exception:  # one bad round must not stop all later messages
            log.exception("scheduled WhatsApp round failed")


def start_scheduler():
    threading.Thread(target=_scheduler_loop, daemon=True, name="wa-scheduler").start()


def open_for_login() -> str:
    """Open WhatsApp Web and wait up to 2 minutes for the QR scan (used by setup_whatsapp.bat)."""
    def _login():
        page = _launch()
        status = _ready(page, 120000)
        return status
    return _run(_login, timeout=180)


WHATSAPP_TOOLS = [whatsapp_send, whatsapp_send_file, whatsapp_unread, whatsapp_read_chat,
                  whatsapp_schedule, whatsapp_list_scheduled, whatsapp_cancel_scheduled]
WHATSAPP_NEEDS_CONFIRMATION = {"whatsapp_send", "whatsapp_send_file", "whatsapp_schedule"}


if __name__ == "__main__":
    print("WhatsApp Web is opening. On your phone, go to WhatsApp > Linked devices > Link a device and scan the QR code...")
    result = open_for_login()
    print("WhatsApp connected! Now run run.bat." if result == "ok" else f"Login failed ({result}). Please try again.")

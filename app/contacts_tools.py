"""Contacts: your own saved list (data/contacts.json) + Google Contacts."""

import re
from pathlib import Path
from .util import data_lock, read_json, write_json

CONTACTS_FILE = Path(__file__).resolve().parent.parent / "data" / "contacts.json"
_lock = data_lock
_people_warm = False


def _norm_phone(phone: str) -> str:
    """Digits with the country code, or "" when the number is not usable. A number written with + or 00 already has its
    country code. Without one it is taken as Indian only when it looks like an Indian mobile (10 digits, starting 6-9)."""
    text = str(phone).strip()
    digits = re.sub(r"\D", "", text)
    if text.lstrip("( ").startswith("+") or digits.startswith("00"):
        digits = digits.removeprefix("00")
        if digits.startswith("910") and len(digits) == 13:  # +91 (0) 98765 43210
            digits = "91" + digits[3:]
        return digits if 8 <= len(digits) <= 15 and digits[0] != "0" else ""
    digits = digits.lstrip("0")
    if len(digits) == 10:
        return "91" + digits if digits[0] in "6789" else ""
    return digits if 11 <= len(digits) <= 15 else ""


def _load() -> dict:
    return read_json(CONTACTS_FILE, {})


def _save(data: dict):
    write_json(CONTACTS_FILE, data)


def _google_search(name: str) -> list[dict]:
    """Search Google Contacts. Returns [] if Google is not connected or permission is missing."""
    global _people_warm
    try:
        from .google_tools import _service
        people = _service("people", "v1")
        if not _people_warm:  # Google asks for one empty warm-up search first
            people.people().searchContacts(query="", readMask="names").execute()
            _people_warm = True
        res = people.people().searchContacts(query=name, readMask="names,phoneNumbers", pageSize=10).execute()
    except Exception:
        return []
    out = []
    for r in res.get("results", []):
        p = r.get("person", {})
        nm = (p.get("names") or [{}])[0].get("displayName", "")
        for ph in p.get("phoneNumbers", []):
            out.append({"name": nm, "phone": _norm_phone(ph.get("canonicalForm") or ph.get("value", "")), "source": "Google Contacts"})
    return out


def find_matches(name: str) -> list[dict]:
    q = name.lower().strip()
    local = [{"name": n, "phone": p, "source": "saved"} for n, p in _load().items() if q in n.lower()]
    exact = [m for m in local if m["name"].lower() == q]
    if exact:
        return exact
    return local + _google_search(name)


def resolve_contact(name: str) -> dict:
    """Return {'name','phone'} only when exactly one phone matches; else {}."""
    matches = find_matches(name)
    phones = {m["phone"] for m in matches if m["phone"]}
    if len(phones) == 1:
        m = next(m for m in matches if m["phone"])
        return {"name": m["name"], "phone": m["phone"]}
    return {}


def save_contact(name: str, phone: str) -> str:
    """Save or update a contact's phone number in the agent's own contact list.

    Args:
        name: Contact name, e.g. 'Jyotish'.
        phone: Phone number exactly as the user gave it. Keep the + and country code when there is one.
    """
    num = _norm_phone(phone)
    if not num:
        return "That phone number does not look valid. Use a 10-digit Indian mobile number, or + and the country code (for example +65 8123 4567)."
    with _lock:
        data = _load()
        data[name.strip()] = num
        _save(data)
    return f"{name} ka number save kar liya: +{num}"


def find_contact(name: str) -> str:
    """Look up a person's phone number in saved contacts and Google Contacts.

    Args:
        name: Name to search.
    """
    matches = find_matches(name)
    if not matches:
        return (f"'{name}' was not found in saved contacts or Google Contacts. I can search the WhatsApp chat list by name, "
                f"or you can give me the number.")
    return "\n".join(f"- {m['name']}: +{m['phone']} ({m['source']})" for m in matches[:10])


def list_contacts() -> str:
    """List all contacts saved in the agent's own contact list."""
    data = _load()
    if not data:
        return "No contacts saved yet."
    return "\n".join(f"- {n}: +{p}" for n, p in sorted(data.items()))


CONTACT_TOOLS = [save_contact, find_contact, list_contacts]

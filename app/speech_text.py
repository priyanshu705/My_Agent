"""Turn a written reply into text that sounds natural when spoken, for every voice engine.

TTS engines read symbols literally or skip them: "₹1,500" becomes "rupee one comma five hundred", "18°C" loses the
degrees, and URLs or markdown get spelled out. This rewrites them the way an Indian speaker would say them, in plain
English words that also work inside Hinglish sentences. Devanagari text gets Hindi words where they matter.
"""

import re

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_DEV = re.compile(r"[\u0900-\u097f]")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")
UNITS = {"km": "kilometre", "kms": "kilometre", "kg": "kilo", "kgs": "kilo", "gb": "GB", "mb": "MB", "hrs": "hours",
         "hr": "hour", "mins": "minutes", "min": "minutes", "sec": "seconds", "ml": "ml"}
ABBR = [(r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "etcetera"), (r"\bvs\.?(?=\s)", "versus"),
        (r"\bapprox\.", "about"), (r"\bno\.\s*(?=\d)", "number "), (r"\bqty\b", "quantity"), (r"\bmins?\b(?=\W|$)", "minutes")]


def _date(m: re.Match) -> str:
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return m.group(0)
    return f"{d} {MONTHS[mo - 1]} {y}"


def _iso_date(m: re.Match) -> str:
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return m.group(0)
    return f"{d} {MONTHS[mo - 1]} {y}"


def for_speech(text: str) -> str:
    t = str(text or "")
    hindi = bool(_DEV.search(t))
    t = re.sub(r"https?://\S+|www\.\S+", " link ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)            # markdown links -> their text
    t = re.sub(r"\s*->\s*|\s*→\s*", " to ", t)                   # before '>' is removed below
    t = re.sub(r"[*_#`>~|]+", " ", t)                           # markdown marks
    t = _EMOJI.sub(" ", t)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)                        # 1,50,000 -> 150000 (Indian and Western grouping)
    rupee = " रुपये" if hindi else " rupees"
    big = {"k": "thousand", "l": "lakh", "lac": "lakh", "lacs": "lakh", "lakhs": "lakh", "cr": "crore", "crores": "crore"}
    t = re.sub(r"(?:₹|\bRs\.?|\bINR)\s*(\d+(?:\.\d+)?)\s*(k|lakhs?|lacs?|l|crores?|cr|हज़ार|हजार|लाख|करोड़)(?![\w\u0900-\u097f])",
               lambda m: f"{m.group(1)} {big.get(m.group(2).lower(), m.group(2).lower())}{rupee}", t, flags=re.I)  # ₹1.5 lakh
    t = re.sub(r"(?:₹|\bRs\.?|\bINR)\s*(\d+(?:\.\d+)?)(?:\s*/-)?", lambda m: m.group(1) + rupee, t, flags=re.I)
    t = re.sub(r"\$\s*(\d+(?:\.\d+)?)", r"\1 dollars", t)
    t = re.sub(r"(\d)\s*%", r"\1 percent" if not hindi else r"\1 प्रतिशत", t)
    t = re.sub(r"(\d)\s*km\s*/\s*h(?:r)?\b", r"\1 kilometre per hour", t, flags=re.I)
    t = re.sub(r"(-?\d+(?:\.\d+)?)\s*°\s*C\b", r"\1 degree", t)
    t = re.sub(r"(-?\d+(?:\.\d+)?)\s*°", r"\1 degree", t)
    t = re.sub(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", _date, t)  # 25-12-2026 (Indian order)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _iso_date, t)
    t = re.sub(r"(\d+)\s*(" + "|".join(UNITS) + r")\b", lambda m: f"{m.group(1)} {UNITS[m.group(2).lower()]}", t, flags=re.I)
    for rx, word in ABBR:
        t = re.sub(rx, word, t, flags=re.I)
    t = re.sub(r"\s&\s", " aur " if hindi else " and ", t)
    per = {"kg": "kilo", "km": "kilometre", "l": "litre", "pc": "piece", "hr": "hour", "mo": "month", "yr": "year"}
    t = re.sub(r"(?<=\w)\s*/\s*(kg|km|gm?|l|litre|pcs?|piece|hr|hour|day|night|week|mo|month|yr|year|person|head|seat)\b",
               lambda m: " per " + per.get(m.group(1).lower(), m.group(1)), t, flags=re.I)  # ₹50/kg
    t = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", " or ", t)        # veg/non-veg -> veg or non-veg
    t = re.sub(r"\s+([.,!?।])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()

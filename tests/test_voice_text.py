"""Replies are rewritten so voices say them naturally, and Gemini TTS gets a speaking-style direction."""

import pytest

from app import tts_gemini
from app.speech_text import for_speech


@pytest.mark.parametrize("text,said", [
    ("Total ₹1,500 hai", "Total 1500 rupees hai"),
    ("Rs. 2,50,000/- only", "250000 rupees only"),
    ("Battery 45%", "Battery 45 percent"),
    ("Abhi 18°C hai", "Abhi 18 degree hai"),
    ("Train 25-12-2026 ko hai", "Train 25 December 2026 ko hai"),
    ("Meeting 2026-01-05 ko", "Meeting 5 January 2026 ko"),
    ("Dekho https://irctc.co.in/abc pe", "Dekho link pe"),
    ("**Done** ✅", "Done"),
    ("Veg/non-veg & drinks", "Veg or non-veg and drinks"),
    ("Speed 40 km/h", "Speed 40 kilometre per hour"),
    ("Distance 12km", "Distance 12 kilometre"),
    ("e.g. Chrome", "for example Chrome"),
    ("कुल ₹500 और 10%", "कुल 500 रुपये और 10 प्रतिशत"),
    ("Delhi -> Mumbai", "Delhi to Mumbai"),
    ("Version 3.5 is fine", "Version 3.5 is fine"),
])
def test_for_speech(text, said):
    assert for_speech(text) == said


def test_gemini_style_direction(monkeypatch):
    monkeypatch.delenv("GEMINI_TTS_STYLE", raising=False)
    out = tts_gemini.styled("Chrome khol diya.")
    assert out.endswith(":\nChrome khol diya.") and "warm" in out
    monkeypatch.setenv("GEMINI_TTS_STYLE", "off")
    assert tts_gemini.styled("Hi") == "Hi"
    monkeypatch.setenv("GEMINI_TTS_STYLE", "Say cheerfully")
    assert tts_gemini.styled("Hi") == "Say cheerfully:\nHi"

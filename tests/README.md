# Tests

Run from the project folder (`python tests/test_x.py`). They use mock servers and fake shops, so nothing real is bought, sent or paid.

| File | Needs | What it proves |
|---|---|---|
| `test_agent_router.py` | base install | router-first brain, Gemini fallback, tool-call round trips |
| `test_upgrades.py` (pytest) | base install | reminders in TIMEZONE, memory edit/forget/snooze, booking profile allow-list, weather (mocked), fuzzy file search, tool areas, streaming chat, thinking fallback, Gemini CLI safety |
| `test_memory_api.py` (pytest) | base install | Memory/Notes/Tasks/Reminders page edits, stale-page 409, other devices need the PIN |
| `test_security_p0.py` (pytest) | base install (a browser for the page tests, else skipped) | unknown buttons and keys ask first, only the app's own page skips the login, exact WhatsApp recipient, expired phone commands never run, damaged files are restored |
| `test_security_p1.py` (pytest) | base install | guest invitations and unknown websites ask first, country codes, bad arguments never jam a chat, facts and numbered lists, two programs at once, pinned helper programs without keys, sign-in limit, every cloud table has a migration |
| `test_security_p2.py` (pytest) | base install (a browser for one test, else skipped) | sign-out really ends a sign-in, unencrypted access, reminders are never lost, late or interrupted WhatsApp messages, delivery check, all-day events, phone job results, card numbers, data copies, the cloud's time limit, database address |
| `test_production.py` (pytest) | base install | size limits, restarts, old questions, deleted chats, clean-up, the phone relay from start to finish, Gmail and Calendar tools, and that the PC and cloud versions follow the same rules |
| `test_cloud.py` (pytest) | base install | cloud backend with a fake Supabase: memory edits, profile allow-list and hand-off to the PC, weather, NDJSON stream, chat summaries |
| `test_saas_real.py` (pytest) | a real Supabase stack (`tests/stack/stack.py`), else skipped | the service with accounts: sign-up, sign-in, separate data, paired PCs, limits, payments, deletion, administration |
| `web/e2e/saas.js` | the same stack, a browser | the whole way of a customer, from sign-up to deletion |
| `test_windows.py` (pytest) | Windows | real Notepad open/close, Start Menu, file search, screenshot, shutdown timer + `shutdown /a` (runs on the CI Windows runner; skipped elsewhere) |
| `test_voice_text.py` (pytest) | base install | replies rewritten for speech (rupees, percent, dates, links), Gemini voice style |
| `test_bu.py` | `requirements-extra.txt` + Chromium | browser-use guards: final/pay buttons, password fields, domains |
| `test_wmcp.py` | `requirements-extra.txt` | Windows-MCP guards against a mock MCP server (runs on any OS) |
| `test_tts.py` | `kokoro-onnx` + model files in `KOKORO_DIR` | Hindi Kokoro endpoint returns real audio |
| `test_oww.py` | `openwakeword`, `kokoro-onnx`, `scipy` | wake word fires on "hey jarvis", stays quiet on other speech |

On your own PC, run `selftest.bat` for a safe PASS / FAIL / SKIP check of every feature.

What these tests can NOT show: how it behaves on your real PC (real Windows apps, real microphone, real shopping sites, a real free LLM driving browser-use).

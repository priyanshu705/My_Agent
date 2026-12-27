# My_Agent

[![CI](https://github.com/priyanshu705/My_Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/priyanshu705/My_Agent/actions/workflows/ci.yml)

A personal Hinglish voice assistant that runs on your Windows PC. You talk to it in the browser, either by pressing the mic or by saying **"Hey Agent"**, and it does the job: it opens apps, finds files, controls volume, takes screenshots, types text, searches Google or YouTube, saves notes and to-dos, and sets reminders.

It also handles Gmail, Google Calendar and WhatsApp (your own number). The AI behind it is Google **Gemini** (free tier), which uses function calling to decide which tool to run.

## Features

| Area | You can say |
|---|---|
| Apps | "Chrome khol do", "VS Code open karo", "Zoom app kholo" (any app in the Start Menu, fuzzy names), "Notepad band karo" |
| Files | "Om resume pdf dhundho aur khol do" (word order and `_ -` do not matter), "Abhi download hui file kholo", "Kal wali photo dikhao", "Desktop pe kya hai?" |
| System | "Volume 40 kar do", "Brightness 70 karo", "Bluetooth settings kholo", "Screenshot lo", "Battery kitni hai?", "Screen lock karo", "1 ghante baad shutdown karo" / "shutdown cancel karo" |
| Daily | "Aaj ka briefing do" (weather, meetings, mail, to-dos, reminders), "Kal Indore mein baarish hogi?", "Jo copy kiya hai uska summary do / Hindi mein translate karo" |
| Bookings | "Kal Delhi se Gurgaon ki train dekho", "Meri berth preference lower save karo" (name, age, phone, address, berth, food preference are filled in forms automatically) |
| Typing | "Ye type karo: Hello sir, I will join at 5", "Ctrl S dabao" |
| Web | "YouTube pe Arijit ke gaane chalao", "Google pe weather Gurgaon search karo", "Gmail kholo" |
| WhatsApp | "Jyotish ko WhatsApp karo ki main 10 min mein pahunch raha hoon", "Resume Rahul ko WhatsApp karo", "WhatsApp pe kiske message aaye?", "Mom ki chat padho", "Raat 12 baje Rahul ko happy birthday bhejna" |
| Contacts | "Rahul ka number 98765 43210 save karo", "Jyotish ka number kya hai?" |
| Gmail | "Aaj ke unread mail batao", "HR ka last mail padho", "Jyotish ko mail draft karo ki report kal bhejunga", "Sir ko mail bhej do..." |
| Calendar | "Kal meri kya meetings hain?", "Kal 5 baje store visit add karo", "Meeting 6 baje shift karo", "Is hafte kab free hoon?" |
| Memory | "Note karo...", "To-do mein add karo...", "10 minute baad yaad dilana...", "Reminder 15 minute aage karo", "Yaad rakhna ki mera fav color blue hai", "Woh color wala fact bhool jao", "Done wale to-do hata do" |
| Gemini Pro | "Gemini Pro se is topic pe detail mein likhwao" (optional, uses your Google AI Pro subscription, see below) |

The **Memory** page in the UI shows what the agent remembers, and you can change it there: add, edit or forget facts, fill in the booking profile, and read or clear the short summaries of past chats. On the Notes, Tasks and Reminders pages you can delete a note or task, clear completed tasks, and snooze or cancel a reminder. Deleting takes two clicks. The same pages work in the cloud version.

Risky actions (closing apps, typing, pressing keys, locking the screen, shutdown/restart/sleep, sending a mail or WhatsApp, scheduling a WhatsApp, changing or cancelling an event) ask before they run. Press **Confirm** or say **"confirm"** ("haan confirm", "confirm karo") to go ahead. **"cancel"**, "nahi", "ruko" or any sentence with a "no" or "wait" word stops it. Anything else, including a plain "haan" or "ok", runs nothing and the question stays open.

## Setup on Windows (5 minutes)

1. Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/) and tick *"Add Python to PATH"* during install.
2. Get a free Gemini API key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
3. Download this repo: **Code → Download ZIP**, then extract it (or `git clone`).
4. Double-click **`run.bat`**.
   * The first run installs everything and opens a `.env` file in Notepad. Paste your key after `GEMINI_API_KEY=`, save, and close it.
   * Double-click `run.bat` again. The first run also builds the web UI (needs [Node.js 20.9+](https://nodejs.org); without it, a page explains how and links to the hosted UI). The agent opens at **http://localhost:8000**.
5. Open it in **Chrome or Edge** and allow microphone access.

### Check that everything works on your PC

Double-click **`selftest.bat`**. It checks each feature (packages, Gemini key and one tiny Gemini request, memory, weather, clipboard, Start Menu apps, opening and closing Notepad, file search, screenshot, volume, shutdown cancel, browser automation, Google) and prints **PASS**, **FAIL** with a hint, or **SKIP**. The report is saved in `data\selftest_report.txt`.

It is safe to run: it sends nothing, never schedules a shutdown (it only runs `shutdown /a`), restores your clipboard and volume, deletes its test screenshot, tests memory on a temporary copy, and skips the Notepad check if Notepad is already open, so it cannot close your work. Start `run.bat` first if you also want it to check the running server.

### How to use it

* Press the 🎤 button and speak, or
* Open **Settings → Wake word** and switch it on, keep the tab open, and say *"Hey Agent, Chrome khol do"*.
* You can also type in the box.

### No API key yet? Demo mode

Without a Gemini key the agent starts in **Demo mode**: a simple offline brain that understands common commands like "Chrome kholo" or "volume 40 karo". It is much less smart than Gemini, so add your key for the real thing.

## Phase 2: Gmail + Calendar setup (one time, ~10 minutes)

The agent needs your permission to use your Gmail and Calendar. Google asks every app to do this one-time setup.

1. Open [console.cloud.google.com](https://console.cloud.google.com) and sign in with the Gmail account you want to use.
2. At the top, click the project picker, then **New Project**. Name it `My Agent` and click **Create**. Make sure it is selected.
3. Turn on the two APIs. Open each link and click **Enable**:
   * [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com)
   * [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com)
4. Go to **APIs & Services → OAuth consent screen** (it may be called **Google Auth Platform → Branding**). Click **Get started**.
   * App name: `My Agent`, support email: your Gmail.
   * Audience: **External**.
   * Contact email: your Gmail. Agree and **Create**.
5. Go to **Audience** (or *Test users*) and **Add users**: add your own Gmail address. This step is required, otherwise login says "access blocked".
6. Go to **Clients** (or *Credentials*), click **Create client** and pick Application type **Desktop app**. Name it `My Agent` and click **Create**.
7. Click **Download JSON**. Rename the file to **`credentials.json`** and put it in the My_Agent folder, next to `run.bat`.
8. Double-click **`setup_google.bat`**. A Google page opens.
   * Choose your account.
   * You will see "Google hasn't verified this app". That is normal because you made the app yourself. Click **Continue**.
   * Tick all permissions and click **Continue**.
9. When it says *"Google connect ho gaya"*, start `run.bat` again. The header now shows **Gmail ✓**.

Your login is saved in `token.json` on your PC only. Both `credentials.json` and `token.json` are in `.gitignore`, so keep them private and never upload them. To disconnect, delete `token.json`, or remove access at [myaccount.google.com/permissions](https://myaccount.google.com/permissions).

How mails are handled: by default the agent **creates a draft** in Gmail. It sends a mail only when you clearly say "bhej do", and it still asks you to **confirm** first. It never guesses an email address: it looks the person up in your old mails or asks you.

## Phase 3: WhatsApp setup (one time, 2 minutes)

The agent sends WhatsApp messages from **your own number** by controlling WhatsApp Web in a separate Edge/Chrome window.

1. Run `run.bat` once so everything is installed, then close it.
2. Double-click **`setup_whatsapp.bat`**. A browser window opens with WhatsApp Web.
3. On your phone, open WhatsApp → **Settings → Linked devices → Link a device**, and scan the QR code.
4. When it says *"WhatsApp connect ho gaya"*, close it and start `run.bat` again.

The login is saved in `data/wa_profile` (private, never uploaded). When the agent sends something, the WhatsApp window opens and you can watch it type. To hide that window, set `WA_HEADLESS=1` in `.env`.

How the agent finds a person ("Jyotish ko WhatsApp karo"), in this order:

1. **Your saved contacts.** Say "Jyotish ka number ... save karo".
2. **Google Contacts.** This needs the Phase 2 Google login. If you set up Google before Phase 3, run `setup_google.bat` again so it can read contacts, and enable the [People API](https://console.cloud.google.com/apis/library/people.googleapis.com) in the same Google Cloud project.
3. **Your WhatsApp chat list**, searched by name.

Every message, file and scheduled message asks you to **confirm** first and shows you the exact text.

> **Important:** This is unofficial automation of WhatsApp Web. WhatsApp can ban numbers that send bulk or spam messages. Use it for normal personal messages only. As a safety net the agent waits a few seconds between messages and never sends more than 30 per hour. Scheduled messages only go out while your PC and the agent are running.

If WhatsApp changes its website and something stops working, a screenshot is saved to `data/wa_debug.png`, and the selectors at the top of `app/whatsapp_tools.py` need updating.

## Settings (`.env`)

| Key | What it does |
|---|---|
| `GEMINI_API_KEY` | Your Gemini key (required unless the LLM router is set) |
| `GEMINI_MODEL` | Default `gemini-3.5-flash-lite`; other models are tried automatically if it fails |
| `GEMINI_THINKING` | `low` (default, fast), `off`, `medium`, `high` or `auto`. Less thinking = quicker answers |
| `TOOL_ROUTING` | `1` (default) sends only the tools a request needs, which makes each answer faster; `0` sends all of them |
| `CHAT_SUMMARIES` | `1` (default): older parts of a long chat are summarised so the agent still remembers them; `0` turns it off |
| `GEMINI_TTS_STYLE` | How the Gemini voice speaks (default: warm, natural, light Indian accent); `off` sends plain text |
| `AGENT_NAME`, `WAKE_WORD`, `USER_NAME` | Name, wake word, and how it addresses you |
| `RECOGNITION_LANG` | `en-IN` (Hinglish in English letters, recommended) or `hi-IN` |
| `VOICE_LANG` | Voice used to speak replies |
| `TIMEZONE` | Default `Asia/Kolkata`, used for Calendar and reminders |
| `WA_HEADLESS` | `1` hides the WhatsApp window (after the QR login) |
| `WA_MAX_LATE_MINUTES` | A scheduled WhatsApp that is later than this (default `60`) is not sent any more; you are told instead |
| `REMINDER_POPUPS` | `1` (default): Windows shows a reminder when no page is open; `0` turns that off |
| `ALLOW_LAN_HTTP` | `0` (default): sign-in only over an encrypted link. `1` allows plain Wi-Fi access with `run_phone.bat` on a network you trust |

Notes, to-dos, reminders, facts, chat summaries, your booking profile, contacts and the WhatsApp login are saved in the `data/` folder on your PC. They never go to GitHub.

### Faster replies

* Replies stream: the text appears while it is written and the voice starts on the first sentence.
* Only the tools a request needs are sent to Gemini (Gmail, WhatsApp, browser and desktop tools load when the words match, or when the agent asks for them with `use_tools`).
* Thinking is kept low for quick commands (`GEMINI_THINKING`).
* The same spoken phrase is not generated twice: recent voice clips are cached.

### Use your Gemini Pro subscription (optional)

A Gemini app subscription (Google AI Pro / Ultra) does **not** come with an API key, so the agent's main brain still uses
the free AI Studio key. Subscribers do get higher limits in Google's official [Gemini CLI](https://github.com/google-gemini/gemini-cli).
The agent can hand heavy jobs (long writing, deep explanations, research with Google Search) to it:

1. Install [Node.js 20+](https://nodejs.org), then run `npm install -g @google/gemini-cli`.
2. Run `gemini` once in a terminal and choose **Login with Google** with your subscribed account.
3. Add `GEMINI_CLI=1` to `.env` (optional: `GEMINI_CLI_MODEL=gemini-2.5-pro`, or any model your plan includes) and restart.

Then say things like "Gemini Pro se ek detailed comparison likhwao". The CLI runs in an empty folder in `data/` and is never
started with `--yolo`, so it cannot run commands or change files on its own. Google changes these plans often; if the
CLI stops accepting your subscription, the tool says so and everything else keeps working.

## Project structure

```
app/
  main.py          FastAPI server (serves UI + API)
  agent.py         Gemini brain, tool loop, confirm step
  pc_tools.py      Windows: apps, files, volume, screenshot, typing
  web_tools.py     Google search, YouTube, websites
  memory_tools.py  Notes, to-dos, reminders, facts, chat summaries (add, edit, forget, snooze)
  daily_tools.py   Weather (Open-Meteo), morning briefing, clipboard, booking profile
  gemini_cli.py    Optional helper that uses your Gemini Pro subscription through Gemini CLI
  speech_text.py   Rewrites replies for speaking (rupees, percent, dates, no links)
  google_tools.py  Gmail + Google Calendar (Phase 2)
  whatsapp_tools.py WhatsApp Web: send, files, read, schedule (Phase 3)
  contacts_tools.py Saved contacts + Google Contacts lookup
  demo_agent.py    Offline demo brain (no API key)
web/               Web UI (Next.js: overview, chat, voice, automation, notes/tasks/reminders/memory, integrations, settings; light/dark). run.bat builds it once into web/out and the agent serves it
  selftest.py      Feature check for your PC (selftest.bat)
cloud/             Cloud version on Vercel (cloud/api/index.py) + Supabase tables (cloud/migrations)
cloud/saas/        Accounts, plans and payments, for running it as a service (docs/SAAS_SETUP.md)
run.bat            One-click start on Windows
selftest.bat       Checks every feature on this PC: PASS / FAIL / SKIP
setup_google.bat   One-time Google login for Gmail + Calendar
setup_whatsapp.bat One-time WhatsApp QR login
```

## Adding a new skill

Write a normal Python function with type hints and a docstring in any `*_tools.py` file, then add it to that file's tools list. Gemini reads the docstring to decide when to use it.

## Roadmap

- [x] Phase 1: voice, wake word, PC control, web actions, notes/to-dos/reminders
- [x] Phase 2: Gmail (read, search, draft, send) and Google Calendar (view, add, change, cancel, free time)
- [x] Phase 3: WhatsApp on your own number (send text/files, read unread and chats, scheduled messages)
- [ ] Deploy the web UI online so it works from the phone too

## Safety

* The server only listens on `127.0.0.1`, so nobody else on your network can control your PC. Phones come in through the encrypted link of `run_online.bat` and need the PIN.
* **Copies:** Settings, "Copy of your data" downloads your notes, tasks, reminders, facts, booking details and contacts, and can restore them. The PC also keeps one copy a day for 7 days in `data\backups`. The files are not encrypted.
* Problems are written to `data\agent.log`.
* Only the app's own page on this PC works without the PIN. Other websites are refused, even in the same browser.
* On web pages, every button the agent does not recognise as harmless asks you first, and Enter works only in search boxes.
* WhatsApp questions show the exact contact and number (or chat). If several people match, the agent asks which one.
* Each data file has a backup (`.bak`). A damaged file is restored from it, kept as `.corrupt-<time>`, and you are told.
* Inviting guests to a calendar event asks first. After the agent has read mail, chats, web pages or copied text, opening a website it does not know asks too.
* No files or emails are ever deleted. Cancelling a calendar event and every other risky action needs your confirmation.
* Keep `.env` private. It is already in `.gitignore`.

## Power features (all optional, all off by default)

Install once: `pip install -r requirements-extra.txt`, then switch on what you want in `.env`.

| Setting | What it adds | Safety |
|---|---|---|
| `LLM_ROUTER_URL` + `LLM_ROUTER_KEY` | Free multi-provider brain with automatic failover; Gemini stays as the backup | no tools are added |
| `BROWSER_AGENT=1` | `browser_task`: one request does multi-step shopping / ticket / job research (browser-use) | buttons like Place order, Pay, Book, Submit, Apply are refused in code; password/card/OTP fields never typed; only known shopping/booking/job sites; you confirm the final click as before |
| `WINDOWS_MCP=1` | See and operate any Windows app (Windows-MCP). Needs `uv` | only Snapshot, Click, Type, Scroll, Shortcut, App, Wait are started (no PowerShell, registry, files, processes); click/type/shortcut ask you first; pay/send/submit buttons and password/card fields refused; Enter is never pressed |
| `KOKORO_TTS=1` | Free offline Hindi voice (English voice already exists in the UI) | local only |
| `WAKEWORD_ENGINE=openwakeword` | Offline wake word instead of Chrome cloud speech | mic audio stays on the PC; pretrained phrase is English ("hey jarvis") and similar sounds can trigger it. For "hey agent", train your own model and set `OWW_MODEL` |

Not added on purpose: playwright-mcp. The agent already has its own Playwright tools and browser-use, so a third browser controller would only add overlap and more tools for the model to confuse. Tests are in `tests/` (see `tests/README.md`).

## Tests

| What | Where | How |
|---|---|---|
| Security rules: login, access from other computers, approval before risky actions, allowed files | `tests/test_security*.py` | PyTest |
| Upgrades: timezone-correct reminders, memory editing, profile, weather, file search, tool areas, streaming, Gemini CLI, speech text | `tests/test_upgrades.py`, `tests/test_voice_text.py` | PyTest |
| Memory page API: edit facts, notes, tasks, reminders, profile, summaries; stale pages and other devices are refused | `tests/test_memory_api.py` | PyTest |
| Cloud version: the same memory features, weather, profile sent to the PC, streaming (against a fake database) | `tests/test_cloud.py` | PyTest |
| Real Windows: open/close Notepad, Start Menu, file search, screenshot, shutdown timer + `shutdown /a` | `tests/test_windows.py` | PyTest on the Windows runner (skipped elsewhere) |
| Your own PC | `selftest.bat` (`python -m app.selftest`) | Prints PASS / FAIL / SKIP per feature |
| Calls to the AI: tool calls, and the switch to Gemini when the first AI service fails | `tests/test_agent_router.py` | Python script with a mock AI server |
| Screens and buttons, phone sizes, accessibility | `web/e2e/` | Playwright scripts; results in [docs](docs) |

GitHub Actions runs all the Python tests on every push on Linux **and on Windows** (where the real Windows checks and `python -m app.selftest --ci` run too), checks that both versions of the web page build, and scans for secrets.

## Security, privacy and updates
* [SECURITY.md](SECURITY.md): what protects you, what cannot, and what to do when a key leaks
* [PRIVACY.md](PRIVACY.md): where your data is and who receives it
* [RELEASING.md](docs/RELEASING.md): updating, going back to an older version, restoring data

## UI documentation
* [DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md) — tokens, contrast, components, voice-orb states
* [FRONTEND_IMPLEMENTATION.md](docs/FRONTEND_IMPLEMENTATION.md) — architecture, which screens work on the local vs cloud backend, how to run the UI tests
* [UI_UX_AUDIT.md](docs/UI_UX_AUDIT.md) — what was wrong before the redesign
* [RESPONSIVE_TEST_REPORT.md](docs/RESPONSIVE_TEST_REPORT.md), [ACCESSIBILITY_REPORT.md](docs/ACCESSIBILITY_REPORT.md), [INTERACTION_TEST_REPORT.md](docs/INTERACTION_TEST_REPORT.md) — generated test results (and what is *not* covered)

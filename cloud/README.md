# My_Agent cloud (Vercel)

Vercel project settings: Root Directory = `cloud`. The framework (FastAPI) is set in `vercel.json`: with "Other", Vercel answers every `/api/...` address with 404.
Environment variables: GEMINI_API_KEY, SUPABASE_URL, SUPABASE_SERVICE_KEY, ACCESS_PIN (6+ chars).
`SUPABASE_URL` can only be left out with an older service key that starts with `eyJ`. `/api/health` (signed in) says whether the database answers.
Optional: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET.

This project is API-only. The UI is the Next.js app in `web/` (deploy it as its own Vercel project; `API_URL` points it at this one). `public/index.html` just redirects there. Only files in `public/` can be downloaded from the website; keep that folder, or Vercel publishes the source code too.

## Database (Supabase)

For a new Supabase project, run these in the SQL editor, in this order:

1. `migrations/20261201_base_tables.sql`: sessions, messages, to-dos, notes, reminders, PC jobs and `agent_kv`
   (sign-in counters, pending confirmations, live status, Google sign-in). The app cannot start a chat or sign you in without it.
2. `migrations/20261225_memory_profile.sql`: remembered facts, the booking profile and summaries of past chats. Without
   these three the agent still chats; memory is simply left out.

Row Level Security is on with no policies, so only this server (with
the service key) can read or write the tables. The files only create what is missing.

Sign-in: 5 tries per address and 40 in total every 15 minutes.

## What the cloud version can do

Chat with streaming replies (`/api/chat/stream`), to-dos, notes and reminders (add, delete, snooze, cancel),
remembered facts (remember, list, forget), the booking profile (sent to the PC with every `run_on_pc` task so it can
fill booking forms), weather and the morning briefing (Open-Meteo, no key), web search, Gmail and Calendar, and the
Memory page (`/api/memory` plus the same edit endpoints as the PC). When a chat is reset, a 2-3 sentence summary is
kept so later chats remember it (`CHAT_SUMMARIES=0` turns this off).

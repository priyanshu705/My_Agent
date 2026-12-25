# My_Agent cloud (Vercel)

Vercel project settings: Root Directory = `cloud`, Framework = Other.
Environment variables: GEMINI_API_KEY, SUPABASE_SERVICE_KEY, ACCESS_PIN (6+ chars).
Optional: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET.

This project is API-only. The UI is the Next.js app in `web/` (deploy it as its own Vercel project; `API_URL` points it at this one). `index.html` here just redirects there.

## Database (Supabase)

`migrations/20261225_memory_profile.sql` is already applied to the project. For another Supabase project, run it
once in the SQL editor. It adds the tables for remembered facts (`agent_facts`), the booking profile
(`agent_profile`) and summaries of past chats (`agent_summaries`). Like the other tables, Row Level Security is on
with no policies, so only this server (with the service key) can read or write them. Without these tables the
agent still chats; memory is simply left out.

## What the cloud version can do

Chat with streaming replies (`/api/chat/stream`), to-dos, notes and reminders (add, delete, snooze, cancel),
remembered facts (remember, list, forget), the booking profile (sent to the PC with every `run_on_pc` task so it can
fill booking forms), weather and the morning briefing (Open-Meteo, no key), web search, Gmail and Calendar, and the
Memory page (`/api/memory` plus the same edit endpoints as the PC). When a chat is reset, a 2-3 sentence summary is
kept so later chats remember it (`CHAT_SUMMARIES=0` turns this off).

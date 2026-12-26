-- Base tables of the cloud agent. Run this first in a new Supabase project, then 20261225_memory_profile.sql.
-- Written from what cloud/api/index.py reads and writes. It only creates what is missing, so running it on a project that
-- already has these tables changes no data (it does switch Row Level Security on, which the server key is not affected by).
-- RLS is on with no policies: only the server (service key) can read or write.

create table if not exists public.agent_kv (
  key text primary key,
  value jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

create table if not exists public.agent_sessions (
  id text primary key check (char_length(id) between 1 and 80),
  title text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.agent_messages (
  id bigserial primary key,
  session_id text not null references public.agent_sessions (id) on delete cascade,
  role text not null check (role in ('user', 'bot')),
  content text not null default '',
  actions jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.agent_todos (
  id bigserial primary key,
  text text not null,
  done boolean not null default false,
  created_at timestamptz not null default now()
);

create table if not exists public.agent_notes (
  id bigserial primary key,
  text text not null,
  created_at timestamptz not null default now()
);

create table if not exists public.agent_reminders (
  id bigserial primary key,
  text text not null,
  due_at timestamptz not null,
  delivered boolean not null default false,
  created_at timestamptz not null default now()
);

create table if not exists public.agent_jobs (
  id bigserial primary key,
  session_id text not null,
  kind text not null check (kind in ('chat', 'confirm')),
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'pending' check (status in ('pending', 'running', 'done')),
  result jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists agent_messages_session_idx on public.agent_messages (session_id, id);
create index if not exists agent_jobs_pending_idx on public.agent_jobs (id) where status = 'pending';
create index if not exists agent_reminders_due_idx on public.agent_reminders (due_at) where not delivered;

alter table public.agent_kv enable row level security;
alter table public.agent_sessions enable row level security;
alter table public.agent_messages enable row level security;
alter table public.agent_todos enable row level security;
alter table public.agent_notes enable row level security;
alter table public.agent_reminders enable row level security;
alter table public.agent_jobs enable row level security;

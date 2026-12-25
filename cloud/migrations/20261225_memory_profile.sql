-- Memory upgrade for the cloud agent: long-term facts, the booking profile and short summaries of past chats.
-- RLS is on with no policies, like the other agent_* tables: only the server (service key) can read or write them.

create table if not exists public.agent_facts (
  id bigserial primary key,
  text text not null check (char_length(text) between 1 and 300),
  created_at timestamptz not null default now()
);

create table if not exists public.agent_profile (
  field text primary key check (field ~ '^[a-z_]{1,32}$'),
  value text not null check (char_length(value) between 1 and 200),
  updated_at timestamptz not null default now()
);

create table if not exists public.agent_summaries (
  id bigserial primary key,
  text text not null check (char_length(text) between 1 and 600),
  created_at timestamptz not null default now()
);

alter table public.agent_facts enable row level security;
alter table public.agent_profile enable row level security;
alter table public.agent_summaries enable row level security;

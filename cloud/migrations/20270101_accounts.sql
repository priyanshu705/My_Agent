-- Accounts: every row belongs to a user, plus plans, usage limits, paired PCs and an activity log.
-- Run after the two older files. Existing rows go to the built-in user 'owner' (the single-user version with a PIN),
-- which keeps working with this schema. Safe to run again.

do $$
declare t text; c record;
begin
  foreach t in array array['agent_sessions','agent_messages','agent_todos','agent_notes','agent_reminders','agent_jobs',
                           'agent_facts','agent_profile','agent_summaries'] loop
    execute format('alter table public.%I add column if not exists user_id text not null default ''owner''', t);
  end loop;

  -- a chat id is chosen by the browser, so it is only unique per user
  if not exists (select 1 from pg_constraint where conname = 'agent_sessions_user_pkey') then
    for c in select conname from pg_constraint where conrelid = 'public.agent_messages'::regclass and contype = 'f' loop
      execute format('alter table public.agent_messages drop constraint %I', c.conname);
    end loop;
    for c in select conname from pg_constraint where conrelid = 'public.agent_sessions'::regclass and contype = 'p' loop
      execute format('alter table public.agent_sessions drop constraint %I', c.conname);
    end loop;
    alter table public.agent_sessions add constraint agent_sessions_user_pkey primary key (user_id, id);
    delete from public.agent_messages m where not exists
      (select 1 from public.agent_sessions s where s.user_id = m.user_id and s.id = m.session_id);
    alter table public.agent_messages add constraint agent_messages_user_session_fkey
      foreign key (user_id, session_id) references public.agent_sessions (user_id, id) on delete cascade;
  end if;
  if not exists (select 1 from pg_constraint where conname = 'agent_profile_user_pkey') then
    for c in select conname from pg_constraint where conrelid = 'public.agent_profile'::regclass and contype = 'p' loop
      execute format('alter table public.agent_profile drop constraint %I', c.conname);
    end loop;
    alter table public.agent_profile add constraint agent_profile_user_pkey primary key (user_id, field);
  end if;
end $$;

create index if not exists agent_messages_user_idx on public.agent_messages (user_id, session_id, id);
create index if not exists agent_sessions_user_idx on public.agent_sessions (user_id, updated_at desc);
create index if not exists agent_todos_user_idx on public.agent_todos (user_id, id);
create index if not exists agent_notes_user_idx on public.agent_notes (user_id, id);
create index if not exists agent_facts_user_idx on public.agent_facts (user_id, id);
create index if not exists agent_summaries_user_idx on public.agent_summaries (user_id, id);
create index if not exists agent_reminders_user_idx on public.agent_reminders (user_id, due_at) where not delivered;
create index if not exists agent_jobs_user_idx on public.agent_jobs (user_id, id) where status = 'pending';

create table if not exists public.agent_accounts (
  user_id text primary key,
  email text not null,
  name text not null default '' check (char_length(name) <= 60),
  timezone text not null default 'Asia/Kolkata' check (char_length(timezone) <= 60),
  plan text not null default 'free' check (plan ~ '^[a-z]{2,20}$'),
  status text not null default 'active' check (status in ('active', 'suspended', 'deleting')),
  sessions_after timestamptz not null default to_timestamp(0),  -- sign-ins older than this are no longer valid
  terms_version text not null default '',
  email_reminders boolean not null default true,
  terms_at timestamptz,
  subscription_id text unique,
  subscription_status text not null default '',
  paid_until timestamptz,
  created_at timestamptz not null default now()
);

alter table public.agent_reminders add column if not exists emailed_at timestamptz;

create table if not exists public.agent_devices (
  id uuid primary key default gen_random_uuid(),
  user_id text not null references public.agent_accounts (user_id) on delete cascade,
  name text not null default 'PC' check (char_length(name) <= 60),
  token_hash text not null unique,
  created_at timestamptz not null default now(),
  last_seen timestamptz
);
create index if not exists agent_devices_user_idx on public.agent_devices (user_id);

create table if not exists public.agent_usage (
  user_id text not null,
  day date not null,
  kind text not null,
  n bigint not null default 0,
  primary key (user_id, day, kind)
);

create table if not exists public.agent_rates (
  key text primary key,
  n integer not null,
  until timestamptz not null
);

create table if not exists public.agent_audit (
  id bigserial primary key,
  user_id text not null,
  at timestamptz not null default now(),
  event text not null check (char_length(event) <= 60),
  ip text not null default '',
  detail text not null default '' check (char_length(detail) <= 300)
);
create index if not exists agent_audit_user_idx on public.agent_audit (user_id, id desc);

-- Counting happens inside one statement, so simultaneous requests cannot slip past a limit.
create or replace function public.agent_take_quota(p_user text, p_day date, p_kind text, p_amount bigint, p_limit bigint)
returns bigint language plpgsql set search_path = public as $$
declare v bigint;
begin
  if p_amount > p_limit then return -1; end if;
  insert into agent_usage as u (user_id, day, kind, n) values (p_user, p_day, p_kind, p_amount)
    on conflict (user_id, day, kind) do update set n = u.n + excluded.n where u.n + excluded.n <= p_limit
    returning n into v;
  return coalesce(v, -1);
end $$;

create or replace function public.agent_hit_rate(p_key text, p_limit integer, p_seconds integer)
returns boolean language plpgsql set search_path = public as $$
declare v integer;
begin
  insert into agent_rates as r (key, n, until) values (p_key, 1, now() + make_interval(secs => p_seconds))
    on conflict (key) do update set n = case when r.until <= now() then 1 else r.n + 1 end,
                                    until = case when r.until <= now() then excluded.until else r.until end
    returning n into v;
  return v <= p_limit;
end $$;

-- Reminders that nobody has seen two minutes after they were due. Marked while they are handed out, so nobody gets one twice.
create or replace function public.agent_claim_reminders(p_limit integer)
returns table (id bigint, text text, email text) language sql set search_path = public as $$
  update agent_reminders r set emailed_at = now() from agent_accounts a
  where a.user_id = r.user_id and r.id in (
    select x.id from agent_reminders x join agent_accounts y on y.user_id = x.user_id
    where not x.delivered and x.emailed_at is null and x.due_at < now() - interval '2 minutes' and x.due_at > now() - interval '1 day'
      and y.status = 'active' and y.email_reminders
    order by x.due_at limit p_limit for update of x skip locked)
  returning r.id, r.text, a.email;
$$;

create or replace function public.agent_delete_user(p_user text)
returns void language plpgsql set search_path = public as $$
begin
  if p_user is null or p_user = '' or p_user = 'owner' then raise exception 'refused'; end if;
  delete from agent_messages where user_id = p_user;
  delete from agent_sessions where user_id = p_user;
  delete from agent_todos where user_id = p_user;
  delete from agent_notes where user_id = p_user;
  delete from agent_reminders where user_id = p_user;
  delete from agent_jobs where user_id = p_user;
  delete from agent_facts where user_id = p_user;
  delete from agent_profile where user_id = p_user;
  delete from agent_summaries where user_id = p_user;
  delete from agent_usage where user_id = p_user;
  delete from agent_audit where user_id = p_user;
  delete from agent_kv where key like 'u/' || p_user || '/%';
  delete from agent_accounts where user_id = p_user;
end $$;

-- Once a day (cloud/vercel.json): rows nobody needs any more.
create or replace function public.agent_daily_cleanup()
returns void language sql set search_path = public as $$
  delete from agent_rates where until < now() - interval '1 day';
  delete from agent_kv where updated_at < now() - interval '2 days' and key ~ '^(u/[^/]+/)?(rate|act|actpc|fail|pin|popup|pcpend|pair):';
  delete from agent_kv where updated_at < now() - interval '32 days' and key like 'signedout:%';
  delete from agent_jobs where created_at < now() - interval '30 days';
  delete from agent_usage where day < current_date - 400;
  delete from agent_audit where at < now() - interval '400 days';
$$;

-- One account must not be able to fill the database. The single-user version ('owner') has no such limit.
create or replace function public.agent_row_cap() returns trigger language plpgsql set search_path = public as $$
declare n bigint; cap bigint := tg_argv[0]::bigint;
begin
  if new.user_id = 'owner' then return new; end if;
  execute format('select count(*) from (select 1 from public.%I where user_id = $1 limit %s) x', tg_table_name, cap) into n using new.user_id;
  if n >= cap then raise exception 'storage limit reached' using errcode = 'P0001', hint = 'row_cap'; end if;
  return new;
end $$;
do $$
declare t text;
begin
  foreach t in array array['agent_todos','agent_notes','agent_reminders','agent_facts'] loop
    execute format('drop trigger if exists row_cap on public.%I', t);
    execute format('create trigger row_cap before insert on public.%I for each row execute function public.agent_row_cap(5000)', t);
  end loop;
end $$;

-- Only the server (service key) may use any of this. Supabase would otherwise offer functions to everyone.
alter table public.agent_accounts enable row level security;
alter table public.agent_devices enable row level security;
alter table public.agent_usage enable row level security;
alter table public.agent_rates enable row level security;
alter table public.agent_audit enable row level security;
revoke all on function public.agent_take_quota(text, date, text, bigint, bigint), public.agent_hit_rate(text, integer, integer),
  public.agent_delete_user(text), public.agent_daily_cleanup(), public.agent_claim_reminders(integer) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on function public.agent_take_quota(text, date, text, bigint, bigint), public.agent_hit_rate(text, integer, integer),
      public.agent_delete_user(text), public.agent_daily_cleanup(), public.agent_claim_reminders(integer) from anon, authenticated;
    grant execute on function public.agent_take_quota(text, date, text, bigint, bigint), public.agent_hit_rate(text, integer, integer),
      public.agent_delete_user(text), public.agent_daily_cleanup(), public.agent_claim_reminders(integer) to service_role;
  end if;
end $$;

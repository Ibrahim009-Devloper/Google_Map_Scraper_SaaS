-- ============================================================================
-- LeadPulse Supabase schema — run once in Supabase SQL Editor.
-- Render has no persistent disk, so these tables are the runtime source of
-- truth for users, jobs, leads, quota and diagnostics.
-- ============================================================================

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------------------
-- Application users. Column names/types match backend/user_store.py exactly.
-- `id` is TEXT because the local mirror also stores legacy ids such as
-- `legacy_<id>` and `legacy_json_<hash>`.
-- ---------------------------------------------------------------------------
create table if not exists public.app_users (
    id text primary key,
    name text,
    email text not null unique,
    password_hash text not null,
    approved boolean not null default false,
    daily_limit integer not null default 200,
    approval_requested boolean not null default false,
    created_at timestamptz,
    updated_at timestamptz,
    last_login_at timestamptz
);

-- Safe upgrades for installations that already had an older app_users table.
alter table public.app_users add column if not exists name text;
alter table public.app_users add column if not exists password_hash text;
alter table public.app_users add column if not exists approved boolean not null default false;
alter table public.app_users add column if not exists daily_limit integer not null default 200;
alter table public.app_users add column if not exists approval_requested boolean not null default false;
alter table public.app_users add column if not exists created_at timestamptz;
alter table public.app_users add column if not exists updated_at timestamptz;
alter table public.app_users add column if not exists last_login_at timestamptz;

create index if not exists idx_app_users_email on public.app_users (lower(email));
create index if not exists idx_app_users_approved on public.app_users (approved);

-- ---------------------------------------------------------------------------
-- Scraping jobs (live state, restored by the guest feed after restarts)
-- ---------------------------------------------------------------------------
create table if not exists public.app_jobs (
    job_id text primary key,
    session_owner text,
    is_authenticated boolean not null default false,
    user_email text,
    prompt text not null,
    status text not null default 'running',
    target_leads integer not null default 0,
    leads_scraped integer not null default 0,
    scrape_website boolean not null default false,
    audit_seo boolean not null default false,
    current_area text,
    error_message text,
    duration_seconds double precision not null default 0,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.app_jobs add column if not exists session_owner text;
alter table public.app_jobs add column if not exists is_authenticated boolean not null default false;
alter table public.app_jobs add column if not exists user_email text;
alter table public.app_jobs add column if not exists scrape_website boolean not null default false;
alter table public.app_jobs add column if not exists audit_seo boolean not null default false;
alter table public.app_jobs add column if not exists current_area text;
alter table public.app_jobs add column if not exists error_message text;
alter table public.app_jobs add column if not exists duration_seconds double precision not null default 0;
alter table public.app_jobs add column if not exists started_at timestamptz;
alter table public.app_jobs add column if not exists completed_at timestamptz;
alter table public.app_jobs add column if not exists updated_at timestamptz not null default now();

create index if not exists idx_app_jobs_user on public.app_jobs (user_email);
create index if not exists idx_app_jobs_created on public.app_jobs (created_at desc);
create index if not exists idx_app_jobs_session_owner on public.app_jobs (session_owner);
create index if not exists idx_app_jobs_status_created on public.app_jobs (status, created_at desc);

-- ---------------------------------------------------------------------------
-- Harvested leads
-- ---------------------------------------------------------------------------
create table if not exists public.app_leads (
    id bigserial primary key,
    job_id text not null,
    user_email text,
    place_id text not null,
    name text,
    phone text,
    website_url text,
    emails jsonb not null default '[]'::jsonb,
    social_links jsonb not null default '{}'::jsonb,
    address text,
    rating numeric,
    lead_json jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    unique (job_id, place_id)
);

create index if not exists idx_app_leads_job on public.app_leads (job_id);
create index if not exists idx_app_leads_user on public.app_leads (user_email);

-- ---------------------------------------------------------------------------
-- Per-job scraper logs
-- ---------------------------------------------------------------------------
create table if not exists public.job_logs (
    id bigserial primary key,
    job_id text not null,
    timestamp timestamptz not null default now(),
    level text not null default 'INFO',
    message text not null
);

create index if not exists idx_job_logs_job_id on public.job_logs (job_id, id);

-- ---------------------------------------------------------------------------
-- Platform-wide diagnostics exposed in /admin
-- ---------------------------------------------------------------------------
create table if not exists public.system_logs (
    id bigserial primary key,
    timestamp timestamptz not null default now(),
    level text not null default 'INFO',
    source text not null default 'backend',
    message text not null,
    job_id text,
    metadata jsonb not null default '{}'::jsonb
);

create index if not exists idx_system_logs_time on public.system_logs (id desc);
create index if not exists idx_system_logs_level on public.system_logs (level, id desc);
create index if not exists idx_system_logs_job on public.system_logs (job_id);

-- ---------------------------------------------------------------------------
-- Guest quota (survives Render restarts)
-- ---------------------------------------------------------------------------
create table if not exists public.anonymous_quotas (
    identifier text primary key,
    total_leads_scraped integer not null default 0,
    jobs_count integer not null default 0,
    updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- RLS: only the backend service_role key may read/write these tables.
-- ---------------------------------------------------------------------------
alter table public.app_users enable row level security;
alter table public.app_jobs enable row level security;
alter table public.app_leads enable row level security;
alter table public.job_logs enable row level security;
alter table public.system_logs enable row level security;
alter table public.anonymous_quotas enable row level security;

revoke all on public.app_users from anon, authenticated;
revoke all on public.app_jobs from anon, authenticated;
revoke all on public.app_leads from anon, authenticated;
revoke all on public.job_logs from anon, authenticated;
revoke all on public.system_logs from anon, authenticated;
revoke all on public.anonymous_quotas from anon, authenticated;

grant all on public.app_users to service_role;
grant all on public.app_jobs to service_role;
grant all on public.app_leads to service_role;
grant all on public.job_logs to service_role;
grant all on public.system_logs to service_role;
grant all on public.anonymous_quotas to service_role;

grant usage, select on all sequences in schema public to service_role;

-- Clear PostgREST's cached schema so PGRST205 disappears immediately.
notify pgrst, 'reload schema';

-- ============================================================================
-- Migration for existing Supabase projects.
-- Run once in Supabase SQL Editor. `backend/supabase_app_schema.sql` is the
-- complete canonical schema; this file only adds the live-runtime pieces.
-- ============================================================================

create extension if not exists "pgcrypto";

-- Live job state needed by the guest feed, SSE restore and admin diagnostics.
alter table public.app_jobs add column if not exists session_owner text;
alter table public.app_jobs add column if not exists is_authenticated boolean not null default false;
alter table public.app_jobs add column if not exists audit_seo boolean not null default false;
alter table public.app_jobs add column if not exists duration_seconds double precision not null default 0;
alter table public.app_jobs add column if not exists started_at timestamptz;
alter table public.app_jobs add column if not exists completed_at timestamptz;

create index if not exists idx_app_jobs_session_owner on public.app_jobs (session_owner);
create index if not exists idx_app_jobs_status_created on public.app_jobs (status, created_at desc);

-- Per-job scraper diagnostics.
create table if not exists public.job_logs (
    id bigserial primary key,
    job_id text not null,
    timestamp timestamptz not null default now(),
    level text not null default 'INFO',
    message text not null
);

create index if not exists idx_job_logs_job_id on public.job_logs (job_id, id);

-- Platform-wide diagnostics / admin log console.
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

-- Guest quota, persisted in the cloud so it survives redeploys.
create table if not exists public.anonymous_quotas (
    identifier text primary key,
    total_leads_scraped integer not null default 0,
    jobs_count integer not null default 0,
    updated_at timestamptz not null default now()
);

-- No public policies: only the service_role key (backend) may read/write.
alter table public.job_logs enable row level security;
alter table public.system_logs enable row level security;
alter table public.anonymous_quotas enable row level security;

revoke all on public.job_logs from anon, authenticated;
revoke all on public.system_logs from anon, authenticated;
revoke all on public.anonymous_quotas from anon, authenticated;

grant all on public.job_logs to service_role;
grant all on public.system_logs to service_role;
grant all on public.anonymous_quotas to service_role;

grant usage, select on sequence public.job_logs_id_seq to service_role;
grant usage, select on sequence public.system_logs_id_seq to service_role;

-- Clear PostgREST's cached schema so PGRST205 disappears immediately.
notify pgrst, 'reload schema';

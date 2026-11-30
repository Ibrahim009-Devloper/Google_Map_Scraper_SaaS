-- ============================================================================
-- LeadPulse application tables
-- Run this in Supabase SQL Editor once for every project.
-- These tables are accessed only by the backend with the service_role key.
-- ============================================================================

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------------------
-- Application users (email + password hash, approval, daily limit)
-- ---------------------------------------------------------------------------
create table if not exists public.app_users (
    id uuid primary key default gen_random_uuid(),
    name text,
    email text not null unique,
    password_hash text not null,
    approved boolean not null default false,
    daily_limit integer not null default 200,
    approval_requested boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    last_login_at timestamptz
);

create index if not exists idx_app_users_email on public.app_users (email);
create index if not exists idx_app_users_approved on public.app_users (approved);

-- RLS on, no public policies: only the service_role key (backend) can read/write.
alter table public.app_users enable row level security;

-- ---------------------------------------------------------------------------
-- Scraping jobs
-- ---------------------------------------------------------------------------
create table if not exists public.app_jobs (
    job_id text primary key,
    user_email text,
    prompt text not null,
    status text not null default 'running',
    target_leads integer not null default 0,
    leads_scraped integer not null default 0,
    scrape_website boolean not null default false,
    current_area text,
    error_message text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_app_jobs_user on public.app_jobs (user_email);
create index if not exists idx_app_jobs_created on public.app_jobs (created_at desc);

alter table public.app_jobs enable row level security;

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

alter table public.app_leads enable row level security;

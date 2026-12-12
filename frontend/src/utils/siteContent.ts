/**
 * Admin-editable public copy.
 *
 * The admin console (frontend/admin.html) writes these values through
 * `PUT /api/admin/site-content` and every public page reads them from
 * `GET /api/site-content`. Each page keeps its original hard-coded string as
 * the default, so a failed request (offline build, static host) renders exactly
 * the same page as before this loader existed.
 *
 * Additive only: no other API helper is changed.
 */

export type SiteContent = Record<string, string | boolean>;

const CACHE_KEY = 'leadpulse_site_content_v1';
const EMPTY: SiteContent = {};

let cached: SiteContent | null = null;
let inflight: Promise<SiteContent> | null = null;

function backendBase(): string {
  const fromBuild = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE;
  const fromRuntime =
    typeof window !== 'undefined'
      ? (window as unknown as { LEADPULSE_API_BASE?: string }).LEADPULSE_API_BASE
      : undefined;
  let raw = (fromRuntime || fromBuild || '').trim();
  if (!raw && typeof window !== 'undefined') {
    const host = window.location.hostname.toLowerCase();
    if (
      host === 'leadpulse.devs.li' ||
      host === 'www.leadpulse.devs.li' ||
      host === 'leadpluseharvesterpro.devs.li' ||
      host.endsWith('.pages.dev')
    ) {
      raw = 'https://api.leadpluseharvesterpro.devs.li';
    }
  }
  return raw.replace(/\/+$/, '');
}

function siteContentUrl(): string {
  const base = backendBase();
  return base ? `${base}/api/site-content` : '/api/site-content';
}

/** Last good payload, so the first paint is instant on repeat visits. */
function readCache(): SiteContent {
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (!raw) return EMPTY;
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as SiteContent) : EMPTY;
  } catch {
    return EMPTY;
  }
}

function writeCache(content: SiteContent): void {
  try {
    window.localStorage.setItem(CACHE_KEY, JSON.stringify(content));
  } catch {
    // storage full / private mode — the in-memory cache still works
  }
}

/** Synchronous best-effort copy: memory cache, then localStorage, else {}. */
export function getCachedSiteContent(): SiteContent {
  if (cached) return cached;
  cached = readCache();
  return cached;
}

/** Fetches the admin-edited copy once per page load (shared promise). */
export function loadSiteContent(): Promise<SiteContent> {
  if (inflight) return inflight;
  inflight = fetch(siteContentUrl(), { headers: { Accept: 'application/json' } })
    .then(async (res) => {
      if (!res.ok) throw new Error(`site content HTTP ${res.status}`);
      const text = await res.text();
      const parsed = text.trim() ? JSON.parse(text) : {};
      if (!parsed || typeof parsed !== 'object') return {};
      cached = parsed as SiteContent;
      writeCache(cached);
      return cached;
    })
    .catch(() => getCachedSiteContent())
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Clears the memoised promise so a page can force a refresh after an edit. */
export function resetSiteContent(): void {
  cached = null;
  inflight = null;
}

/** A section is on unless the admin explicitly turned it off. */
export function showSection(content: SiteContent, key: string, fallback = true): boolean {
  const value = content[key];
  return typeof value === 'boolean' ? value : fallback;
}

/** Props every public page receives so it can render admin-edited copy. */
export interface SiteContentProps {
  siteContent: SiteContent;
}

/** Plain-text getter with the page's own hard-coded string as the default. */
export function copy(content: SiteContent, key: string, fallback: string): string {
  const value = content[key];
  return typeof value === 'string' && value.trim() ? value : fallback;
}

/** Image URL getter that resolves /api/assets/... against the live API host. */
export function copyImage(content: SiteContent, key: string, fallback: string): string {
  const raw = content[key];
  if (typeof raw !== 'string' || !raw.trim()) return fallback;
  const trimmed = raw.trim();
  if (/^https?:\/\//i.test(trimmed) || trimmed.startsWith('data:image/')) {
    return trimmed;
  }
  if (trimmed.startsWith('/api/assets/')) {
    const base = backendBase();
    return base ? `${base}${trimmed}` : trimmed;
  }
  return trimmed;
}

/** Multi-line getter (one item per line) with a hard-coded array default. */
export function copyList(content: SiteContent, key: string, fallback: string[]): string[] {
  const value = content[key];
  if (typeof value !== 'string' || !value.trim()) return fallback;
  const lines = value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  return lines.length ? lines : fallback;
}

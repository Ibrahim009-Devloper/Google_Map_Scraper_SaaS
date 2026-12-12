import type {
  CheckStatus,
  CompetitorRow,
  LeadItem,
  LeadPriority,
  LocalSignal,
  PageRankMetrics,
  PageSpeedMetrics,
  SeoReportData,
  TechnicalCheck,
  WebsiteIntelData,
} from '../types';

const FP_STORAGE_KEY = 'leadpulse_device_fp';
const TOKEN_STORAGE_KEY = 'leadpulse_token';

export function getDeviceFingerprint(): string {
  try {
    let fp = localStorage.getItem(FP_STORAGE_KEY);
    if (!fp) {
      fp =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `fp_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem(FP_STORAGE_KEY, fp);
    }
    return fp;
  } catch {
    return 'fp_fallback_browser';
  }
}

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

/**
 * Backend origin. Empty string means "same origin", which is the case when the
 * FastAPI process serves the built React bundle itself. When the frontend is
 * hosted separately (Cloudflare Pages, Netlify, ...) the build must set
 * VITE_API_BASE (or window.LEADPULSE_API_BASE via frontend/config.js),
 * otherwise every /api/* call hits the static host and nothing works.
 */
export function getApiBase(): string {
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
      raw = 'https://leadpulse-api.devs.li';
    }
  }
  return raw.replace(/\/+$/, '');
}

/** Resolve an API path against the configured backend origin. */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  const base = getApiBase();
  if (!base) return path;
  return `${base}${path.startsWith('/') ? path : `/${path}`}`;
}

/**
 * Parse a JSON response without throwing "Unexpected end of JSON input".
 * An empty or non-JSON body (static-host 404 page, proxy error, cold start)
 * becomes a readable error instead of a cryptic JSON parser message.
 */
export async function readJson<T = any>(res: Response, fallbackMessage = 'Request failed'): Promise<T> {
  const text = await res.text();
  if (!text.trim()) {
    throw new Error(
      res.status === 204
        ? 'The backend returned an empty response.'
        : `${fallbackMessage} (empty response, HTTP ${res.status}). Is the API reachable?`
    );
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    const isHtml = /^\s*<(!doctype|html)/i.test(text);
    throw new Error(
      isHtml
        ? `${fallbackMessage}: the server answered with an HTML page instead of JSON (HTTP ${res.status}). The frontend is probably pointed at the static host, not the FastAPI backend.`
        : `${fallbackMessage}: invalid JSON from server (HTTP ${res.status}).`
    );
  }
}

/**
 * FastAPI error bodies are inconsistent: `detail` is a plain string for 401/404
 * but an object ({status, code, message}) for the quota/approval gates. Turn
 * either shape into a message a user can read instead of "[object Object]".
 */
export function extractApiError(payload: unknown, fallback = 'Request failed'): string {
  if (!payload || typeof payload !== 'object') {
    return typeof payload === 'string' && payload.trim() ? payload : fallback;
  }
  const body = payload as Record<string, any>;
  const detail = body.detail ?? body.error ?? body.message;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0];
    if (typeof first === 'string') return first;
    if (first && typeof first === 'object' && typeof first.msg === 'string') return first.msg;
  }
  if (detail && typeof detail === 'object') {
    const inner = detail.message ?? detail.msg ?? detail.error;
    if (typeof inner === 'string' && inner.trim()) return inner;
  }
  if (typeof body.message === 'string' && body.message.trim()) return body.message;
  return fallback;
}

export async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers || {});
  headers.set('X-Device-Fingerprint', getDeviceFingerprint());

  const token = getAuthToken();
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  return fetch(apiUrl(path), {
    ...options,
    headers,
  });
}

const TILE_COLORS = [
  'bg-accent-blue-bg text-accent-blue',
  'bg-accent-amber-bg text-accent-amber',
  'bg-accent-green-bg text-accent-green',
  'bg-accent-red-bg text-accent-red',
  'bg-neutral-100 text-ink',
];

function getInitials(name: string): string {
  const words = (name || 'LP').trim().split(/\s+/);
  if (words.length >= 2) {
    return `${words[0][0] || ''}${words[1][0] || ''}`.toUpperCase();
  }
  return (name || 'LP').slice(0, 2).toUpperCase();
}

function mapPriorityLabel(raw?: string | null): LeadPriority {
  const p = (raw || '').toLowerCase();
  if (p.includes('critical')) return 'Critical';
  if (p.includes('high')) return 'High Priority';
  if (p.includes('medium')) return 'Medium';
  return 'Low';
}

function mapAuditStatus(raw?: string | null): CheckStatus {
  const s = (raw || '').toLowerCase();
  if (s === 'pass') return 'Pass';
  if (s === 'warning') return 'Warning';
  return 'Fail';
}

function computeGrade(score: number | null | undefined): string {
  if (score === null || score === undefined) return 'N/A';
  if (score >= 90) return 'A';
  if (score >= 80) return 'B';
  if (score >= 65) return 'C';
  if (score >= 50) return 'D';
  return 'F';
}

const TECHNICAL_CHECK_META: Record<string, string> = {
  final_url_status: 'Final URL & HTTP Status',
  ssl_redirect: 'SSL & HTTPS Redirect',
  server_response_ttfb: 'Server Response (TTFB)',
  meta_robots: 'Indexability (Meta Robots)',
  canonical_tag: 'Canonical Tag',
  robots_sitemap: 'Robots.txt & XML Sitemap',
  title_tag: 'Title Tag',
  meta_description: 'Meta Description',
  h1_status: 'Primary H1 Tag',
  heading_hierarchy: 'Heading Hierarchy (H1/H2)',
  word_count: 'Homepage Word Count',
  content_bloat: 'Content Bloat / HTML Ratio',
  image_alt: 'Image Alt Attributes',
  social_og_tags: 'OpenGraph & Social Tags',
  mobile_friendly: 'Mobile Viewport Meta',
};

const LOCAL_SIGNAL_META: Record<string, string> = {
  local_keywords: 'Local City + Service Keywords',
  schema_markup: 'LocalBusiness Schema (JSON-LD)',
  nap_consistency: 'NAP Consistency (Phone & Address)',
  maps_embed: 'Google Maps Embed',
  gbp_category_alignment: 'GBP Category Alignment',
  ads_and_tracking: 'Analytics & Tracking Pixels',
  inner_pages: 'Inner Service & Contact Pages',
};

export function mapBackendSeoReportToUi(
  raw: Record<string, any>,
  meta?: {
    id?: string;
    businessName?: string;
    location?: string;
    phone?: string;
    rating?: string | number | null;
    reviewsCount?: number | null;
    depthMode?: 'quick' | 'deep';
    aiReport?: Record<string, any> | null;
    competitors?: CompetitorRow[];
  }
): SeoReportData {
  const issues = (raw?.issues || {}) as Record<string, any>;

  const technicalChecks: TechnicalCheck[] = [];
  for (const [key, label] of Object.entries(TECHNICAL_CHECK_META)) {
    const iss = issues[key];
    if (!iss) continue;
    technicalChecks.push({
      name: label,
      status: mapAuditStatus(iss.audit_status),
      suggestion: iss.recommended_fix || iss.evidence || iss.xlsx_summary || 'Verified.',
    });
  }

  const localSignals: LocalSignal[] = [];
  for (const [key, label] of Object.entries(LOCAL_SIGNAL_META)) {
    const iss = issues[key];
    if (!iss) continue;
    localSignals.push({
      name: label,
      status: mapAuditStatus(iss.audit_status),
    });
  }

  let pageSpeed: PageSpeedMetrics | undefined;
  if (raw?.pagespeed_data && typeof raw.pagespeed_data === 'object') {
    const ps = raw.pagespeed_data;
    if (ps.mobile_score != null || ps.desktop_score != null) {
      pageSpeed = {
        mobile: Number(ps.mobile_score ?? 0),
        desktop: Number(ps.desktop_score ?? 0),
        lcp: ps.lcp_seconds != null ? `${ps.lcp_seconds}s` : 'N/A',
        cls: ps.cls_value != null ? String(ps.cls_value) : 'N/A',
        inp: ps.inp_ms != null ? `${ps.inp_ms}ms` : 'N/A',
        fcp: ps.fcp_seconds != null ? `${ps.fcp_seconds}s` : 'N/A',
        source: ps.status || 'Google PageSpeed Insights',
      };
    }
  }

  let pageRank: PageRankMetrics | undefined;
  if (raw?.open_pagerank_data && typeof raw.open_pagerank_data === 'object') {
    const opr = raw.open_pagerank_data;
    if (opr.page_rank_decimal != null || opr.status === 'Completed') {
      pageRank = {
        score: opr.page_rank_decimal != null ? `${opr.page_rank_decimal}/10` : 'N/A',
        globalRank: opr.rank ? `#${opr.rank}` : 'N/A',
        source: opr.status || 'Open PageRank',
      };
    }
  }

  const score: number | null =
    typeof raw?.seo_health_score === 'number' ? raw.seo_health_score : null;
  const opp: number | null =
    typeof raw?.opportunity_score === 'number'
      ? raw.opportunity_score
      : score !== null
      ? Math.max(0, 100 - score)
      : null;

  const humanizeCheckKey = (rawKey: string): string =>
    rawKey
      .replace(/_/g, ' ')
      .replace(/\bseo\b/gi, 'SEO')
      .replace(/\bcta\b/gi, 'button')
      .replace(/\bh1\b/gi, 'H1')
      .replace(/\b\w/g, (ch) => ch.toUpperCase());

  const rawQueue = Array.isArray(raw?.work_queue) ? raw.work_queue : [];
  const workQueue = rawQueue
    .filter((item: any) => item && typeof item === 'object')
    .map((item: any) => {
      const sevRaw = String(item.severity || 'Info').toLowerCase();
      const severity: 'Critical' | 'Warning' | 'Info' =
        sevRaw === 'critical' ? 'Critical' : sevRaw === 'warning' ? 'Warning' : 'Info';
      const rawTitle = String(item.title || '').trim();
      const cleanTitle =
        rawTitle && !/^[a-z0-9]+(?:_[a-z0-9]+)+$/.test(rawTitle)
          ? rawTitle
          : humanizeCheckKey(String(rawTitle || item.check_key || 'Website Check'));
      return {
        checkKey: String(item.check_key || ''),
        title: cleanTitle,
        severity,
        status: String(item.status || severity),
        affectedCount: Number(item.affected_count || 1),
        affectedUrls: Array.isArray(item.affected_urls) ? item.affected_urls.map(String) : [],
        evidence: String(item.evidence || ''),
        howToFix: String(item.how_to_fix || ''),
      };
    });

  const aiRep = meta?.aiReport;

  return {
    id: meta?.id || `seo_${Date.now()}`,
    businessName: meta?.businessName || raw?.business_name || raw?.url || 'Target Website',
    priority: mapPriorityLabel(raw?.lead_pitch_priority),
    seoHealthScore: score,
    opportunityScore: opp,
    grade: computeGrade(score),
    httpTtfb:
      raw?.ttfb_seconds != null
        ? `${raw.http_status_summary || '200 OK'} · ${raw.ttfb_seconds}s`
        : raw?.server_response_ttfb || 'Checked',
    wordCount: Number(raw?.word_count || 0),
    targetUrl: raw?.url || '',
    finalUrl: raw?.final_url || raw?.url || '',
    pageTitle: raw?.extracted_title || 'No <title> detected',
    h1: raw?.extracted_h1 || 'No <h1> detected',
    location: meta?.location || '',
    phone: meta?.phone || '',
    rating: meta?.rating != null ? String(meta.rating) : '—',
    reviewsCount: Number(meta?.reviewsCount || 0),
    icebreakerHook: raw?.icebreaker_hook || '',
    executiveSummary: aiRep?.executive_summary || undefined,
    technicalChecks,
    localSignals,
    competitors: meta?.competitors || [],
    pageSpeed,
    pageRank,
    pagesCrawled: typeof raw?.pages_crawled === 'number' ? raw.pages_crawled : undefined,
    deepCrawlCompleted: Boolean(raw?.deep_crawl_completed),
    isJsRendered: Boolean(raw?.is_js_rendered),
    workQueue,
    createdAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    depthMode: meta?.depthMode || 'quick',
    rawSeoReport: raw && typeof raw === 'object' ? raw : undefined,
  };
}

export function mapBackendLeadToUi(raw: Record<string, any>, idx: number): LeadItem {
  const name = raw?.name || 'Unknown Business';
  const websiteStatus = raw?.website_status || 'No Website';
  const websiteUrl = raw?.website_url || undefined;
  const isDeadSite = websiteStatus === 'Dead / Unreachable Website';
  const noWebsite =
    websiteStatus === 'No Website' ||
    websiteStatus === 'Social Link Only' ||
    (!isDeadSite && !websiteUrl);
  const websiteStatusLabel =
    websiteStatus === 'No Website'
      ? 'NO WEBSITE'
      : websiteStatus === 'Social Link Only'
      ? 'Social Only'
      : isDeadSite
      ? 'Unreachable Website'
      : 'Has Website';
  const emails = Array.isArray(raw?.emails) ? raw.emails : [];
  const primaryEmail = emails.length > 0 ? emails[0] : null;
  const seoRaw = raw?.seo_report && typeof raw.seo_report === 'object' ? raw.seo_report : null;

  const uiReport = seoRaw
    ? mapBackendSeoReportToUi(seoRaw, {
        id: raw?.place_id,
        businessName: name,
        location: raw?.neighborhood || raw?.address || '',
        phone: raw?.phone || '',
        rating: raw?.rating,
        reviewsCount: raw?.reviews_count,
      })
    : undefined;

  const score: number | null = uiReport ? uiReport.seoHealthScore : null;

  let websiteIntel: WebsiteIntelData | undefined;
  const wiRaw = raw?.website_intel && typeof raw.website_intel === 'object' ? raw.website_intel : null;
  if (wiRaw && (wiRaw.status === 'matched' || wiRaw.status === 'uncertain' || wiRaw.status === 'unknown')) {
    websiteIntel = {
      status: wiRaw.status,
      websiteType: String(wiRaw.website_type || wiRaw.status),
      confidence: Number(wiRaw.website_type_confidence ?? 0),
      platform: String(wiRaw.platform || 'Custom'),
      signals: (wiRaw.signals && typeof wiRaw.signals === 'object' ? wiRaw.signals : {}) as Record<string, any>,
      evidence: Array.isArray(wiRaw.evidence) ? wiRaw.evidence.map((e: unknown) => String(e)) : [],
      checkedAt: String(wiRaw.website_intel_checked_at || ''),
      isBonus: Boolean(wiRaw.is_bonus || wiRaw.status === 'uncertain' || wiRaw.status === 'unknown'),
    };
  }

  return {
    id: raw?.place_id || `lead_${idx}_${Date.now()}`,
    initials: getInitials(name),
    tileBg: TILE_COLORS[idx % TILE_COLORS.length],
    name,
    category: raw?.category || 'Local Business',
    rating: raw?.rating != null ? String(raw.rating) : '—',
    reviewsCount: Number(raw?.reviews_count || 0),
    area: raw?.neighborhood || raw?.address || 'Local Area',
    phone: raw?.phone || '—',
    noWebsite,
    websiteStatusLabel,
    websiteUrl,
    email: primaryEmail,
    hot: noWebsite || Boolean(primaryEmail && (raw?.rating ?? 0) >= 4.2),
    seoScore: score,
    priority: uiReport ? uiReport.priority : noWebsite ? 'Critical' : 'Medium',
    report: uiReport,
    websiteIntel,
  };
}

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

  return fetch(path, {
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

  const score = typeof raw?.seo_health_score === 'number' ? raw.seo_health_score : 0;
  const opp =
    typeof raw?.opportunity_score === 'number'
      ? raw.opportunity_score
      : Math.max(0, 100 - score);

  const aiRep = meta?.aiReport;

  return {
    id: meta?.id || `seo_${Date.now()}`,
    businessName: meta?.businessName || raw?.business_name || raw?.url || 'Target Website',
    priority: mapPriorityLabel(raw?.lead_pitch_priority),
    seoHealthScore: score,
    opportunityScore: opp,
    grade: computeGrade(raw?.seo_health_score),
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
    createdAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    depthMode: meta?.depthMode || 'quick',
  };
}

export function mapBackendLeadToUi(raw: Record<string, any>, idx: number): LeadItem {
  const name = raw?.name || 'Unknown Business';
  const websiteStatus = raw?.website_status || 'No Website';
  const websiteUrl = raw?.website_url || undefined;
  const noWebsite = websiteStatus !== 'Has Own Website' || !websiteUrl;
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

  const score =
    uiReport?.seoHealthScore ??
    (noWebsite ? 0 : 70);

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
    websiteUrl,
    email: primaryEmail,
    hot: noWebsite || Boolean(primaryEmail && (raw?.rating ?? 0) >= 4.2),
    seoScore: score,
    priority: uiReport ? uiReport.priority : noWebsite ? 'Critical' : 'Medium',
    report: uiReport,
  };
}

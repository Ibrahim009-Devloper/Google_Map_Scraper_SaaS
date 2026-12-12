import React, { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { WordmarkFooter } from '../components/WordmarkFooter';
import { PaymentRequestModal, type UpgradePlan } from '../components/PaymentRequestModal';
import { EXTRA_PREVIEW_LEADS, INITIAL_JOB } from '../data/defaultData';
import { AppRoute, LeadItem, ScrapeJobSummary, UserSession } from '../types';
import {
  apiFetch,
  apiUrl,
  extractApiError,
  getAuthToken,
  getDeviceFingerprint,
  mapBackendLeadToUi,
  readJson,
} from '../utils/api';
import { exportLeadsToCsv, exportLeadsToXlsx } from '../utils/exportUtils';

interface DashboardPageProps {
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
  session: UserSession | null;
  credits: number;
  notifications: { id: string; title: string; time: string; unread: boolean }[];
  onMarkNotificationsRead: () => void;
  onSignOut: () => void;
  currentJob: ScrapeJobSummary;
  jobHistory: ScrapeJobSummary[];
  isPreviewData: boolean;
  onSelectJob: (jobId: string) => void;
  onJobCreated: (job: ScrapeJobSummary, creditsCost: number) => void;
  onAppendLeads: (leads: LeadItem[], jobId?: string) => void;
  onReplaceLeads: (jobId: string, leads: LeadItem[]) => void;
  onRefreshQuota: () => void | Promise<void>;
  onHydrateJob: (jobId: string) => void | Promise<void>;
  /** Job currently streaming live leads, owned by App so the sidebar and stop button stay in sync. */
  activeJobId: string | null;
  onActiveJobChange: (jobId: string | null, prompt: string) => void;
  onOpenLeadSeo: (lead: LeadItem) => void;
  onUpgradePlan: (plan: 'Starter' | 'Pro' | 'Premium', bonusCredits: number) => void;
  onToast: (message: string) => void;
}

const SUGGESTIONS = [
  'Plumbers in East London — no website',
  'Dentists in Manchester with verified email',
  'Restaurants in London with online food delivery and no table booking',
  'Roofers in Birmingham with SEO audit',
];

function formatEvidenceForUser(raw: string): string {
  const s = String(raw || '').trim();
  if (!s) return '';

  // Strip "llm: " prefix cleanly
  if (/^llm:\s*/i.test(s)) {
    return s.replace(/^llm:\s*/i, '').trim();
  }
  // Translate "quote_cta: X" or 'quote(url): "X"' -> 'Website says: X'
  if (/^quote_cta:\s*/i.test(s)) {
    return `Website says: ${s.replace(/^quote_cta:\s*/i, '').trim()}`;
  }
  if (/^quote\([^)]*\):\s*/i.test(s)) {
    return `Website says: ${s.replace(/^quote\([^)]*\):\s*/i, '').trim()}`;
  }
  if (/^checked_url:\s*/i.test(s)) {
    return `Checked: ${s.replace(/^checked_url:\s*/i, '').trim()}`;
  }
  if (/^(?:chat_widget|chat):\s*/i.test(s)) {
    const val = s.replace(/^(?:chat_widget|chat):\s*/i, '').trim();
    return /whatsapp/i.test(val) ? 'Has WhatsApp chat' : 'Has live chat';
  }
  if (/^booking_cta:\s*/i.test(s)) {
    return `Booking button: ${s.replace(/^booking_cta:\s*/i, '').trim()}`;
  }
  if (/^order_cta:\s*/i.test(s)) {
    return `Order button: ${s.replace(/^order_cta:\s*/i, '').trim()}`;
  }
  if (/^delivery_partner:\s*/i.test(s)) {
    return `Delivery service: ${s.replace(/^delivery_partner:\s*/i, '').trim()}`;
  }
  if (/^pricing:\s*/i.test(s)) {
    return `Pricing page: ${s.replace(/^pricing:\s*/i, '').trim()}`;
  }
  if (/^cart:\s*/i.test(s)) {
    return `Online cart: ${s.replace(/^cart:\s*/i, '').trim()}`;
  }
  if (/^checkout:\s*/i.test(s)) {
    return `Online checkout: ${s.replace(/^checkout:\s*/i, '').trim()}`;
  }
  if (/^(?:careers|careers_url):\s*/i.test(s)) {
    return `Careers page: ${s.replace(/^(?:careers|careers_url):\s*/i, '').trim()}`;
  }
  if (/^form:\s*quote\/estimate$/i.test(s)) {
    return 'Has quote request form';
  }
  if (/^form:\s*/i.test(s)) {
    const fVal = s.replace(/^form:\s*/i, '').trim();
    return /quote|estimate/i.test(fVal) ? 'Has quote request form' : 'Has contact form';
  }
  if (/^email:\s*/i.test(s)) {
    return `Email on site: ${s.replace(/^email:\s*/i, '').trim()}`;
  }
  if (/^phone:\s*/i.test(s)) {
    return `Phone on site: ${s.replace(/^phone:\s*/i, '').trim()}`;
  }
  if (/^gliclass:\s*/i.test(s)) {
    const cleaned = s.replace(/^gliclass:\s*/i, '').replace(/\s*\([0-9.]+\)\s*$/, '').trim();
    return cleaned ? `Matched topic: ${cleaned}` : '';
  }
  // Fallback for any other snake_case: prefix
  const snakeMatch = s.match(/^([a-z0-9]+(?:_[a-z0-9]+)+):\s*(.+)$/i);
  if (snakeMatch) {
    const label = snakeMatch[1].replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
    return `${label}: ${snakeMatch[2].trim()}`;
  }
  return s;
}

interface StatRingProps {
  value: string;
  percent: number;
  label: string;
  note: string;
  from: string;
  to: string;
}

/**
 * One live circular stat: a loading-style ring whose border fills to `percent`,
 * with the number shown large in the middle.
 */
const StatRing: React.FC<StatRingProps> = ({ value, percent, label, note, from, to }) => {
  const gradientId = `stat-ring-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const clamped = Math.max(0, Math.min(100, percent));

  return (
    <article
      className="dv2-stat"
      role="img"
      aria-label={`${label}: ${value}. ${note}`}
    >
      <div className="dv2-ring-wrap">
        <svg viewBox="0 0 142 142" aria-hidden="true">
          <defs>
            <linearGradient id={gradientId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={from} />
              <stop offset="100%" stopColor={to} />
            </linearGradient>
          </defs>
          <circle className="dv2-ring-track" cx="71" cy="71" r="66" fill="none" strokeWidth="9" />
          <circle
            className="dv2-ring-progress"
            cx="71"
            cy="71"
            r="66"
            fill="none"
            stroke={`url(#${gradientId})`}
            strokeWidth="9"
            strokeLinecap="round"
            pathLength={100}
            style={{ strokeDashoffset: 100 - clamped }}
          />
        </svg>
        <div className="dv2-ring-value">
          <span>{value}</span>
        </div>
      </div>
      <h3 className="dv2-stat-title">{label}</h3>
      <p className="dv2-stat-sub">{note}</p>
    </article>
  );
};

export const DashboardPage: React.FC<DashboardPageProps> = ({
  onNavigate,
  session,
  credits,
  notifications,
  onMarkNotificationsRead,
  onSignOut,
  currentJob,
  jobHistory,
  isPreviewData,
  onSelectJob,
  onJobCreated,
  onAppendLeads,
  onReplaceLeads,
  onRefreshQuota,
  onHydrateJob,
  activeJobId: activeLiveJobId,
  onActiveJobChange,
  onOpenLeadSeo,
  onUpgradePlan,
  onToast,
}) => {
  const [promptInput, setPromptInput] = useState('');
  // How many leads the user wants per search (typed, 1-1000). The button sends
  // this value to the backend as target_leads — the backend API stays untouched.
  const [leadLimit, setLeadLimit] = useState('50');
  // The feed shows 7 leads at a time; each "Load more leads" click reveals 7 more.
  const [visibleLeadCount, setVisibleLeadCount] = useState(7);

  const [isScraping, setIsScraping] = useState(false);
  const [isStopping, setIsStopping] = useState(false);
  const [pendingStartPrompt, setPendingStartPrompt] = useState<string | null>(null);
  // The streaming job lives in App so every component sees the same live job.
  const activeJobId = activeLiveJobId;
  const [liveStatusText, setLiveStatusText] = useState<string | null>(null);
  const [planSteps, setPlanSteps] = useState<string[]>([]);
  const eventSourceRef = useRef<EventSource | null>(null);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [downloadingPdfId, setDownloadingPdfId] = useState<string | null>(null);
  const [scrapeError, setScrapeError] = useState<string | null>(null);

  const [filterMode, setFilterMode] = useState<'all' | 'matched' | 'bonus' | 'noweb' | 'email' | 'hot'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [checkoutPlan, setCheckoutPlan] = useState<UpgradePlan | null>(null);

  // Export dropdown in the leads feed — closes on outside click / Escape.
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!exportMenuOpen) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (!exportMenuRef.current?.contains(event.target as Node)) setExportMenuOpen(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setExportMenuOpen(false);
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [exportMenuOpen]);

  // Entrance choreography: first visit — black page, the prompt box rises in the
  // viewport centre, glides home, then the rest of the page fades in. Repeat visits
  // skip straight to the finished layout.
  const [entranceStage, setEntranceStage] = useState<'dark' | 'revealing' | 'done'>(() => {
    try {
      return sessionStorage.getItem('lp_dash_seen') ? 'done' : 'dark';
    } catch {
      return 'dark';
    }
  });
  const promptCardRef = useRef<HTMLDivElement | null>(null);
  const introPlayedRef = useRef(false);
  const [introOffset, setIntroOffset] = useState<{ dx: number; dy: number } | null>(null);
  const [introReady, setIntroReady] = useState(false);

  // Measure the card's natural slot before paint and remember how far the viewport
  // centre is, so the same element can start centred and glide into place (FLIP).
  useLayoutEffect(() => {
    if (entranceStage !== 'dark') return;
    const el = promptCardRef.current;
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (!el || reduce) return;
    window.scrollTo(0, 0);
    const rect = el.getBoundingClientRect();
    setIntroOffset({
      dx: Math.round(window.innerWidth / 2 - (rect.left + rect.width / 2)),
      dy: Math.round(window.innerHeight / 2 - (rect.top + rect.height / 2)),
    });
    const raf = window.requestAnimationFrame(() => setIntroReady(true));
    return () => window.cancelAnimationFrame(raf);
  }, [entranceStage]);

  useEffect(() => {
    if (entranceStage !== 'dark') return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setEntranceStage('done');
      return;
    }
    introPlayedRef.current = true;
    try {
      sessionStorage.setItem('lp_dash_seen', '1');
    } catch {
      // ignore
    }
    // 0-0.8s: box floats in at the centre · 0.8-2.0s: glides home ·
    // 1.95-2.7s: black veil fades · 2.75s: page is fully live.
    const t1 = window.setTimeout(() => setEntranceStage('revealing'), 800);
    const t2 = window.setTimeout(() => setEntranceStage('done'), 2750);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
    // Run once, keyed to the initial stage only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const introActive = entranceStage !== 'done';
  const cardIntroStyle: React.CSSProperties | undefined =
    introActive && introOffset
      ? {
          transform:
            entranceStage === 'dark'
              ? `translate(${introOffset.dx}px, ${introOffset.dy}px) scale(${introReady ? 1.06 : 0.92})`
              : 'translate(0px, 0px) scale(1)',
          opacity: entranceStage === 'dark' ? (introReady ? 1 : 0) : 1,
          transition:
            entranceStage === 'dark'
              ? 'transform 0.75s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.55s ease'
              : 'transform 1.2s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.5s ease',
          zIndex: 60,
          willChange: 'transform, opacity',
        }
      : undefined;

  const hasWebsiteIntel = useMemo(
    () => currentJob.leads.some((lead) => Boolean(lead.websiteIntel)),
    [currentJob.leads]
  );

  const hasSeoReports = useMemo(
    () => currentJob.leads.some((lead) => Boolean(lead.report)),
    [currentJob.leads]
  );

  useEffect(() => {
    if (!hasWebsiteIntel && (filterMode === 'matched' || filterMode === 'bonus')) {
      setFilterMode('all');
    }
  }, [hasWebsiteIntel, filterMode]);

  const intelCounts = useMemo(() => {
    let matched = 0;
    let bonus = 0;
    for (const lead of currentJob.leads) {
      if (lead.websiteIntel?.status === 'matched') matched += 1;
      else if (lead.websiteIntel?.status === 'uncertain' || lead.websiteIntel?.status === 'unknown') bonus += 1;
    }
    return { matched, bonus };
  }, [currentJob.leads]);

  // Counts shown on the feed filter pills.
  const leadFilterCounts = useMemo(() => {
    let noweb = 0;
    let email = 0;
    let hot = 0;
    for (const lead of currentJob.leads) {
      if (lead.noWebsite) noweb += 1;
      if (lead.email) email += 1;
      if (lead.hot) hot += 1;
    }
    return { all: currentJob.leads.length, noweb, email, hot };
  }, [currentJob.leads]);

  const filteredLeads = useMemo(() => {
    return currentJob.leads.filter((lead) => {
      if (filterMode === 'matched' && lead.websiteIntel?.status !== 'matched') return false;
      if (
        filterMode === 'bonus' &&
        lead.websiteIntel?.status !== 'uncertain' &&
        lead.websiteIntel?.status !== 'unknown'
      ) {
        return false;
      }
      if (filterMode === 'noweb' && !lead.noWebsite) return false;
      if (filterMode === 'email' && !lead.email) return false;
      if (filterMode === 'hot' && !lead.hot) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const intelText = lead.websiteIntel
          ? `${lead.websiteIntel.platform} ${lead.websiteIntel.websiteType} ${lead.websiteIntel.evidence.join(' ')}`
          : '';
        const haystack = `${lead.name} ${lead.area} ${lead.category} ${lead.email || ''} ${intelText}`.toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [currentJob.leads, filterMode, searchQuery]);

  // Only the first 7 matching leads are rendered until "Load more leads" is clicked.
  const visibleLeads = useMemo(
    () => filteredLeads.slice(0, visibleLeadCount),
    [filteredLeads, visibleLeadCount]
  );

  // Start every new job / filter at 7 visible leads again.
  useEffect(() => {
    setVisibleLeadCount(7);
  }, [currentJob.id, filterMode, searchQuery]);

  // Demo/preview data has extra sample leads that only appear after "Load more".
  const hasMorePreviewLeads = useMemo(() => {
    if (!isPreviewData) return false;
    const existingIds = new Set(currentJob.leads.map((l) => l.id));
    return EXTRA_PREVIEW_LEADS.some((l) => !existingIds.has(l.id));
  }, [isPreviewData, currentJob.leads]);

  const realJobHistory = useMemo(
    () => jobHistory.filter((j) => j.id !== INITIAL_JOB.id && j.id !== 'ready_empty'),
    [jobHistory]
  );

  const panelDateLabel = useMemo(() => {
    const raw = currentJob.createdAt;
    if (!raw) return '—';
    const date = new Date(raw);
    if (Number.isNaN(date.getTime())) return raw;
    return date.toLocaleDateString('en-GB', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    });
  }, [currentJob.createdAt]);

  const isResettingOverview = pendingStartPrompt !== null;
  const overviewLocationLabel = isResettingOverview
    ? pendingStartPrompt
    : currentJob.locationLabel;

  const displayedTotalLeads = isResettingOverview
    ? 0
    : currentJob.leads.length > 0
    ? currentJob.leads.length
    : currentJob.totalLeads;
  const displayedNoWebCount = isResettingOverview
    ? 0
    : currentJob.leads.length > 0
    ? currentJob.leads.filter((l) => l.noWebsite).length
    : currentJob.noWebsiteCount;
  const displayedEmailCount = isResettingOverview
    ? 0
    : currentJob.leads.length > 0
    ? currentJob.leads.filter((l) => Boolean(l.email)).length
    : currentJob.emailsFoundCount;
  const noWebPercent =
    displayedTotalLeads > 0
      ? Math.min(100, Math.round((displayedNoWebCount / displayedTotalLeads) * 100))
      : 0;
  const emailPercent =
    displayedTotalLeads > 0
      ? Math.min(100, Math.round((displayedEmailCount / displayedTotalLeads) * 100))
      : 0;
  const displayedReachableCount = isResettingOverview
    ? 0
    : currentJob.leads.length > 0
    ? currentJob.leads.filter(
        (l) => !l.noWebsite && l.websiteStatusLabel !== 'Unreachable Website'
      ).length
    : Math.max(0, displayedTotalLeads - displayedNoWebCount);
  const hasWebsitePercent =
    displayedTotalLeads > 0
      ? Math.min(100, Math.round((displayedReachableCount / displayedTotalLeads) * 100))
      : 0;

  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
    };
  }, []);

  const handleStopScraping = async () => {
    if (!activeJobId || isStopping) return;
    setIsStopping(true);
    setLiveStatusText('Stopping scrape job...');
    try {
      const res = await apiFetch(`/api/scrape/stop/${activeJobId}`, { method: 'POST' });
      if (res.ok) {
        if (eventSourceRef.current) {
          eventSourceRef.current.close();
          eventSourceRef.current = null;
        }
        setIsScraping(false);
        onActiveJobChange(null, promptInput);
        setLiveStatusText(null);
        onToast('Scraper stopped. Saved leads preserved.');
      } else {
        onToast('Stopping scrape job...');
      }
    } catch {
      onToast('Stopping scrape job...');
    } finally {
      setIsStopping(false);
      void onRefreshQuota();
    }
  };

  const handleStartScraping = async () => {
    const query = promptInput.trim();
    if (!query) {
      setScrapeError('Please enter a search prompt first.');
      onToast('Please enter a search prompt first.');
      return;
    }

    const parsedLeadLimit = Number(leadLimit);
    if (!leadLimit.trim() || !Number.isFinite(parsedLeadLimit) || parsedLeadLimit < 1 || parsedLeadLimit > 1000) {
      setScrapeError('Lead limit must be between 1 and 1000.');
      onToast('Lead limit must be between 1 and 1000.');
      return;
    }

    // The lead-count field is the source of truth: scrape exactly this many leads.
    const payloadTargetLeads = Math.floor(parsedLeadLimit);

    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }

    setScrapeError(null);
    setPlanSteps([]);
    setPendingStartPrompt(query);
    setFilterMode('all');
    setSearchQuery('');
    setIsScraping(true);
    setLiveStatusText('Initializing scraper pipeline...');

    try {
      const res = await apiFetch('/api/scrape/start', {
        method: 'POST',
        body: JSON.stringify({
          prompt: query,
          ...(payloadTargetLeads !== undefined ? { target_leads: payloadTargetLeads } : {}),
        }),
      });

      const data = await readJson<Record<string, any>>(res, 'Failed to start scrape');
      if (!res.ok) {
        throw new Error(extractApiError(data, 'Failed to start scrape'));
      }

      const jobId = data.job_id as string;
      if (Array.isArray(data.plan_steps) && data.plan_steps.length > 0) {
        setPlanSteps(data.plan_steps.map((s: unknown) => String(s)));
      }
      onActiveJobChange(jobId, query);

      const initialLiveJob: ScrapeJobSummary = {
        id: jobId,
        prompt: query,
        locationLabel: query,
        totalLeads: 0,
        noWebsiteCount: 0,
        emailsFoundCount: 0,
        accuracyPercent: 95,
        createdAt: 'Just now',
        leads: [],
      };
      onJobCreated(initialLiveJob, 0);
      setPendingStartPrompt(null);

      const fp = encodeURIComponent(getDeviceFingerprint());
      const tok = getAuthToken();
      // EventSource cannot send an Authorization header, so the token rides in the
      // query string; the URL still has to be absolute when the API lives on another host.
      const streamUrl = apiUrl(
        `/api/scrape/stream/${encodeURIComponent(jobId)}?fp=${fp}${tok ? `&token=${encodeURIComponent(tok)}` : ''}`
      );
      const es = new EventSource(streamUrl);
      eventSourceRef.current = es;
      let leadIndexCounter = 0;

      es.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.current_area) {
            setLiveStatusText(msg.current_area);
          }
          const hasFinalLeads = msg.done && Array.isArray(msg.final_leads);
          if (!hasFinalLeads && Array.isArray(msg.new_leads) && msg.new_leads.length > 0) {
            const uiBatch = msg.new_leads.map((rawLead: Record<string, any>) =>
              mapBackendLeadToUi(rawLead, leadIndexCounter++)
            );
            onAppendLeads(uiBatch, jobId);
          }
          if (msg.done) {
            if (hasFinalLeads) {
              const finalUiLeads = msg.final_leads.map((rawLead: Record<string, any>, idx: number) =>
                mapBackendLeadToUi(rawLead, idx)
              );
              onReplaceLeads(jobId, finalUiLeads);
            } else if (Number(msg.leads_count || 0) > 0) {
              void onHydrateJob(jobId);
            }
            es.close();
            eventSourceRef.current = null;
            setIsScraping(false);
            onActiveJobChange(null, query);
            setLiveStatusText(null);
            void onRefreshQuota();
            if (msg.message) {
              onToast(msg.message);
            } else {
              const finalCount = hasFinalLeads
                ? msg.final_leads.length
                : Number(msg.leads_count || 0);
              onToast(`Harvested ${finalCount.toLocaleString()} leads`);
            }
          }
        } catch {
          // ignore malformed SSE frame
        }
      };

      es.onerror = () => {
        es.close();
        eventSourceRef.current = null;
        setIsScraping(false);
        onActiveJobChange(null, query);
        setLiveStatusText(null);
        setScrapeError('Live stream disconnected. Refresh or select the job from My Jobs to view saved leads.');
      };
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to start scrape.';
      setPendingStartPrompt(null);
      setScrapeError(msg);
      onToast(msg);
      setIsScraping(false);
      onActiveJobChange(null, query);
      setLiveStatusText(null);
    }
  };

  const handleLoadMore = async () => {
    if (isLoadingMore) return;

    // Reveal the next 7 leads that are already loaded on the client.
    if (visibleLeadCount < filteredLeads.length) {
      setVisibleLeadCount((count) => count + 7);
      return;
    }

    if (isPreviewData) {
      const existingIds = new Set(currentJob.leads.map((l) => l.id));
      const remaining = EXTRA_PREVIEW_LEADS.filter((l) => !existingIds.has(l.id));
      if (remaining.length > 0) {
        onAppendLeads(remaining);
        setVisibleLeadCount((count) => count + 7);
        onToast(`Loaded ${remaining.length} more local leads`);
        return;
      }
    }

    setIsLoadingMore(true);
    try {
      // There is no "append more leads" endpoint. A finished job is immutable, so
      // re-read its full saved result set and reveal anything not on screen yet.
      const res = await apiFetch(`/api/scrape/download/${encodeURIComponent(currentJob.id)}?format=json`);
      if (!res.ok) {
        throw new Error('This job has no additional saved leads. Start a new scrape to harvest more.');
      }
      const rawLeads = await readJson<unknown[]>(res, 'Could not load leads');
      const saved = Array.isArray(rawLeads) ? rawLeads : [];
      const visibleIds = new Set(currentJob.leads.map((l) => l.id));
      const fresh = saved
        .map((rawLead, idx) => mapBackendLeadToUi(rawLead as Record<string, any>, idx))
        .filter((lead) => !visibleIds.has(lead.id));

      if (fresh.length > 0) {
        onAppendLeads(fresh, currentJob.id);
        setVisibleLeadCount((count) => count + 7);
        onToast(`Loaded ${fresh.length} more leads from this job`);
      } else {
        onToast('All saved leads from this job are already shown. Start a new scrape for more.');
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Failed to load more leads.');
    } finally {
      setIsLoadingMore(false);
    }
  };

  const handleCopyEmail = async (email: string) => {
    try {
      await navigator.clipboard.writeText(email);
      onToast(`Copied ${email}`);
    } catch {
      onToast(email);
    }
  };

  const handleDownloadLeadPdf = async (item: LeadItem) => {
    if (!item.websiteUrl || downloadingPdfId) return;
    setDownloadingPdfId(item.id);
    try {
      const hasFullCached = Boolean(
        item.report?.deepCrawlCompleted && item.report?.pageSpeed && item.report?.pageRank
      );
      let rawSeo: Record<string, any> | undefined;
      if (!hasFullCached) {
        onToast(`Running full 20-page Open-SEO audit + PageSpeed + PageRank for ${item.name}...`);
        const auditRes = await apiFetch('/api/seo-audit/company', {
          method: 'POST',
          body: JSON.stringify({
            job_id: isPreviewData ? undefined : currentJob.id,
            place_id: isPreviewData ? undefined : item.id,
            url: item.websiteUrl,
            business_name: item.name,
            category: item.category,
            city: item.area,
            phone: item.phone !== '—' ? item.phone : undefined,
            run_pagespeed: true,
            run_open_pagerank: true,
            max_pages: 20,
          }),
        });
        const auditData = await readJson<Record<string, any>>(auditRes, 'Full SEO audit failed');
        if (!auditRes.ok) {
          throw new Error(extractApiError(auditData, 'Full SEO audit failed'));
        }
        rawSeo = auditData.seo_report;
      }

      const pdfRes = await apiFetch('/api/seo-audit/export-pdf', {
        method: 'POST',
        body: JSON.stringify({
          job_id: isPreviewData ? undefined : currentJob.id,
          place_id: isPreviewData ? undefined : item.id,
          url: item.websiteUrl,
          business_name: item.name,
          category: item.category,
          city: item.area,
          ...(rawSeo ? { raw_seo_report: rawSeo } : {}),
        }),
      });
      if (!pdfRes.ok) {
        throw new Error('Failed to generate PDF report');
      }
      const blob = await pdfRes.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${item.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-seo-audit.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      onToast(
        hasFullCached
          ? `Downloaded cached Full SEO PDF for ${item.name}`
          : `Downloaded Full SEO PDF for ${item.name}`
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'PDF download failed.');
    } finally {
      setDownloadingPdfId(null);
    }
  };

  return (
    <div
      className={`dash-v2 bg-page text-ink font-body antialiased min-h-screen flex flex-col overflow-x-clip${
        entranceStage !== 'done' ? ' dash-intro' : ''
      }`}
    >
      <WorkspaceHeader
        activeRoute="dashboard"
        onNavigate={onNavigate}
        session={session}
        credits={credits}
        notifications={notifications}
        onMarkNotificationsRead={onMarkNotificationsRead}
        onSignOut={onSignOut}
      />

      <main id="top" className="dv2-main flex flex-col">
        {/* 01 · hero + search brief */}
        <section className="dv2-hero" aria-labelledby="hero-title">
          <span className="dv2-eyebrow dash-later dl-1">
            <span className="dv2-dot" aria-hidden="true" />
            Google Maps · Lead intelligence
          </span>

          <h1 id="hero-title" className="dash-later dl-1">
            Find local businesses <em>worth pitching.</em>
          </h1>

          <p className="dv2-lede dash-later dl-1">
            Search Google Maps, collect public emails from business websites, and check every site before you pitch.
          </p>

          <div className={`dv2-prompt-stage${entranceStage !== 'done' ? ' is-intro-stage' : ''}`}>
            <div className="dv2-prompt-topline dash-later dl-1">
              <span className="dv2-prompt-kicker">
                <i aria-hidden="true" />
                01 · Search brief
              </span>
              <span className="dv2-prompt-rule" aria-hidden="true" />
            </div>

            <div
              ref={promptCardRef}
              className={`dv2-prompt-shell ${
                entranceStage !== 'done'
                  ? 'is-intro pointer-events-none'
                  : introPlayedRef.current
                  ? 'is-intro-done'
                  : ''
              }`}
              style={cardIntroStyle}
            >
              {/* Double comet of light orbiting the whole card */}
              <div aria-hidden="true" className="dv2-prompt-orbit" />

              <div className="dv2-prompt-card">
                <div aria-hidden="true" className="dv2-prompt-aurora" />
                <div aria-hidden="true" className="dv2-prompt-grain" />
                <div aria-hidden="true" className="dv2-prompt-grid" />
                <span aria-hidden="true" className="dv2-prompt-corner tl" />
                <span aria-hidden="true" className="dv2-prompt-corner tr" />
                <span aria-hidden="true" className="dv2-prompt-corner bl" />
                <span aria-hidden="true" className="dv2-prompt-corner br" />

                <textarea
                  id="prompt-input"
                  rows={3}
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      handleStartScraping();
                    }
                  }}
                  placeholder="e.g. Plumbers in East London with no website"
                  aria-label="Search prompt"
                  aria-keyshortcuts="Enter"
                  className="dv2-prompt-textarea"
                />
              </div>
            </div>

            {/* Controls below the prompt box */}
            <div
              className={`dv2-prompt-controls transition-opacity duration-700 ${
                entranceStage !== 'done' ? 'opacity-0 pointer-events-none' : 'opacity-100'
              }`}
            >
              <label className="dv2-lead-count" htmlFor="lead-limit-input">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M8 6h13" />
                  <path d="M8 12h13" />
                  <path d="M8 18h13" />
                  <path d="M3 6h.01" />
                  <path d="M3 12h.01" />
                  <path d="M3 18h.01" />
                </svg>
                <input
                  id="lead-limit-input"
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={1000}
                  value={leadLimit}
                  onChange={(e) => setLeadLimit(e.target.value)}
                  placeholder="50"
                  aria-label="How many leads do you want?"
                />
                <span>leads</span>
              </label>

              <span className="dv2-helper-line">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="m12 3-1.7 5.1a2 2 0 0 1-1.2 1.2L4 11l5.1 1.7a2 2 0 0 1 1.2 1.2L12 19l1.7-5.1a2 2 0 0 1 1.2-1.2L20 11l-5.1-1.7a2 2 0 0 1-1.2-1.2z" />
                  <path d="M19 3v3" />
                  <path d="M17.5 4.5h3" />
                </svg>
                LeadPulse reads your prompt and works out emails, website checks and SEO for you
              </span>

              <div className="dv2-cta-group">
                {activeJobId && (
                  <button
                    type="button"
                    disabled={isStopping}
                    onClick={handleStopScraping}
                    className="dv2-stop-btn"
                  >
                    <span className="material-symbols-outlined text-[15px]" aria-hidden="true">
                      stop_circle
                    </span>
                    <span>{isStopping ? 'Stopping...' : 'Stop'}</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={isScraping}
                  aria-busy={isScraping}
                  onClick={handleStartScraping}
                  className={`dv2-start-btn${isScraping ? ' harvest-active' : ''}`}
                >
                  {isScraping ? (
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.9"
                      strokeLinecap="round"
                      className="animate-spin"
                      aria-hidden="true"
                    >
                      <path d="M21 12a9 9 0 1 1-6.2-8.56" />
                    </svg>
                  ) : (
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.9"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="m13 2-9 12h7l-1 8 9-12h-7z" />
                    </svg>
                  )}
                  <span>{isScraping ? 'Searching...' : 'Start search'}</span>
                  {!isScraping && (
                    <kbd className="dv2-start-kbd" aria-hidden="true">
                      ↵
                    </kbd>
                  )}
                </button>
              </div>
            </div>

            {(scrapeError || liveStatusText || planSteps.length > 0) && (
              <div className="dv2-prompt-alerts">
                {scrapeError && (
                  <div className="px-4 py-3 rounded-[16px] bg-accent-red-bg border border-accent-red/20 text-accent-red font-body text-body-sm">
                    {scrapeError}
                  </div>
                )}

                {liveStatusText && (
                  <div
                    role="status"
                    aria-live="polite"
                    className="px-4 py-3 rounded-[16px] bg-accent-blue-bg border border-brand-blue/25 flex items-center justify-between gap-2.5 harvest-status-box"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="relative flex w-2.5 h-2.5 shrink-0" aria-hidden="true">
                        <span className="absolute inline-flex w-full h-full rounded-full bg-brand-blue opacity-60 animate-ping" />
                        <span className="relative inline-flex w-2.5 h-2.5 rounded-full bg-brand-blue" />
                      </span>
                      <span className="font-mono text-label-xs font-bold text-brand-blue tracking-wide truncate">
                        {liveStatusText}
                      </span>
                    </div>
                    {activeJobId && (
                      <button
                        type="button"
                        disabled={isStopping}
                        onClick={handleStopScraping}
                        className="px-3 py-1 rounded-full border border-accent-red bg-accent-red-bg text-accent-red font-body text-label-xs font-semibold cursor-pointer hover:opacity-90 disabled:opacity-60 shrink-0"
                      >
                        {isStopping ? 'Stopping...' : 'Stop Job'}
                      </button>
                    )}
                  </div>
                )}

                {planSteps.length > 0 && (
                  <div className="px-4 py-3 rounded-[16px] bg-card border border-hairline flex flex-col gap-1.5">
                    <span className="font-body text-label-xs font-semibold text-muted uppercase tracking-wider">
                      Search Plan
                    </span>
                    <ol className="flex flex-col gap-1">
                      {planSteps.map((step, idx) => (
                        <li key={idx} className="font-body text-body-sm text-ink flex items-start gap-2">
                          <span className="font-mono text-label-xs font-semibold text-brand-blue mt-0.5">
                            {idx + 1}.
                          </span>
                          <span>{step}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="dv2-try-row dash-later dl-2">
            <span className="dv2-try-label">Try a search</span>
            {SUGGESTIONS.map((suggestion) => (
              <button
                key={suggestion}
                type="button"
                onClick={() => setPromptInput(suggestion)}
                className="dv2-chip"
              >
                {suggestion}
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M12 5v14" />
                  <path d="M5 12h14" />
                </svg>
              </button>
            ))}
          </div>
        </section>

        {/* 02 · overview */}
        <section id="overview" aria-labelledby="overview-heading" className="dash-later dl-3 dv2-section">
          <div className="dv2-sec-head">
            <div>
              <span className="dv2-sec-kicker">02 · Snapshot</span>
              <h2 id="overview-heading" className="dv2-sec-title">
                Overview
              </h2>
              <p className="dv2-sec-sub">Results from your latest search — {overviewLocationLabel}</p>
            </div>

            <div className="dv2-sec-actions">
              {realJobHistory.length >= 1 && (
                <div className="dv2-select-wrap">
                  <select
                    id="job-switcher"
                    value={currentJob.id}
                    onChange={(e) => onSelectJob(e.target.value)}
                    aria-label="My jobs"
                    className="dv2-job-select"
                  >
                    {realJobHistory.map((job) => (
                      <option key={job.id} value={job.id}>
                        {job.locationLabel} · {job.totalLeads.toLocaleString()} leads · {job.createdAt}
                      </option>
                    ))}
                  </select>
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="m6 9 6 6 6-6" />
                  </svg>
                </div>
              )}
              <button
                type="button"
                onClick={() => setCheckoutPlan('Pro')}
                className="dv2-text-link"
              >
                Upgrade plan
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M7 17 17 7" />
                  <path d="M9 7h8v8" />
                </svg>
              </button>
            </div>
          </div>

          <div className="dv2-stat-panel">
            <div className="dv2-stat-panel-head">
              <span>Latest search</span>
              <span className="dv2-panel-loc">{overviewLocationLabel}</span>
              <span>{panelDateLabel}</span>
            </div>

            <div className="dv2-stat-grid">
              <StatRing
                value={displayedTotalLeads.toLocaleString()}
                percent={displayedTotalLeads > 0 ? 100 : 0}
                label="Total leads found"
                note="Every business in this search"
                from="#0BB07B"
                to="#38BDF8"
              />
              <StatRing
                value={displayedNoWebCount.toLocaleString()}
                percent={noWebPercent}
                label="No website"
                note="Ready to pitch today"
                from="#F59E0B"
                to="#B45309"
              />
              <StatRing
                value={displayedEmailCount.toLocaleString()}
                percent={emailPercent}
                label="Emails found"
                note="Public contacts verified"
                from="#34D399"
                to="#0E9FE8"
              />
              <StatRing
                value={displayedTotalLeads > 0 ? `${hasWebsitePercent}%` : '—'}
                percent={hasWebsitePercent}
                label="Reachable website"
                note="Of this search has a live site"
                from="#38BDF8"
                to="#2563EB"
              />
            </div>
          </div>
        </section>

        {/* 03 · live leads feed */}
        <section id="leads" aria-labelledby="feed-heading" className="dash-later dl-4 dv2-section flex flex-col gap-5">
          <header className="lf-head">
            <div>
              <span className="dv2-sec-kicker">03 · Lead feed</span>
              <div className="dv2-title-row">
                <h2 id="feed-heading" className="dv2-sec-title">
                  Your leads
                </h2>
                <span className="lf-count">{currentJob.leads.length}</span>
                {isScraping && (
                  <span className="lf-live">
                    <span className="lf-live-dot" aria-hidden="true" />
                    Live
                  </span>
                )}
                <span className="lf-tag">{isPreviewData ? 'Sample' : 'Saved'}</span>
              </div>
              <p className="lf-lede">
                Every lead checked for website, email and SEO — newest first.
              </p>
            </div>

            <div className="lf-actions">
              <div className={`lf-export${exportMenuOpen ? ' is-open' : ''}`} ref={exportMenuRef}>
                <button
                  type="button"
                  className="lf-export-btn"
                  aria-haspopup="true"
                  aria-expanded={exportMenuOpen}
                  onClick={() => setExportMenuOpen((open) => !open)}
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M12 3v12" />
                    <path d="m7 10 5 5 5-5" />
                    <path d="M4 19h16" />
                  </svg>
                  Export
                  <svg
                    className="lf-chev"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="m6 9 6 6 6-6" />
                  </svg>
                </button>

                {exportMenuOpen && (
                  <div className="lf-export-menu" role="menu" aria-label="Export leads">
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setExportMenuOpen(false);
                        exportLeadsToCsv(filteredLeads, 'leadpulse-feed.csv');
                        onToast(`Exported ${filteredLeads.length} filtered leads to CSV`);
                      }}
                    >
                      Shown leads <span className="lf-menu-tag">CSV</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={async () => {
                        setExportMenuOpen(false);
                        if (!isPreviewData) {
                          const seoParam = hasSeoReports ? '&include_seo=true' : '';
                          const res = await apiFetch(`/api/scrape/download/${currentJob.id}?format=xlsx${seoParam}`);
                          if (res.ok) {
                            const blob = await res.blob();
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = `leads_${currentJob.id}.xlsx`;
                            a.click();
                            URL.revokeObjectURL(url);
                            onToast(`Exported ${currentJob.leads.length} leads to Excel XLSX`);
                            return;
                          }
                        }
                        exportLeadsToXlsx(currentJob.leads, 'leadpulse-leads.xlsx');
                        onToast(`Exported ${currentJob.leads.length} leads to Excel XLSX`);
                      }}
                    >
                      Excel workbook <span className="lf-menu-tag">XLSX</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={async () => {
                        setExportMenuOpen(false);
                        if (!isPreviewData) {
                          const seoParam = hasSeoReports ? '&include_seo=true' : '';
                          const res = await apiFetch(`/api/scrape/download/${currentJob.id}?format=csv${seoParam}`);
                          if (res.ok) {
                            const blob = await res.blob();
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = `leads_${currentJob.id}.csv`;
                            a.click();
                            URL.revokeObjectURL(url);
                            onToast(`Exported all ${currentJob.leads.length} leads to CSV`);
                            return;
                          }
                        }
                        exportLeadsToCsv(currentJob.leads, 'leadpulse-all-leads.csv');
                        onToast(`Exported all ${currentJob.leads.length} leads to CSV`);
                      }}
                    >
                      All leads <span className="lf-menu-tag">CSV</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={async () => {
                        setExportMenuOpen(false);
                        if (!isPreviewData && currentJob.id !== 'ready_empty') {
                          const res = await apiFetch(`/api/scrape/download/${currentJob.id}?format=json`);
                          if (res.ok) {
                            const blob = await res.blob();
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = `leads_${currentJob.id}.json`;
                            a.click();
                            URL.revokeObjectURL(url);
                            onToast(`Exported ${displayedTotalLeads} leads to JSON`);
                            return;
                          }
                        }
                        const blob = new Blob([JSON.stringify(currentJob.leads, null, 2)], {
                          type: 'application/json',
                        });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = 'leadpulse-leads.json';
                        a.click();
                        URL.revokeObjectURL(url);
                        onToast(`Exported ${currentJob.leads.length} leads to JSON`);
                      }}
                    >
                      Raw data <span className="lf-menu-tag">JSON</span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          </header>

          {/* Filter tabs + search */}
          <div className="lf-toolbar">
            <div className="lf-filters" role="tablist" aria-label="Filter leads">
              {(
                [
                  { key: 'all', label: 'All', count: leadFilterCounts.all },
                  ...(!pendingStartPrompt && hasWebsiteIntel
                    ? [
                        {
                          key: 'matched' as const,
                          label: 'Matched',
                          count: intelCounts.matched,
                        },
                        ...(intelCounts.bonus > 0
                          ? [
                              {
                                key: 'bonus' as const,
                                label: 'Bonus',
                                count: intelCounts.bonus,
                              },
                            ]
                          : []),
                      ]
                    : []),
                  { key: 'noweb', label: 'No website', count: leadFilterCounts.noweb },
                  { key: 'email', label: 'With email', count: leadFilterCounts.email },
                  { key: 'hot', label: 'Priority', count: leadFilterCounts.hot },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={filterMode === tab.key}
                  onClick={() => setFilterMode(tab.key)}
                  title={
                    tab.key === 'matched'
                      ? 'Matched to prompt'
                      : tab.key === 'bonus'
                      ? 'Bonus — not sure'
                      : undefined
                  }
                  className={`lf-filter${filterMode === tab.key ? ' is-active' : ''}`}
                >
                  {tab.label}
                  <span className="lf-filter-n">{tab.count}</span>
                </button>
              ))}
            </div>

            <label className="lf-search">
              <span className="material-symbols-outlined" aria-hidden="true">
                search
              </span>
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search leads"
                aria-label="Search business, area or category"
              />
            </label>
          </div>

          {hasWebsiteIntel && (
            <p className="lf-note">
              “Matched” means the condition was confirmed on the website.
              {intelCounts.bonus > 0
                ? ' Bonus leads are extra and are not counted in your limit.'
                : ''}
            </p>
          )}

          {/* Lead list */}
          <div id="lead-cards-list" className="lf-list">
            {isScraping ? (
              Array.from({ length: 4 }).map((_, i) => (
                <div key={`skeleton-${i}`} className="lf-row lf-row-skeleton" aria-hidden="true">
                  <span className="lf-skel lf-skel-idx" />
                  <span className="lf-skel lf-skel-avatar" />
                  <div className="lf-lead">
                    <span className="lf-skel lf-skel-title" />
                    <span className="lf-skel lf-skel-meta" />
                  </div>
                  <div className="lf-side">
                    <span className="lf-skel lf-skel-pill" />
                  </div>
                </div>
              ))
            ) : filteredLeads.length === 0 ? (
              <div className="lf-empty">
                <p className="font-headline text-card-title text-ink">
                  {currentJob.leads.length === 0
                    ? 'No businesses found for this search'
                    : 'No leads match the current filter'}
                </p>
                <p className="font-body text-body-sm text-muted">
                  {currentJob.leads.length === 0
                    ? 'Try a broader location or different business category in the prompt box above.'
                    : 'Try clearing your search query or switching back to All.'}
                </p>
                {currentJob.leads.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setFilterMode('all');
                      setSearchQuery('');
                    }}
                    className="lf-reset-btn"
                  >
                    Reset filters
                  </button>
                )}
              </div>
            ) : (
              visibleLeads.map((item, index) => {
                const isUnreachable = item.websiteStatusLabel === 'Unreachable Website';
                const isNoWebsite =
                  item.noWebsite ||
                  item.websiteStatusLabel === 'NO WEBSITE' ||
                  (!isUnreachable && !item.websiteUrl?.trim());
                const seoScore = item.report?.seoHealthScore ?? null;
                const cleanEvidence = item.websiteIntel
                  ? item.websiteIntel.evidence.map(formatEvidenceForUser).filter(Boolean)
                  : [];
                const intelBits: string[] = [];
                if (item.websiteIntel?.status === 'matched') {
                  intelBits.push(`Matched · ${Math.round(item.websiteIntel.confidence * 100)}% sure`);
                } else if (item.websiteIntel?.status === 'uncertain') {
                  intelBits.push('Bonus · not sure');
                } else if (item.websiteIntel?.status === 'unknown') {
                  intelBits.push("Bonus · couldn't check");
                }
                if (item.websiteIntel?.platform && item.websiteIntel.platform !== 'unknown') {
                  intelBits.push(`Built with ${item.websiteIntel.platform}`);
                }
                if (cleanEvidence.length > 0) {
                  intelBits.push(`Proof: ${cleanEvidence.slice(0, 2).join(' · ')}`);
                }

                return (
                  <article key={item.id} className="lf-row">
                    <span className="lf-idx">{String(index + 1).padStart(2, '0')}</span>
                    <span className={`lf-avatar ${item.tileBg}`} aria-hidden="true">
                      {item.initials}
                    </span>

                    <div className="lf-lead">
                      <div className="lf-lead-title">
                        <h3 title={item.name}>{item.name}</h3>
                        <span className="lf-rating" title="Google rating out of 5">
                          <span
                            className="material-symbols-outlined lf-star"
                            style={{ fontVariationSettings: "'FILL' 1" }}
                            aria-hidden="true"
                          >
                            star
                          </span>
                          {item.rating}
                        </span>
                        {item.hot && (
                          <span className="lf-hot" title="High priority" aria-label="High priority">
                            <span className="material-symbols-outlined" aria-hidden="true">
                              local_fire_department
                            </span>
                          </span>
                        )}
                      </div>

                      <div className="lf-meta">
                        <span>{item.area}</span>
                        <span className="lf-sep" aria-hidden="true">
                          ·
                        </span>
                        <span className="lf-phone">{item.phone}</span>
                        <span className="lf-sep" aria-hidden="true">
                          ·
                        </span>
                        {item.email ? (
                          <button
                            type="button"
                            className="lf-email"
                            title="Click to copy email"
                            onClick={() => handleCopyEmail(item.email!)}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              content_copy
                            </span>
                            <span className="lf-email-text">{item.email}</span>
                          </button>
                        ) : (
                          <span className="lf-email-none">No email found</span>
                        )}
                      </div>

                      {intelBits.length > 0 && (
                        <p className="lf-intel" title={intelBits.join(' · ')}>
                          {intelBits.join(' · ')}
                        </p>
                      )}
                    </div>

                    <div className="lf-side">
                      {isNoWebsite ? (
                        <span className="lf-status red">
                          <i aria-hidden="true" />
                          No website
                        </span>
                      ) : isUnreachable ? (
                        <span className="lf-status muted">
                          <i aria-hidden="true" />
                          Unreachable
                        </span>
                      ) : (
                        <span className="lf-status green">
                          <i aria-hidden="true" />
                          Website live
                        </span>
                      )}

                      {item.report && (
                        <span className="lf-seo">
                          <span className="lf-seo-label">SEO</span>
                          {seoScore !== null ? (
                            <span
                              className="lf-seo-ring"
                              style={{ '--p': seoScore } as React.CSSProperties}
                              title={`SEO health ${seoScore}/100`}
                            >
                              <b>{seoScore}</b>
                            </span>
                          ) : (
                            <span
                              className="lf-seo-ring na"
                              title={
                                item.report.isJsRendered
                                  ? 'Site is JavaScript-rendered'
                                  : 'No SEO data'
                              }
                            >
                              <b>N/A</b>
                            </span>
                          )}
                        </span>
                      )}

                      <div className="lf-row-actions">
                        {!item.noWebsite && item.websiteUrl && (
                          <button
                            type="button"
                            disabled={downloadingPdfId === item.id}
                            onClick={() => handleDownloadLeadPdf(item)}
                            title="Download SEO PDF"
                            aria-label="Download SEO PDF"
                            className="lf-icon-btn"
                          >
                            <svg
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.8"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              aria-hidden="true"
                            >
                              <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
                              <path d="M14 3v5h5" />
                              <path d="M12 11v5" />
                              <path d="m9.5 13.5 2.5 2.5 2.5-2.5" />
                            </svg>
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={() => onOpenLeadSeo(item)}
                          className="lf-report-btn"
                        >
                          Report
                          <svg
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.8"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M7 17 17 7" />
                            <path d="M9 7h8v8" />
                          </svg>
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })
            )}
          </div>

          {filteredLeads.length > 0 && (
            <div className="lf-foot">
              {(visibleLeadCount < filteredLeads.length ||
                hasMorePreviewLeads ||
                (currentJob.leads.length > 0 && currentJob.totalLeads > currentJob.leads.length)) && (
                <button
                  type="button"
                  disabled={isLoadingMore}
                  onClick={handleLoadMore}
                  className="lf-load-more"
                >
                  {isLoadingMore ? 'Loading more leads...' : 'Load more leads'}
                  {!isLoadingMore && (
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      aria-hidden="true"
                    >
                      <path d="M12 5v14" />
                      <path d="M5 12h14" />
                    </svg>
                  )}
                </button>
              )}
              <span className="lf-showing">
                Showing <b>{visibleLeads.length}</b> of <b>{filteredLeads.length}</b> leads
              </span>
            </div>
          )}
        </section>

        {/* 04 · coverage */}
        <section id="checks" aria-labelledby="checks-heading" className="dash-later dl-6 dv2-section">
          <div className="dv2-sec-head">
            <div>
              <span className="dv2-sec-kicker">04 · Coverage</span>
              <h2 id="checks-heading" className="dv2-sec-title">
                What every search checks
              </h2>
              <p className="dv2-sec-sub">Four passes on every business — no extra clicks, no spreadsheets.</p>
            </div>
            <div className="dv2-sec-actions">
              <span className="dv2-check-note">Included on every search</span>
            </div>
          </div>

          <div className="dv2-checks-panel">
            <article className="dv2-check">
              <div className="dv2-check-top">
                <span className="dv2-check-num">01</span>
                <span className="dv2-check-icon" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z" />
                    <path d="M9 3v15" />
                    <path d="M15 6v15" />
                  </svg>
                </span>
              </div>
              <h3>Google Maps data</h3>
              <p>Name, rating, phone and street address — collected automatically for every result.</p>
            </article>

            <article className="dv2-check">
              <div className="dv2-check-top">
                <span className="dv2-check-num">02</span>
                <span className="dv2-check-icon" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <circle cx="12" cy="12" r="9" />
                    <path d="M3 12h18" />
                    <path d="M12 3a15 15 0 0 1 0 18" />
                    <path d="M12 3a15 15 0 0 0 0 18" />
                  </svg>
                </span>
              </div>
              <h3>Website scan</h3>
              <p>Spot missing or unreachable sites, see what each is built on, and find public emails.</p>
            </article>

            <article className="dv2-check">
              <div className="dv2-check-top">
                <span className="dv2-check-num">03</span>
                <span className="dv2-check-icon" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M4 18a8 8 0 1 1 16 0" />
                    <path d="m12 14 3.5-3.5" />
                    <circle cx="12" cy="14" r="1" />
                  </svg>
                </span>
              </div>
              <h3>SEO health score</h3>
              <p>A 0–100 score for every live site, so you can pitch the biggest fixes first.</p>
            </article>

            <article className="dv2-check">
              <div className="dv2-check-top">
                <span className="dv2-check-num">04</span>
                <span className="dv2-check-icon" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z" />
                    <path d="M19 3v3" />
                    <path d="M17.5 4.5h3" />
                  </svg>
                </span>
              </div>
              <h3>Pitch ideas included</h3>
              <p>Each SEO report includes a ready-to-use opener based on the site and its rating gap.</p>
            </article>
          </div>
        </section>
      </main>

      {/* Full-width wordmark band above the footer */}
      <WordmarkFooter />

      <footer className="dv2-site-foot">
        <div className="dv2-foot-inner">
          <div className="dv2-foot-brand">
            <span className="dv2-foot-word">LeadPulse</span>
            <span className="dv2-foot-note">Google Maps · Lead intelligence</span>
          </div>
          <nav className="dv2-foot-nav" aria-label="Footer">
            <button
              type="button"
              onClick={() => document.getElementById('overview')?.scrollIntoView({ behavior: 'smooth' })}
            >
              Overview
            </button>
            <button
              type="button"
              onClick={() => document.getElementById('leads')?.scrollIntoView({ behavior: 'smooth' })}
            >
              Leads
            </button>
            <button type="button" onClick={() => onNavigate('pricing')}>
              Pricing
            </button>
          </nav>
          <span className="dv2-foot-copy">© 2026 LeadPulse</span>
        </div>
      </footer>

      {/* Dark entrance veil — lifts after the glowing prompt card settles */}
      {entranceStage !== 'done' && (
        <div
          aria-hidden="true"
          className={`dash-veil${entranceStage === 'revealing' ? ' is-revealing' : ''}`}
        />
      )}

      {/* Payment Request Modal — guests: name+email form; logged-in: 1-click confirm */}
      {checkoutPlan && (
        <PaymentRequestModal
          plan={checkoutPlan}
          session={session}
          onClose={() => setCheckoutPlan(null)}
          onToast={onToast}
          onPlanChange={setCheckoutPlan}
        />
      )}
    </div>
  );
};

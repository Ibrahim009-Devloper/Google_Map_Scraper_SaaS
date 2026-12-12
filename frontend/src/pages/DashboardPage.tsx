import React, { useEffect, useMemo, useRef, useState } from 'react';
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
  const [leadLimitSelect, setLeadLimitSelect] = useState<'100' | '250' | '500' | 'custom'>('100');
  const [customLimit, setCustomLimit] = useState('150');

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

  // Entrance choreography: quick veil reveal on first visit, instant on repeat visits
  const [entranceStage, setEntranceStage] = useState<'dark' | 'revealing' | 'done'>(() => {
    try {
      return sessionStorage.getItem('lp_dash_seen') ? 'done' : 'dark';
    } catch {
      return 'dark';
    }
  });

  useEffect(() => {
    if (entranceStage === 'done') return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setEntranceStage('done');
      return;
    }
    try {
      sessionStorage.setItem('lp_dash_seen', '1');
    } catch {
      // ignore
    }
    const t1 = window.setTimeout(() => setEntranceStage('revealing'), 380);
    const t2 = window.setTimeout(() => setEntranceStage('done'), 780);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [entranceStage]);

  const effectiveLimit =
    leadLimitSelect === 'custom'
      ? Math.min(1000, Math.max(1, Math.floor(Number(customLimit))))
      : Number(leadLimitSelect);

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

  const realJobHistory = useMemo(
    () => jobHistory.filter((j) => j.id !== INITIAL_JOB.id && j.id !== 'ready_empty'),
    [jobHistory]
  );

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

    if (leadLimitSelect === 'custom') {
      const parsedCustom = Number(customLimit);
      if (!customLimit.trim() || !Number.isFinite(parsedCustom) || parsedCustom < 1 || parsedCustom > 1000) {
        setScrapeError('Custom lead limit must be between 1 and 1000.');
        onToast('Custom lead limit must be between 1 and 1000.');
        return;
      }
    }

    // If the user explicitly wrote a count in the prompt (e.g. "5 dentists in Dallas, TX")
    // and did NOT pick a Custom limit, let the backend AI Planner honor the prompt's count.
    const promptHasExplicitCount = /^\s*\d+\b|\b\d+\s+(?:leads?|results?|businesses?)\b/i.test(query);
    const payloadTargetLeads =
      leadLimitSelect === 'custom'
        ? effectiveLimit
        : promptHasExplicitCount
        ? undefined
        : effectiveLimit;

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
    if (isPreviewData) {
      const existingIds = new Set(currentJob.leads.map((l) => l.id));
      const remaining = EXTRA_PREVIEW_LEADS.filter((l) => !existingIds.has(l.id));
      if (remaining.length > 0) {
        onAppendLeads(remaining);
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
    <div className="bg-page text-ink font-body antialiased min-h-screen flex flex-col overflow-x-clip">
      <WorkspaceHeader
        activeRoute="dashboard"
        onNavigate={onNavigate}
        session={session}
        credits={credits}
        notifications={notifications}
        onMarkNotificationsRead={onMarkNotificationsRead}
        onSignOut={onSignOut}
      />

      {/* MAIN SINGLE-COLUMN WORKSPACE (max-width 1180px, sections 44px apart) */}
      <main id="top" className="flex-1 w-full max-w-[1180px] mx-auto px-6 py-12 flex flex-col gap-11">
        {/* 2. CENTERED GREETING & 3. GEMINI-STYLE PROMPT BOX */}
        <section className="flex flex-col items-center gap-7">
          <div className="dash-later dl-1 text-center max-w-3xl flex flex-col gap-3">
            <h1 className="font-hero-display text-hero-display-dash text-ink tracking-tight text-balance">
              Find local businesses <em className="italic font-semibold">worth pitching.</em>
            </h1>
            <p className="font-body text-body-lg text-muted max-w-2xl mx-auto">
              Search Google Maps, collect public emails directly from business websites, and check each site before you
              pitch.
            </p>
          </div>

          {/* Prompt Box: max-width 980px, white/cream-light, 26px radius, 20px padding */}
          <div className="dash-spot-wrap">
            <div aria-hidden="true" className="dash-spot-glow" />
            {entranceStage !== 'done' && (
              <div
                aria-hidden="true"
                className={`dash-ring${entranceStage === 'revealing' ? ' is-fading' : ''}`}
              />
            )}
            <div className="dash-hero-card relative z-10 w-full max-w-[980px] bg-card border border-hairline rounded-prompt p-5 flex flex-col gap-4">
            <textarea
              id="prompt-input"
              rows={2}
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                  e.preventDefault();
                  handleStartScraping();
                }
              }}
              placeholder="e.g. Plumbers in East London with no website"
              aria-label="Search prompt"
              className="w-full px-3 py-2 border-0 bg-transparent text-ink font-body text-body-lg placeholder:text-muted focus:ring-0 focus:outline-none resize-none"
            />
            <p className="-mt-1 px-3 font-body text-label-xs text-muted">
              Say what you want in plain English. Add “with email” for verified emails only, or
              “no website” for businesses that need a site.
            </p>

            {scrapeError && (
              <div className="px-3.5 py-2.5 rounded-sm bg-accent-red-bg border border-accent-red/20 text-accent-red font-body text-body-sm">
                {scrapeError}
              </div>
            )}

            {/* Chips Row + Start Scraping */}
            <div className="flex flex-wrap lg:flex-nowrap items-center justify-between gap-3 pt-3 border-t border-hairline">
              <div className="flex flex-wrap items-center gap-2">
                <div className="dash-chip dc-1 relative inline-flex items-center">
                  <span
                    className="material-symbols-outlined text-[16px] text-muted absolute left-3 pointer-events-none"
                    aria-hidden="true"
                  >
                    format_list_numbered
                  </span>
                  <select
                    aria-label="Lead limit"
                    value={leadLimitSelect}
                    onChange={(e) =>
                      setLeadLimitSelect(e.target.value as '100' | '250' | '500' | 'custom')
                    }
                    className="appearance-none bg-none pl-8 pr-8 py-1.5 rounded-full border border-hairline bg-page text-ink font-body text-body-sm focus:border-brand-blue focus:ring-0 cursor-pointer"
                  >
                    <option value="100">100 leads per search</option>
                    <option value="250">250 leads per search</option>
                    <option value="500">500 leads per search</option>
                    <option value="custom">Custom limit</option>
                  </select>
                  <span
                    className="material-symbols-outlined text-[18px] text-muted absolute right-2.5 pointer-events-none"
                    aria-hidden="true"
                  >
                    expand_more
                  </span>
                </div>

                {leadLimitSelect === 'custom' && (
                  <input
                    id="custom-lead-limit"
                    type="number"
                    min={1}
                    max={1000}
                    value={customLimit}
                    onChange={(e) => setCustomLimit(e.target.value)}
                    aria-label="Custom lead limit"
                    className="w-24 px-3 py-1.5 rounded-full border border-hairline bg-page text-ink font-mono text-body-sm focus:border-brand-blue focus:outline-none tabular-nums"
                  />
                )}

                <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-hairline bg-page text-muted font-body text-body-sm">
                  <span className="material-symbols-outlined text-[16px] text-brand-blue" aria-hidden="true">
                    auto_awesome
                  </span>
                  <span>LeadPulse reads your prompt and works out emails, website checks and SEO for you</span>
                </span>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {activeJobId && (
                  <button
                    type="button"
                    disabled={isStopping}
                    onClick={handleStopScraping}
                    className="h-12 px-4 rounded-full border border-accent-red bg-accent-red-bg text-accent-red font-body text-body-sm font-semibold inline-flex items-center gap-1.5 cursor-pointer hover:opacity-90 disabled:opacity-60 disabled:cursor-wait whitespace-nowrap"
                  >
                    <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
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
                  className={`h-12 px-6 rounded-full brand-gradient-btn text-card font-body text-body-md font-semibold inline-flex items-center gap-2 cursor-pointer hover:opacity-95 transition-opacity shrink-0 disabled:opacity-60 disabled:cursor-progress whitespace-nowrap ${isScraping ? 'harvest-active' : ''}`}
                >
                  <span
                    className={`material-symbols-outlined text-[18px] ${isScraping ? 'animate-spin' : ''}`}
                    aria-hidden="true"
                  >
                    {isScraping ? 'progress_activity' : 'bolt'}
                  </span>
                  <span>{isScraping ? 'Searching...' : 'Start search'}</span>
                </button>
              </div>
            </div>
            <p className="px-1 font-body text-label-xs text-muted">
              1 credit = 1 lead · Uses up to {effectiveLimit.toLocaleString()} credits for this search
              (only charged for saved leads; zero-result searches cost 0 credits).
            </p>
            {liveStatusText && (
              <div
                role="status"
                aria-live="polite"
                className="mx-1 mb-1 px-3.5 py-2.5 rounded-card-sm bg-accent-blue-bg border border-brand-blue/25 flex items-center justify-between gap-2.5 harvest-status-box"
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
              <div className="mx-1 mb-1 px-4 py-3 rounded-card-sm bg-page border border-hairline flex flex-col gap-1.5">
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
          </div>

          {/* Suggestion Pills */}
          <div className="dash-later dl-2 flex flex-col items-center gap-3">
            <div className="flex flex-wrap items-center justify-center gap-2">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => setPromptInput(suggestion)}
                  className="px-3.5 py-1.5 rounded-full bg-card border border-hairline text-ink font-body text-body-sm hover:border-brand-blue cursor-pointer transition-colors"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        </section>

        {/* 4. OVERVIEW SECTION */}
        <section id="overview" aria-labelledby="overview-heading" className="dash-later dl-3 flex flex-col gap-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="flex flex-col gap-1">
              <h2 id="overview-heading" className="font-headline text-h2 text-ink">
                Overview
              </h2>
              <p className="font-body text-body-md text-muted">
                Results from your latest search — {overviewLocationLabel}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setCheckoutPlan('Pro')}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold cursor-pointer hover:opacity-95 transition-opacity"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  upgrade
                </span>
                Upgrade Plan
              </button>
              {realJobHistory.length >= 1 && (
                <div className="flex items-center gap-2">
                  <label htmlFor="job-switcher" className="font-mono text-label-xs text-muted uppercase">
                    My Jobs:
                  </label>
                <select
                  id="job-switcher"
                  value={currentJob.id}
                  onChange={(e) => onSelectJob(e.target.value)}
                  className="px-3 py-1.5 rounded-sm bg-card border border-hairline font-body text-body-sm text-ink focus:border-brand-blue focus:outline-none cursor-pointer"
                >
                  {realJobHistory.map((job) => (
                    <option key={job.id} value={job.id}>
                      {job.locationLabel} · {job.totalLeads.toLocaleString()} leads · {job.createdAt}
                    </option>
                  ))}
                </select>
                </div>
              )}
            </div>
          </div>

          {/* Four Stat Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 items-stretch">
            <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col justify-between gap-3">
              <span className="font-body text-body-sm text-muted">Total Leads Found</span>
              <span className="font-mono text-stat text-ink tabular-nums">
                {displayedTotalLeads.toLocaleString()}
              </span>
              <div className="w-full h-1.5 rounded-full bg-page overflow-hidden">
                <div className="h-full brand-gradient" style={{ width: displayedTotalLeads > 0 ? '100%' : '0%' }} />
              </div>
            </article>

            <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col justify-between gap-3">
              <span className="font-body text-body-sm text-muted">No Website — Ready to Pitch</span>
              <span className="font-mono text-stat text-accent-amber tabular-nums">
                {displayedNoWebCount.toLocaleString()}
              </span>
              <div className="w-full h-1.5 rounded-full bg-page overflow-hidden">
                <div className="h-full bg-accent-amber" style={{ width: `${noWebPercent}%` }} />
              </div>
            </article>

            <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col justify-between gap-3">
              <span className="font-body text-body-sm text-muted">Emails Found</span>
              <span className="font-mono text-stat text-accent-green tabular-nums">
                {displayedEmailCount.toLocaleString()}
              </span>
              <div className="w-full h-1.5 rounded-full bg-page overflow-hidden">
                <div className="h-full bg-accent-green" style={{ width: `${emailPercent}%` }} />
              </div>
            </article>

            <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col justify-between gap-3">
              <span className="font-body text-body-sm text-muted">Have a reachable website</span>
              <span className="font-mono text-stat text-accent-blue tabular-nums">
                {displayedTotalLeads > 0 ? `${hasWebsitePercent}%` : '—'}
              </span>
              <div className="w-full h-1.5 rounded-full bg-page overflow-hidden">
                <div
                  className="h-full brand-gradient"
                  style={{ width: `${hasWebsitePercent}%` }}
                />
              </div>
            </article>
          </div>
        </section>

        {/* 5. LIVE LEADS FEED */}
        <section id="leads" aria-labelledby="feed-heading" className="dash-later dl-4 flex flex-col gap-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-3">
                <h2 id="feed-heading" className="font-headline text-h2 text-ink">
                  Your leads
                </h2>
                {isScraping && (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-accent-red-bg text-live-red font-mono text-label-xs">
                    <span className="w-2 h-2 rounded-full bg-live-red animate-pulse" />
                    <span>LIVE</span>
                  </span>
                )}
                <span className="px-2.5 py-0.5 rounded-sm bg-page border border-hairline font-mono text-label-xs text-muted">
                  {isPreviewData ? 'SAMPLE DATA' : 'SAVED RESULTS'}
                </span>
              </div>
              <p className="font-body text-body-md text-muted">
                Newest first. Every lead shows the website check, email and SEO score where we could
                get them.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  exportLeadsToCsv(filteredLeads, 'leadpulse-feed.csv');
                  onToast(`Exported ${filteredLeads.length} filtered leads to CSV`);
                }}
                className="px-3.5 py-2 rounded-sm bg-card border border-hairline text-ink font-body text-body-sm hover:border-brand-blue cursor-pointer whitespace-nowrap"
              >
                Download shown leads (CSV)
              </button>
              <button
                type="button"
                onClick={async () => {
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
                className="px-3.5 py-2 rounded-sm bg-card border border-hairline text-ink font-body text-body-sm hover:border-brand-blue cursor-pointer whitespace-nowrap"
              >
                Download Excel (XLSX)
              </button>
              <button
                type="button"
                onClick={async () => {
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
                className="px-4 py-2 rounded-sm brand-gradient-btn text-card font-body text-body-sm font-semibold cursor-pointer whitespace-nowrap"
              >
                Download all leads (CSV)
              </button>
              <button
                type="button"
                onClick={async () => {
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
                className="px-3.5 py-2 rounded-sm bg-card border border-hairline text-ink font-body text-body-sm font-semibold hover:border-brand-blue cursor-pointer whitespace-nowrap"
              >
                Download JSON
              </button>
            </div>
          </div>

          <p className="font-body text-label-xs text-muted -mt-1">
            Excel is the best file for pitching. CSV opens in any spreadsheet. JSON is for
            developers.
          </p>

          {/* Tabs + Search Field */}
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-1.5 bg-card border border-hairline rounded-md p-1">
              {(
                [
                  { key: 'all', label: 'All leads' },
                  ...(!pendingStartPrompt && hasWebsiteIntel
                    ? [
                        {
                          key: 'matched' as const,
                          label: `Matched to prompt (${intelCounts.matched})`,
                        },
                        ...(intelCounts.bonus > 0
                          ? [
                              {
                                key: 'bonus' as const,
                                label: `Bonus — not sure (${intelCounts.bonus})`,
                              },
                            ]
                          : []),
                      ]
                    : []),
                  { key: 'noweb', label: 'No Website' },
                  { key: 'email', label: 'With Email' },
                  { key: 'hot', label: 'High priority' },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setFilterMode(tab.key)}
                  className={`px-3.5 py-1.5 rounded-sm font-body text-body-sm cursor-pointer transition-colors whitespace-nowrap ${
                    filterMode === tab.key
                      ? 'bg-ink text-card'
                      : 'text-muted hover:text-ink'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="relative w-full sm:w-72 flex items-center">
              <span
                className="material-symbols-outlined text-[18px] text-muted absolute left-3 pointer-events-none"
                aria-hidden="true"
              >
                search
              </span>
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search business, area or category"
                aria-label="Search business, area or category"
                className="w-full pl-9 pr-3 py-2 rounded-sm bg-card border border-hairline text-ink font-body text-body-sm placeholder:text-muted focus:border-brand-blue focus:ring-0 focus:outline-none"
              />
            </div>
          </div>

          {hasWebsiteIntel && (
            <p className="font-body text-label-xs text-muted -mt-1">
              “Matched to prompt” means the condition was confirmed on the website.
              {intelCounts.bonus > 0
                ? ' Bonus leads are extra and are not counted in your limit.'
                : ''}
            </p>
          )}

          {/* Lead Cards List */}
          <div id="lead-cards-list" className="flex flex-col gap-3">
            {isScraping ? (
              Array.from({ length: 4 }).map((_, i) => (
                <div
                  key={`skeleton-${i}`}
                  className="bg-card border border-hairline rounded-lg px-5 py-4 h-20 animate-pulse flex items-center justify-between"
                >
                  <div className="flex items-center gap-4">
                    <div className="w-11 h-11 rounded-md bg-hairline" />
                    <div className="flex flex-col gap-2">
                      <div className="w-48 h-4 rounded bg-hairline" />
                      <div className="w-32 h-3 rounded bg-hairline" />
                    </div>
                  </div>
                  <div className="w-40 h-6 rounded-full bg-hairline" />
                </div>
              ))
            ) : filteredLeads.length === 0 ? (
              <div className="bg-card border border-hairline rounded-lg p-8 text-center flex flex-col items-center gap-3">
                <p className="font-headline text-card-title text-ink">
                  {currentJob.leads.length === 0
                    ? 'No businesses found for this search'
                    : 'No leads match the current filter'}
                </p>
                <p className="font-body text-body-sm text-muted">
                  {currentJob.leads.length === 0
                    ? 'Try a broader location or different business category in the prompt box above.'
                    : 'Try clearing your search query or switching back to All Leads.'}
                </p>
                {currentJob.leads.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setFilterMode('all');
                      setSearchQuery('');
                    }}
                    className="px-4 py-2 rounded-full bg-ink text-card font-body text-body-sm font-semibold cursor-pointer"
                  >
                    Reset filters
                  </button>
                )}
              </div>
            ) : (
              filteredLeads.map((item) => (
                <article
                  key={item.id}
                  className="bg-card border border-hairline rounded-lg px-5 py-4 flex flex-wrap items-center justify-between gap-4"
                >
                  <div className="flex items-center gap-4 min-w-0">
                    <div
                      className={`w-11 h-11 rounded-md ${item.tileBg} font-headline text-label-sm flex items-center justify-center shrink-0`}
                    >
                      {item.initials}
                    </div>
                    <div className="flex flex-col gap-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-headline text-card-title text-ink">{item.name}</h3>
                        <span className="inline-flex items-center gap-1 font-mono text-label-xs text-ink tabular-nums">
                          <span
                            className="material-symbols-outlined text-[15px] text-star-gold"
                            style={{ fontVariationSettings: "'FILL' 1" }}
                            aria-hidden="true"
                          >
                            star
                          </span>
                          <span title="Google rating out of 5">{item.rating} / 5</span>
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-3 font-body text-body-sm text-muted">
                        <span>{item.area}</span>
                        <span className="font-mono tabular-nums">{item.phone}</span>
                      </div>
                      {item.websiteIntel && item.websiteIntel.evidence.length > 0 && (() => {
                        const cleanEvidence = item.websiteIntel.evidence
                          .map(formatEvidenceForUser)
                          .filter(Boolean);
                        if (cleanEvidence.length === 0) return null;
                        return (
                          <p
                            className="font-body text-label-xs text-muted break-words max-w-2xl"
                            title={cleanEvidence.join(' • ')}
                          >
                            Proof from their website: {cleanEvidence.slice(0, 2).join(' · ')}
                          </p>
                        );
                      })()}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {item.websiteIntel && (
                      <>
                        {item.websiteIntel.status === 'matched' && (
                          <span className="px-2.5 py-0.5 rounded-full bg-accent-green-bg text-accent-green font-mono text-label-xs whitespace-nowrap">
                            Matched · {Math.round(item.websiteIntel.confidence * 100)}% sure
                          </span>
                        )}
                        {item.websiteIntel.status === 'uncertain' && (
                          <span className="px-2.5 py-0.5 rounded-full bg-accent-amber-bg text-accent-amber font-mono text-label-xs whitespace-nowrap">
                            Bonus · not sure
                          </span>
                        )}
                        {item.websiteIntel.status === 'unknown' && (
                          <span className="px-2.5 py-0.5 rounded-full bg-page border border-hairline text-muted font-mono text-label-xs whitespace-nowrap">
                            Bonus · couldn't check
                          </span>
                        )}
                        {item.websiteIntel.platform && item.websiteIntel.platform !== 'unknown' && (
                          <span className="px-2.5 py-0.5 rounded-full bg-page border border-hairline text-ink font-mono text-label-xs whitespace-nowrap">
                            Built with {item.websiteIntel.platform}
                          </span>
                        )}
                      </>
                    )}
                    {(() => {
                      const isUnreachable = item.websiteStatusLabel === 'Unreachable Website';
                      const isNoWebsite =
                        item.noWebsite ||
                        item.websiteStatusLabel === 'NO WEBSITE' ||
                        (!isUnreachable && !item.websiteUrl?.trim());
                      if (isNoWebsite) {
                        return (
                          <span className="px-2.5 py-0.5 rounded-full bg-accent-red-bg text-accent-red font-mono text-label-xs whitespace-nowrap">
                            NO WEBSITE
                          </span>
                        );
                      }
                      if (isUnreachable) {
                        return (
                          <span className="px-2.5 py-0.5 rounded-full bg-page border border-hairline text-muted font-mono text-label-xs whitespace-nowrap">
                            Unreachable Website
                          </span>
                        );
                      }
                      return (
                        <span className="px-2.5 py-0.5 rounded-full bg-accent-green-bg text-accent-green font-mono text-label-xs whitespace-nowrap">
                          Has website
                        </span>
                      );
                    })()}

                    {item.report && (
                      <span className="px-2.5 py-0.5 rounded-full bg-accent-amber-bg text-accent-amber font-mono text-label-xs whitespace-nowrap">
                        {item.report.seoHealthScore !== null
                          ? `SEO ${item.report.seoHealthScore}/100`
                          : item.report.isJsRendered
                          ? 'SEO N/A (JS)'
                          : 'SEO N/A'}
                      </span>
                    )}

                    {item.email && (
                      <button
                        type="button"
                        onClick={() => handleCopyEmail(item.email!)}
                        title="Click to copy email"
                        className="px-2.5 py-0.5 rounded-full bg-accent-blue-bg text-accent-blue font-mono text-label-xs hover:opacity-85 cursor-pointer"
                      >
                        {item.email}
                      </button>
                    )}

                    {item.hot && (
                      <span className="px-2.5 py-0.5 rounded-full bg-accent-amber-bg text-accent-amber font-mono text-label-xs whitespace-nowrap">
                        HOT LEAD
                      </span>
                    )}

                    {!item.noWebsite && item.websiteUrl && (
                      <button
                        type="button"
                        disabled={downloadingPdfId === item.id}
                        onClick={() => handleDownloadLeadPdf(item)}
                        className="px-3 py-1 rounded-full bg-card border border-brand-blue text-brand-blue font-body text-label-xs font-semibold hover:bg-brand-blue hover:text-card inline-flex items-center gap-1 cursor-pointer whitespace-nowrap disabled:opacity-60"
                      >
                        {downloadingPdfId === item.id ? 'Building PDF...' : 'Download SEO PDF'}
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => onOpenLeadSeo(item)}
                      className="px-3 py-1 rounded-full bg-page border border-hairline text-ink font-body text-label-xs font-semibold hover:border-brand-blue inline-flex items-center cursor-pointer whitespace-nowrap"
                    >
                      View SEO report
                    </button>
                  </div>
                </article>
              ))
            )}
          </div>

          {(isPreviewData || (currentJob.leads.length > 0 && currentJob.totalLeads > currentJob.leads.length)) && (
            <div className="flex justify-center pt-1">
              <button
                type="button"
                disabled={isLoadingMore}
                onClick={handleLoadMore}
                className="px-5 py-2.5 rounded-full bg-card border border-hairline text-ink font-body text-body-sm font-semibold hover:border-brand-blue cursor-pointer disabled:opacity-60"
              >
                {isLoadingMore ? 'Loading more leads...' : 'Load more leads'}
              </button>
            </div>
          )}
        </section>

        {/* 7. FEATURE STRIP (4 ITEMS) */}
        <section
          aria-label="Platform capabilities"
          className="dash-later dl-6 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 items-stretch"
        >
          <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col gap-2">
            <span className="material-symbols-outlined text-[22px] text-brand-blue" aria-hidden="true">
              map
            </span>
            <h3 className="font-headline text-card-title text-ink">Google Maps Data</h3>
            <p className="font-body text-body-sm text-muted text-balance">
              Business name, Google rating, phone number and street address — collected for you.
            </p>
          </article>

          <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col gap-2">
            <span className="material-symbols-outlined text-[22px] text-brand-green" aria-hidden="true">
              travel_explore
            </span>
            <h3 className="font-headline text-card-title text-ink">Website Scan</h3>
            <p className="font-body text-body-sm text-muted text-balance">
              Spot missing or unreachable websites, see what each site is built on, and find public emails.
            </p>
          </article>

          <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col gap-2">
            <span className="material-symbols-outlined text-[22px] text-accent-amber" aria-hidden="true">
              speed
            </span>
            <h3 className="font-headline text-card-title text-ink">SEO Health Score</h3>
            <p className="font-body text-body-sm text-muted text-balance">
              Every website gets a 0–100 score (higher is better) so you can pitch the biggest fixes first.
            </p>
          </article>

          <article className="h-full bg-card border border-hairline rounded-lg p-5 flex flex-col gap-2">
            <span className="material-symbols-outlined text-[22px] text-brand-sky" aria-hidden="true">
              auto_awesome
            </span>
            <h3 className="font-headline text-card-title text-ink">Pitch ideas included</h3>
            <p className="font-body text-body-sm text-muted text-balance">
              Each SEO report includes a ready-to-use opener based on the website and its rating gap.
            </p>
          </article>
        </section>
      </main>

      {/* 8. FOOTER */}
      {/* Full-width wordmark band above the footer */}
      <WordmarkFooter />

      <footer className="mt-auto border-t border-hairline bg-card">
        <div className="max-w-[1180px] mx-auto px-6 py-6 flex flex-wrap items-center justify-between gap-4">
          <p className="font-body text-body-sm text-muted">
            LeadPulse — Google Maps lead generation, website scans and SEO audits.
          </p>
          <nav aria-label="Footer" className="flex items-center gap-6">
            <button
              type="button"
              onClick={() => document.getElementById('overview')?.scrollIntoView({ behavior: 'smooth' })}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Overview
            </button>
            <button
              type="button"
              onClick={() => document.getElementById('leads')?.scrollIntoView({ behavior: 'smooth' })}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Leads
            </button>
            <button
              type="button"
              onClick={() => onNavigate('pricing')}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Pricing
            </button>
          </nav>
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

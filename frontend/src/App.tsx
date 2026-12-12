import { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import {
  buildReportForLead,
  DEFAULT_APEX_REPORT,
  INITIAL_JOB,
} from './data/defaultData';
import {
  apiFetch,
  mapBackendLeadToUi,
  mapBackendSeoReportToUi,
  setAuthToken,
} from './utils/api';
import { getCachedSiteContent, loadSiteContent } from './utils/siteContent';

const AuthPage = lazy(() => import('./pages/AuthPage').then((m) => ({ default: m.AuthPage })));
const ContactPage = lazy(() => import('./pages/ContactPage').then((m) => ({ default: m.ContactPage })));
const CustomSeoAuditPage = lazy(() => import('./pages/CustomSeoAuditPage').then((m) => ({ default: m.CustomSeoAuditPage })));
const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const LandingPage = lazy(() => import('./pages/LandingPage').then((m) => ({ default: m.LandingPage })));
const PricingPage = lazy(() => import('./pages/PricingPage').then((m) => ({ default: m.PricingPage })));
const SeoReportPage = lazy(() => import('./pages/SeoReportPage').then((m) => ({ default: m.SeoReportPage })));
import {
  AppRoute,
  LeadItem,
  ScrapeJobSummary,
  SeoReportData,
  UserSession,
} from './types';

function routeToPath(
  nextRoute: AppRoute,
  options?: { section?: string; authMode?: 'login' | 'signup' }
): string {
  if (nextRoute === 'landing') return '/';
  if (nextRoute === 'login') {
    return options?.authMode === 'signup' ? '/signup' : '/login';
  }
  return `/${nextRoute}`;
}

function parseRouteFromLocation(): {
  route: AppRoute;
  authMode: 'login' | 'signup';
  section?: string;
} {
  const rawPath = (window.location.pathname || '/').replace(/\/+$/, '') || '/';
  const rawHash = (window.location.hash || '').replace(/^#/, '');
  const isOAuthHash = rawHash.includes('access_token=') || rawHash.includes('error_description=');

  // If Supabase OAuth redirected back to `/` with `#access_token=...`, route to AuthPage to complete exchange
  if (isOAuthHash) {
    return { route: 'login', authMode: 'login' };
  }

  // Clean path-based routes (no ugly # in URLs)
  if (rawPath === '/login') {
    const mode = window.location.search.includes('mode=signup') ? 'signup' : 'login';
    return { route: 'login', authMode: mode };
  }
  if (rawPath === '/signup' || rawPath === '/create-account') {
    return { route: 'login', authMode: 'signup' };
  }
  if (rawPath === '/dashboard') {
    const sec = !isOAuthHash && rawHash ? rawHash : undefined;
    if (rawHash && !isOAuthHash) {
      window.history.replaceState(null, '', '/dashboard');
    }
    return { route: 'dashboard', authMode: 'login', section: sec };
  }
  if (rawPath === '/pricing') {
    if (rawHash && !isOAuthHash) window.history.replaceState(null, '', '/pricing');
    return { route: 'pricing', authMode: 'login' };
  }
  if (rawPath === '/seo-audit') {
    if (rawHash && !isOAuthHash) window.history.replaceState(null, '', '/seo-audit');
    return { route: 'seo-audit', authMode: 'login' };
  }
  if (rawPath === '/seo-report') {
    if (rawHash && !isOAuthHash) window.history.replaceState(null, '', '/seo-report');
    return { route: 'seo-report', authMode: 'login' };
  }
  if (rawPath === '/contact') {
    if (rawHash && !isOAuthHash) window.history.replaceState(null, '', '/contact');
    return { route: 'contact', authMode: 'login' };
  }

  // Backward-compatible upgrade for legacy /#login, /#pricing, /#dashboard, /#top links
  if (rawPath === '/' && rawHash && !isOAuthHash) {
    if (rawHash.startsWith('login')) {
      const mode = rawHash.includes('mode=signup') ? 'signup' : 'login';
      window.history.replaceState(null, '', mode === 'signup' ? '/signup' : '/login');
      return { route: 'login', authMode: mode };
    }
    if (rawHash.startsWith('signup') || rawHash.startsWith('create-account')) {
      window.history.replaceState(null, '', '/signup');
      return { route: 'login', authMode: 'signup' };
    }
    if (rawHash.startsWith('dashboard')) {
      const [, sec] = rawHash.split(':');
      window.history.replaceState(null, '', '/dashboard');
      return { route: 'dashboard', authMode: 'login', section: sec };
    }
    if (rawHash.startsWith('pricing')) {
      window.history.replaceState(null, '', '/pricing');
      return { route: 'pricing', authMode: 'login' };
    }
    if (rawHash.startsWith('seo-audit')) {
      window.history.replaceState(null, '', '/seo-audit');
      return { route: 'seo-audit', authMode: 'login' };
    }
    if (rawHash.startsWith('seo-report')) {
      window.history.replaceState(null, '', '/seo-report');
      return { route: 'seo-report', authMode: 'login' };
    }
    if (rawHash.startsWith('contact')) {
      window.history.replaceState(null, '', '/contact');
      return { route: 'contact', authMode: 'login' };
    }
    // Clean up any stray anchor hashes like #top, #features, #how-it-works
    window.history.replaceState(null, '', '/');
  }

  return { route: 'landing', authMode: 'login' };
}

const SELECTED_JOB_STORAGE_KEY = 'leadpulse_selected_job_id';

const EMPTY_READY_JOB: ScrapeJobSummary = {
  id: 'ready_empty',
  prompt: '',
  locationLabel: 'No active search yet — enter a prompt above',
  totalLeads: 0,
  noWebsiteCount: 0,
  emailsFoundCount: 0,
  accuracyPercent: 0,
  createdAt: 'Ready',
  leads: [],
};

function readSavedJobId(): string | null {
  try {
    const saved = sessionStorage.getItem(SELECTED_JOB_STORAGE_KEY);
    return saved && saved !== INITIAL_JOB.id && saved !== EMPTY_READY_JOB.id ? saved : null;
  } catch {
    return null;
  }
}

function persistSelectedJobId(jobId: string | null): void {
  try {
    if (jobId && jobId !== INITIAL_JOB.id && jobId !== EMPTY_READY_JOB.id) {
      sessionStorage.setItem(SELECTED_JOB_STORAGE_KEY, jobId);
    } else {
      sessionStorage.removeItem(SELECTED_JOB_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export default function App() {
  const initialParsed = parseRouteFromLocation();

  const [route, setRoute] = useState<AppRoute>(initialParsed.route);
  const [authMode, setAuthMode] = useState<'login' | 'signup'>(initialParsed.authMode);

  const [session, setSession] = useState<UserSession | null>(() => {
    try {
      const saved = localStorage.getItem('leadpulse_session');
      return saved ? (JSON.parse(saved) as UserSession) : null;
    } catch {
      return null;
    }
  });

  const [credits, setCredits] = useState<number>(() => {
    try {
      const saved = localStorage.getItem('leadpulse_session');
      if (saved) {
        const parsed = JSON.parse(saved) as UserSession;
        if (typeof parsed.credits === 'number') return parsed.credits;
      }
    } catch {
      // ignore
    }
    return 2450;
  });

  const initialJobSeed = session ? EMPTY_READY_JOB : INITIAL_JOB;
  const [jobHistory, setJobHistory] = useState<ScrapeJobSummary[]>([initialJobSeed]);
  const [currentJobId, setCurrentJobId] = useState<string>(initialJobSeed.id);
  // Tracks the job the dashboard is currently streaming, so sidebar / stop / live
  // leads all resolve to the right job even before it lands in jobHistory.
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJobPrompt, setActiveJobPrompt] = useState('');
  const [activeReport, setActiveReport] = useState<SeoReportData>(() => {
    try {
      const saved = sessionStorage.getItem('leadpulse_active_seo_report');
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed && typeof parsed === 'object' && parsed.businessName) {
          return parsed as SeoReportData;
        }
      }
    } catch {
      // ignore storage errors
    }
    return DEFAULT_APEX_REPORT;
  });

  useEffect(() => {
    try {
      if (activeReport && activeReport.businessName && activeReport !== DEFAULT_APEX_REPORT) {
        sessionStorage.setItem('leadpulse_active_seo_report', JSON.stringify(activeReport));
      }
    } catch {
      // ignore storage errors
    }
  }, [activeReport]);
  const [recentAudits, setRecentAudits] = useState<SeoReportData[]>([]);

  // No seeded demo notifications: the bell only shows activity from this workspace.
  const [notifications, setNotifications] = useState<
    { id: string; title: string; time: string; unread: boolean }[]
  >([]);

  const [toastMessage, setToastMessage] = useState<string | null>(null);

  // Public copy edited from the admin console (#site content). Pages keep their
  // own defaults, so this only ever overrides text the admin actually changed.
  const [siteContent, setSiteContent] = useState<Record<string, string | boolean>>(() =>
    getCachedSiteContent()
  );

  useEffect(() => {
    loadSiteContent().then(setSiteContent);
  }, []);

  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
  }, []);

  useEffect(() => {
    if (!toastMessage) return;
    const timer = setTimeout(() => setToastMessage(null), 2600);
    return () => clearTimeout(timer);
  }, [toastMessage]);

  useEffect(() => {
    const onLocationChange = () => {
      const parsed = parseRouteFromLocation();
      setRoute(parsed.route);
      setAuthMode(parsed.authMode);
    };
    window.addEventListener('popstate', onLocationChange);
    window.addEventListener('hashchange', onLocationChange);
    return () => {
      window.removeEventListener('popstate', onLocationChange);
      window.removeEventListener('hashchange', onLocationChange);
    };
  }, []);

  const navigate = useCallback(
    (
      nextRoute: AppRoute,
      options?: { section?: string; authMode?: 'login' | 'signup' }
    ) => {
      if (options?.authMode) {
        setAuthMode(options.authMode);
      }
      setRoute(nextRoute);

      const nextPath = routeToPath(nextRoute, options);
      if (window.location.pathname + window.location.hash !== nextPath) {
        window.history.pushState(null, '', nextPath);
      }

      if (options?.section) {
        setTimeout(() => {
          const el = document.getElementById(options.section!);
          if (el) {
            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          } else {
            window.scrollTo({ top: 0, behavior: 'smooth' });
          }
        }, 60);
      } else {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
    },
    []
  );

  const realJobs = jobHistory.filter((j) => j.id !== INITIAL_JOB.id && j.id !== EMPTY_READY_JOB.id);
  const currentJob =
    jobHistory.find((j) => j.id === currentJobId) ||
    (activeJobId
      ? {
          id: activeJobId,
          prompt: activeJobPrompt,
          locationLabel: activeJobPrompt || 'Live job',
          totalLeads: 0,
          noWebsiteCount: 0,
          emailsFoundCount: 0,
          accuracyPercent: 95,
          createdAt: 'Just now',
          leads: [],
        }
      : undefined) ||
    realJobs[0] ||
    INITIAL_JOB;
  const isPreviewData = currentJob.id === INITIAL_JOB.id && realJobs.length === 0;

  useEffect(() => {
    if (currentJobId && currentJobId !== INITIAL_JOB.id && currentJobId !== EMPTY_READY_JOB.id) {
      persistSelectedJobId(currentJobId);
    }
  }, [currentJobId]);

  const hydrateJobLeads = useCallback(async (jobId: string) => {
    if (!jobId || jobId === INITIAL_JOB.id) return;
    try {
      const res = await apiFetch(`/api/scrape/download/${encodeURIComponent(jobId)}?format=json`);
      if (!res.ok) return;
      const rawLeads = await res.json();
      if (!Array.isArray(rawLeads)) return;
      const uiLeads = rawLeads.map((l, idx) => mapBackendLeadToUi(l, idx));
      setJobHistory((prev) =>
        prev.map((j) =>
          j.id === jobId
            ? {
                ...j,
                leads: uiLeads,
                totalLeads: uiLeads.length,
                noWebsiteCount: uiLeads.filter((x) => x.noWebsite).length,
                emailsFoundCount: uiLeads.filter((x) => Boolean(x.email)).length,
              }
            : j
        )
      );
    } catch {
      // keep the summary row when the export endpoint is unreachable
    }
  }, []);

  const refreshQuotaAndHistory = useCallback(async () => {
    try {
      const qRes = await apiFetch('/api/quota');
      if (qRes.ok) {
        const qData = await qRes.json();
        if (typeof qData.remaining === 'number') {
          setCredits(qData.remaining);
          setSession((prev) => {
            if (!prev) return prev;
            const updated = { ...prev, credits: qData.remaining };
            try {
              localStorage.setItem('leadpulse_session', JSON.stringify(updated));
            } catch {
              // ignore
            }
            return updated;
          });
        }
      }
    } catch {
      // ignore offline quota check
    }
    try {
      const aRes = await apiFetch('/api/scrape/active');
      if (aRes.ok) {
        const aData = await aRes.json();
        if (aData?.job?.job_id) {
          setActiveJobId(String(aData.job.job_id));
          setActiveJobPrompt(String(aData.job.prompt || ''));
        }
      }
    } catch {
      // ignore offline active job check
    }
    try {
      const hRes = await apiFetch('/api/scrape/history');
      if (hRes.ok) {
        const hData = await hRes.json();
        const rawJobs = Array.isArray(hData.jobs) ? hData.jobs : [];
        if (rawJobs.length > 0) {
          const mapped: ScrapeJobSummary[] = rawJobs.map((j: Record<string, any>) => ({
            id: j.job_id,
            prompt: j.prompt || j.keyword || 'Saved Scrape Job',
            locationLabel: j.keyword || j.prompt || 'Saved Job',
            totalLeads: Number(j.leads_count || 0),
            noWebsiteCount: 0,
            emailsFoundCount: 0,
            accuracyPercent: 0,
            createdAt: j.created_at
              ? new Date(j.created_at).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
              : 'Recent',
            leads: [],
          }));
          setJobHistory((prev) => {
            const existingMap = new Map(prev.map((p) => [p.id, p]));
            const merged = mapped.map((m) => {
              const old = existingMap.get(m.id);
              return old && old.leads.length > 0
                ? { ...m, leads: old.leads, totalLeads: old.totalLeads, noWebsiteCount: old.noWebsiteCount, emailsFoundCount: old.emailsFoundCount }
                : m;
            });
            return merged;
          });
          // Restore the last selected real job from sessionStorage if it exists in history,
          // otherwise select the newest saved job and hydrate its leads.
          const savedJobId = readSavedJobId();
          const restored = savedJobId ? mapped.find((m) => m.id === savedJobId) : undefined;
          const targetJob = restored || mapped[0];
          if (targetJob && targetJob.id !== INITIAL_JOB.id) {
            setCurrentJobId((prev) => {
              if (
                prev &&
                prev !== INITIAL_JOB.id &&
                prev !== EMPTY_READY_JOB.id &&
                mapped.some((m) => m.id === prev)
              ) {
                return prev;
              }
              return targetJob.id;
            });
            void hydrateJobLeads(targetJob.id);
          }
        }
      }
    } catch {
      // ignore offline history check
    }
  }, [hydrateJobLeads]);

  useEffect(() => {
    refreshQuotaAndHistory();
  }, [refreshQuotaAndHistory]);

  const handleAuthenticate = (newSession: UserSession, message: string) => {
    setSession(newSession);
    setCredits(newSession.credits);
    try {
      localStorage.setItem('leadpulse_session', JSON.stringify(newSession));
    } catch {
      // ignore storage errors
    }
    showToast(message);
    refreshQuotaAndHistory();
    navigate('dashboard');
  };

  const handleSignOut = () => {
    setAuthToken(null);
    setSession(null);
    setCredits(25);
    persistSelectedJobId(null);
    try {
      localStorage.removeItem('leadpulse_session');
    } catch {
      // ignore
    }
    refreshQuotaAndHistory();
    showToast('Signed out of LeadPulse');
    navigate('landing');
  };

  const handleJobCreated = (job: ScrapeJobSummary, creditsCost: number) => {
    setJobHistory((prev) => [
      job,
      ...prev.filter((j) => j.id !== job.id && j.id !== EMPTY_READY_JOB.id),
    ]);
    setCurrentJobId(job.id);
    persistSelectedJobId(job.id);
    setCredits((prev) => {
      const next = Math.max(0, prev - creditsCost);
      if (session) {
        const updated = { ...session, credits: next };
        setSession(updated);
        try {
          localStorage.setItem('leadpulse_session', JSON.stringify(updated));
        } catch {
          // ignore
        }
      }
      return next;
    });
    setNotifications((prev) => [
      {
        id: `notif-${Date.now()}`,
        title: `${job.locationLabel} finished — ${job.totalLeads.toLocaleString()} leads found`,
        time: 'Just now',
        unread: true,
      },
      ...prev,
    ]);
  };

  const handleAppendLeads = useCallback((moreLeads: LeadItem[], jobId?: string) => {
    const targetId = jobId || activeJobId || currentJob.id;
    setJobHistory((prev) =>
      prev.map((job) => {
        if (job.id !== targetId) return job;
        const indexById = new Map<string, number>();
        const leads = [...job.leads];
        leads.forEach((l, i) => indexById.set(l.id, i));
        for (const incoming of moreLeads) {
          const existingIdx = indexById.get(incoming.id);
          if (existingIdx !== undefined) {
            leads[existingIdx] = incoming;
          } else {
            indexById.set(incoming.id, leads.length);
            leads.push(incoming);
          }
        }
        return {
          ...job,
          leads,
          totalLeads: leads.length,
          noWebsiteCount: leads.filter((l) => l.noWebsite).length,
          emailsFoundCount: leads.filter((l) => Boolean(l.email)).length,
        };
      })
    );
  }, [activeJobId, currentJob.id]);

  const handleReplaceLeads = useCallback((jobId: string, finalLeads: LeadItem[]) => {
    const dedupedMap = new Map<string, LeadItem>();
    for (const lead of finalLeads) {
      dedupedMap.set(lead.id, lead);
    }
    const leads = Array.from(dedupedMap.values());
    setJobHistory((prev) =>
      prev.map((job) =>
        job.id === jobId
          ? {
              ...job,
              leads,
              totalLeads: leads.length,
              noWebsiteCount: leads.filter((l) => l.noWebsite).length,
              emailsFoundCount: leads.filter((l) => Boolean(l.email)).length,
            }
          : job
      )
    );
  }, []);

  const handleActiveJobChange = useCallback((jobId: string | null, prompt: string) => {
    setActiveJobId(jobId);
    if (jobId) {
      setActiveJobPrompt(prompt);
      setCurrentJobId(jobId);
    }
  }, []);

  const handleOpenLeadSeo = async (lead: LeadItem) => {
    if (lead.report) {
      setActiveReport(lead.report);
      navigate('seo-report');
      return;
    }
    if (!lead.noWebsite && lead.websiteUrl) {
      showToast(`Running Basic SEO Audit for ${lead.name}...`);
      try {
        const res = await apiFetch('/api/seo-audit/company', {
          method: 'POST',
          body: JSON.stringify({
            job_id: currentJob.id !== INITIAL_JOB.id ? currentJob.id : undefined,
            place_id: lead.id,
            url: lead.websiteUrl,
            business_name: lead.name,
            category: lead.category,
            city: lead.area,
            phone: lead.phone !== '—' ? lead.phone : undefined,
            rating: Number.isFinite(Number(lead.rating)) ? Number(lead.rating) : undefined,
            reviews_count: lead.reviewsCount,
            run_pagespeed: false,
            run_open_pagerank: false,
            run_ai_report: false,
          }),
        });
        if (res.ok) {
          const data = await res.json();
          const mapped = mapBackendSeoReportToUi(data.seo_report, {
            id: lead.id,
            businessName: lead.name,
            location: lead.area,
            phone: lead.phone,
            rating: lead.rating,
            reviewsCount: lead.reviewsCount,
            aiReport: data.ai_report,
          });
          setJobHistory((prev) =>
            prev.map((job) =>
              job.id === currentJob.id
                ? {
                    ...job,
                    leads: job.leads.map((l) =>
                      l.id === lead.id
                        ? { ...l, seoScore: mapped.seoHealthScore, priority: mapped.priority, report: mapped }
                        : l
                    ),
                  }
                : job
            )
          );
          setActiveReport(mapped);
          navigate('seo-report');
          return;
        }
      } catch {
        // fall through to local fallback
      }
    }
    const report = buildReportForLead(lead);
    setActiveReport(report);
    navigate('seo-report');
  };

  const handleUpdateReport = (updated: SeoReportData) => {
    setActiveReport(updated);
    setRecentAudits((prev) =>
      prev.map((r) => (r.id === updated.id ? updated : r))
    );
    setJobHistory((prev) =>
      prev.map((job) => ({
        ...job,
        leads: job.leads.map((lead) =>
          lead.name === updated.businessName ? { ...lead, report: updated } : lead
        ),
      }))
    );
  };

  const handleAuditCompleted = (report: SeoReportData) => {
    setActiveReport(report);
    setRecentAudits((prev) => [report, ...prev]);
    setNotifications((prev) => [
      {
        id: `notif-${Date.now()}`,
        title: `SEO Audit ready for ${report.businessName} (${report.seoHealthScore}/100)`,
        time: 'Just now',
        unread: true,
      },
      ...prev,
    ]);
    navigate('seo-report');
  };

  const handleUpgradePlan = (plan: 'Starter' | 'Pro' | 'Premium', bonusCredits: number) => {
    setCredits((prev) => {
      const next = plan === 'Starter' ? Math.max(prev, 50) : prev + bonusCredits;
      const baseSession: UserSession = session || {
        name: 'Imran Siddiqui',
        agencyName: 'Northbridge Digital',
        email: 'imran@northbridgedigital.co.uk',
        initials: 'IS',
        plan,
        credits: next,
      };
      const updated = { ...baseSession, plan, credits: next };
      setSession(updated);
      try {
        localStorage.setItem('leadpulse_session', JSON.stringify(updated));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const handleMarkNotificationsRead = () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, unread: false })));
  };

  return (
    <>
      <Suspense
        fallback={
          <div className="min-h-screen bg-page flex items-center justify-center">
            <div className="w-6 h-6 rounded-full border-2 border-brand-blue border-t-transparent animate-spin" />
          </div>
        }
      >
        {route === 'landing' && (
          <LandingPage onNavigate={navigate} siteContent={siteContent} />
        )}

      {route === 'contact' && (
        <ContactPage onNavigate={navigate} onToast={showToast} siteContent={siteContent} />
      )}

      {route === 'login' && (
        <AuthPage
          initialMode={authMode}
          onNavigate={(r) => navigate(r)}
          onAuthenticate={handleAuthenticate}
          onToast={showToast}
        />
      )}

      {route === 'pricing' && (
        <PricingPage
          onNavigate={navigate}
          session={session}
          credits={credits}
          notifications={notifications}
          onMarkNotificationsRead={handleMarkNotificationsRead}
          onSignOut={handleSignOut}
          onUpgradePlan={handleUpgradePlan}
          onToast={showToast}
          siteContent={siteContent}
        />
      )}

      {route === 'dashboard' && (
        <DashboardPage
          onNavigate={navigate}
          session={session}
          credits={credits}
          notifications={notifications}
          onMarkNotificationsRead={handleMarkNotificationsRead}
          onSignOut={handleSignOut}
          currentJob={currentJob}
          jobHistory={jobHistory}
          isPreviewData={isPreviewData}
          onSelectJob={async (jobId) => {
            setCurrentJobId(jobId);
            persistSelectedJobId(jobId);
            const target = jobHistory.find((j) => j.id === jobId);
            if (target && target.leads.length === 0) {
              await hydrateJobLeads(jobId);
            }
            showToast('Loaded saved job results');
          }}
          onJobCreated={handleJobCreated}
          onAppendLeads={handleAppendLeads}
          onReplaceLeads={handleReplaceLeads}
          onRefreshQuota={refreshQuotaAndHistory}
          onHydrateJob={hydrateJobLeads}
          activeJobId={activeJobId}
          onActiveJobChange={handleActiveJobChange}
          onOpenLeadSeo={handleOpenLeadSeo}
          onUpgradePlan={handleUpgradePlan}
          onToast={showToast}
        />
      )}

      {route === 'seo-audit' && (
        <CustomSeoAuditPage
          onNavigate={navigate}
          session={session}
          credits={credits}
          notifications={notifications}
          onMarkNotificationsRead={handleMarkNotificationsRead}
          onSignOut={handleSignOut}
          recentAudits={recentAudits}
          onAuditCompleted={handleAuditCompleted}
          onOpenExistingReport={(report) => {
            setActiveReport(report);
            navigate('seo-report');
          }}
          onToast={showToast}
        />
      )}

      {route === 'seo-report' && (
        <SeoReportPage
          report={activeReport}
          onNavigate={navigate}
          session={session}
          credits={credits}
          notifications={notifications}
          onMarkNotificationsRead={handleMarkNotificationsRead}
          onSignOut={handleSignOut}
          onUpdateReport={handleUpdateReport}
          onToast={showToast}
        />
      )}
      </Suspense>

      {/* Global Toast Feedback */}
      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-5 py-2.5 rounded-full bg-charcoal-cta text-cream-light font-sans text-body-sm font-semibold shadow-lg whitespace-nowrap"
        >
          {toastMessage}
        </div>
      )}
    </>
  );
}

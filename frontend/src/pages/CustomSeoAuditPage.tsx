import React, { useEffect, useState } from 'react';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { WordmarkFooter } from '../components/WordmarkFooter';
import { AppRoute, SeoReportData, UserSession } from '../types';
import { apiFetch, extractApiError, mapBackendSeoReportToUi, readJson } from '../utils/api';

interface CustomSeoAuditPageProps {
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
  session: UserSession | null;
  credits: number;
  notifications: { id: string; title: string; time: string; unread: boolean }[];
  onMarkNotificationsRead: () => void;
  onSignOut: () => void;
  recentAudits: SeoReportData[];
  onAuditCompleted: (report: SeoReportData) => void;
  onOpenExistingReport: (report: SeoReportData) => void;
  onToast: (message: string) => void;
}

export const CustomSeoAuditPage: React.FC<CustomSeoAuditPageProps> = ({
  onNavigate,
  session,
  credits,
  notifications,
  onMarkNotificationsRead,
  onSignOut,
  recentAudits,
  onAuditCompleted,
  onOpenExistingReport,
  onToast,
}) => {
  // Entrance choreography (same language as the dashboard prompt card):
  // dark veil → the glowing audit card settles → veil lifts → the page loads in
  // a wave, with the title and pipeline steps arriving one after another.
  const [entranceStage, setEntranceStage] = useState<'dark' | 'revealing' | 'done'>(() => {
    try {
      return sessionStorage.getItem('lp_seo_seen') ? 'done' : 'dark';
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
      sessionStorage.setItem('lp_seo_seen', '1');
    } catch {
      // ignore
    }
    const t1 = window.setTimeout(() => setEntranceStage('revealing'), 450);
    const t2 = window.setTimeout(() => setEntranceStage('done'), 850);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [entranceStage]);

  // Failsafe: if the staged entrance ever fails to run (throttled tab, blocked
  // animations), drop the animation styles so the page can never stay hidden.
  const [entranceDone, setEntranceDone] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setEntranceDone(true), 5200);
    return () => window.clearTimeout(timer);
  }, []);

  const [targetUrl, setTargetUrl] = useState('');
  const [businessName, setBusinessName] = useState('');
  const [category, setCategory] = useState('');
  const [market, setMarket] = useState('');
  const [competitors, setCompetitors] = useState('');
  const [showCompetitors, setShowCompetitors] = useState(false);
  const [depthMode, setDepthMode] = useState<'quick' | 'deep'>('quick');
  const [runPageSpeed, setRunPageSpeed] = useState(false);
  const [runOpenPageRank, setRunOpenPageRank] = useState(false);
  const [runAiReport, setRunAiReport] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [activeStep, setActiveStep] = useState<number>(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUrl = targetUrl.trim();
    if (!cleanUrl) {
      onToast('Please enter a Target URL, e.g. acme.com');
      document.getElementById('audit-target-url')?.focus();
      return;
    }

    setErrorMsg(null);
    setIsRunning(true);
    setActiveStep(1);
    onToast(
      `Starting ${depthMode === 'quick' ? 'Quick' : 'Deep'} SEO Audit for ${cleanUrl}`
    );

    const stepTimer1 = setTimeout(() => setActiveStep(2), 900);
    const stepTimer2 = setTimeout(() => setActiveStep(3), 1800);

    try {
      const res = await apiFetch('/api/seo-audit/company', {
        method: 'POST',
        body: JSON.stringify({
          url: cleanUrl.startsWith('http') ? cleanUrl : `https://${cleanUrl}`,
          business_name: businessName.trim() || undefined,
          category: category.trim() || undefined,
          city: market.trim() || undefined,
          run_pagespeed: runPageSpeed,
          run_open_pagerank: runOpenPageRank,
          run_ai_report: runAiReport,
        }),
      });

      const data = await readJson<Record<string, any>>(res, 'SEO audit failed');
      if (!res.ok) {
        throw new Error(extractApiError(data, 'Failed to complete SEO audit.'));
      }

      setActiveStep(4);
      clearTimeout(stepTimer1);
      clearTimeout(stepTimer2);
      const mapped = mapBackendSeoReportToUi(data.seo_report, {
        businessName: businessName.trim() || cleanUrl,
        location: market.trim(),
        depthMode,
        aiReport: data.ai_report,
      });
      onAuditCompleted(mapped);
    } catch (err) {
      clearTimeout(stepTimer1);
      clearTimeout(stepTimer2);
      const msg = err instanceof Error ? err.message : 'Unable to run SEO audit.';
      setErrorMsg(msg);
      onToast(msg);
      setActiveStep(0);
    } finally {
      setIsRunning(false);
    }
  };

  const pipelineSteps = [
    {
      step: 'STEP 01',
      title: 'Crawl & Index',
      desc: 'Checks robots.txt, sitemap, canonicals, redirects, and 404 links.',
    },
    {
      step: 'STEP 02',
      title: 'Rule Engine',
      desc: 'Audits meta titles, descriptions, H1 hierarchy, image alt, and SSL.',
    },
    {
      step: 'STEP 03',
      title: 'Core Web Vitals',
      desc: 'Google PageSpeed v5 lab data for LCP, CLS, INP, and mobile rendering.',
    },
    {
      step: 'STEP 04',
      title: 'Simple A–F grade',
      desc: 'An easy-to-explain grade, the top 3 fixes, and a branded PDF with your agency name & colors.',
    },
  ];

  return (
    <div
      className={`bg-page text-ink font-body antialiased min-h-screen flex flex-col overflow-x-clip ${
        entranceDone ? 'sa-finished' : ''
      }`}
    >
      <WorkspaceHeader
        activeRoute="seo-audit"
        onNavigate={onNavigate}
        session={session}
        credits={credits}
        notifications={notifications}
        onMarkNotificationsRead={onMarkNotificationsRead}
        onSignOut={onSignOut}
      />

      {/* MAIN WORKSPACE */}
      <main id="top" className="flex-1 w-full max-w-[1180px] mx-auto px-6 py-12 flex flex-col gap-8">
        {/* BREADCRUMB & PAGE TITLE */}
        <section className="flex flex-col gap-2">
          <div className="flex items-center gap-2 font-mono text-label-xs text-muted uppercase tracking-wider">
            <span>SEO CHECK</span>
            <span>/</span>
            <span className="text-ink font-semibold">NEW CHECK</span>
          </div>
          <h1 className="sa-seq sa-d6 font-headline text-hero text-ink">Check any website’s SEO</h1>
          <p className="font-body text-body-lg text-muted max-w-3xl">
            Enter a website to get a simple A–F grade and a 0–100 health score, the top fixes and a
            competitor benchmark (Quick: about 30–90s · Deep: about 2–3 min).
          </p>
        </section>

        {/* AUDIT FORM CARD */}
        <div className="dash-spot-wrap w-full">
          <div aria-hidden="true" className="dash-spot-glow" />
          {entranceStage !== 'done' && (
            <div
              aria-hidden="true"
              className={`dash-ring sa-ring${entranceStage === 'revealing' ? ' is-fading' : ''}`}
            />
          )}
          <section
            aria-label="Custom website SEO audit form"
            className="dash-hero-card relative z-10 w-full bg-card border border-hairline rounded-lg p-6 flex flex-col gap-5"
          >
            <form id="custom-seo-form" onSubmit={handleSubmit} className="flex flex-col gap-5">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-4">
                <div className="sa-seq sa-d1 lg:col-span-4 flex flex-col gap-1.5">
                  <label htmlFor="audit-target-url" className="font-mono text-label-xs text-muted uppercase">
                    TARGET URL <span className="text-accent-red">*</span>
                  </label>
                  <div className="flex items-center gap-2 px-3.5 py-2.5 rounded-sm bg-page border border-hairline focus-within:border-brand-blue">
                    <span className="material-symbols-outlined text-[18px] text-muted shrink-0" aria-hidden="true">
                      language
                    </span>
                    <input
                      id="audit-target-url"
                      type="text"
                      value={targetUrl}
                      onChange={(e) => setTargetUrl(e.target.value)}
                      placeholder="e.g. acme.com or https://site.com"
                      className="w-full border-0 bg-transparent p-0 font-body text-body-sm text-ink placeholder:text-muted focus:ring-0 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="sa-seq sa-d2 lg:col-span-3 flex flex-col gap-1.5">
                  <label htmlFor="audit-business-name" className="font-mono text-label-xs text-muted uppercase">
                    BUSINESS NAME
                  </label>
                  <div className="flex items-center gap-2 px-3.5 py-2.5 rounded-sm bg-page border border-hairline focus-within:border-brand-blue">
                    <span className="material-symbols-outlined text-[18px] text-muted shrink-0" aria-hidden="true">
                      apartment
                    </span>
                    <input
                      id="audit-business-name"
                      type="text"
                      value={businessName}
                      onChange={(e) => setBusinessName(e.target.value)}
                      placeholder="Acme Dental Group"
                      className="w-full border-0 bg-transparent p-0 font-body text-body-sm text-ink placeholder:text-muted focus:ring-0 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="sa-seq sa-d3 lg:col-span-2 flex flex-col gap-1.5">
                  <label htmlFor="audit-category" className="font-mono text-label-xs text-muted uppercase">
                    CATEGORY
                  </label>
                  <div className="flex items-center gap-2 px-3.5 py-2.5 rounded-sm bg-page border border-hairline focus-within:border-brand-blue">
                    <span className="material-symbols-outlined text-[18px] text-muted shrink-0" aria-hidden="true">
                      sell
                    </span>
                    <input
                      id="audit-category"
                      type="text"
                      value={category}
                      onChange={(e) => setCategory(e.target.value)}
                      placeholder="Dentist"
                      className="w-full border-0 bg-transparent p-0 font-body text-body-sm text-ink placeholder:text-muted focus:ring-0 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="sa-seq sa-d4 lg:col-span-3 flex flex-col gap-1.5">
                  <label htmlFor="audit-market" className="font-mono text-label-xs text-muted uppercase">
                    MARKET / CITY
                  </label>
                  <div className="flex items-center gap-2 px-3.5 py-2.5 rounded-sm bg-page border border-hairline focus-within:border-brand-blue">
                    <span className="material-symbols-outlined text-[18px] text-muted shrink-0" aria-hidden="true">
                      location_on
                    </span>
                    <input
                      id="audit-market"
                      type="text"
                      value={market}
                      onChange={(e) => setMarket(e.target.value)}
                      placeholder="Austin, TX"
                      className="w-full border-0 bg-transparent p-0 font-body text-body-sm text-ink placeholder:text-muted focus:ring-0 focus:outline-none"
                    />
                  </div>
                </div>
              </div>

              {/* Optional Competitors Input Row */}
              {showCompetitors && (
                <div className="flex flex-col gap-1.5 pt-2 border-t border-hairline">
                  <label htmlFor="audit-competitors" className="font-mono text-label-xs text-muted uppercase">
                    COMPETITOR DOMAINS (OPTIONAL, COMMA-SEPARATED)
                  </label>
                  <input
                    id="audit-competitors"
                    type="text"
                    value={competitors}
                    onChange={(e) => setCompetitors(e.target.value)}
                    placeholder="e.g. austindentalstudio.com, hillcountrysmiles.com"
                    className="w-full px-3.5 py-2.5 rounded-sm bg-page border border-hairline font-body text-body-sm text-ink placeholder:text-muted focus:outline-none focus:border-brand-blue focus:ring-1 focus:ring-brand-blue"
                  />
                </div>
              )}

              {errorMsg && (
                <div className="px-3.5 py-2.5 rounded-sm bg-accent-red-bg border border-accent-red/20 text-accent-red font-body text-body-sm">
                  {errorMsg}
                </div>
              )}

              {/* Quota-Safe API Options */}
              <div className="pt-3 border-t border-hairline flex flex-wrap items-center gap-3">
                <span className="font-mono text-label-xs text-muted uppercase">
                  OPTIONAL EXTRAS:
                </span>
                <label className="inline-flex items-center gap-2 font-body text-body-sm text-ink cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runPageSpeed}
                    onChange={(e) => setRunPageSpeed(e.target.checked)}
                    className="accent-brand-blue"
                  />
                  <span>Google speed test</span>
                </label>
                <label className="inline-flex items-center gap-2 font-body text-body-sm text-ink cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runOpenPageRank}
                    onChange={(e) => setRunOpenPageRank(e.target.checked)}
                    className="accent-brand-blue"
                  />
                  <span>Website authority</span>
                </label>
                <label className="inline-flex items-center gap-2 font-body text-body-sm text-ink cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runAiReport}
                    onChange={(e) => setRunAiReport(e.target.checked)}
                    className="accent-brand-blue"
                  />
                  <span>Plain-English summary</span>
                </label>
              </div>

              {/* Bottom Controls Row */}
              <div className="pt-4 border-t border-hairline flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-mono text-label-xs text-muted uppercase">HOW DEEP:</span>
                  <div className="inline-flex items-center p-1 rounded-sm bg-page border border-hairline">
                    <button
                      type="button"
                      onClick={() => setDepthMode('quick')}
                      className={`px-3.5 py-1.5 rounded-sm font-mono text-label-xs font-semibold cursor-pointer transition-colors whitespace-nowrap ${
                        depthMode === 'quick' ? 'bg-ink text-card' : 'text-muted hover:text-ink'
                      }`}
                    >
                      Quick (1–5 pages)
                    </button>
                    <button
                      type="button"
                      onClick={() => setDepthMode('deep')}
                      className={`px-3.5 py-1.5 rounded-sm font-mono text-label-xs font-semibold cursor-pointer transition-colors whitespace-nowrap ${
                        depthMode === 'deep' ? 'bg-ink text-card' : 'text-muted hover:text-ink'
                      }`}
                    >
                      Deep (up to 50)
                    </button>
                  </div>
                  <span className="font-mono text-label-xs text-muted">
                    {depthMode === 'quick' ? '(~30–90s)' : '(~2–3 min)'}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={() => setShowCompetitors((prev) => !prev)}
                    className="px-3.5 py-2 rounded-sm font-mono text-label-xs text-muted hover:text-ink cursor-pointer whitespace-nowrap"
                  >
                    {showCompetitors ? '− Hide Competitors' : '+ Add Competitors'}
                  </button>
                  <button
                    type="submit"
                    disabled={isRunning}
                    className="sa-seq sa-d5 px-6 py-2.5 rounded-sm brand-gradient-btn text-card font-mono text-label-sm font-semibold inline-flex items-center gap-2 cursor-pointer hover:opacity-95 transition-opacity disabled:opacity-60 whitespace-nowrap"
                  >
                    <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                      {isRunning ? 'progress_activity' : 'bolt'}
                    </span>
                    <span>{isRunning ? 'CHECKING...' : 'RUN SEO CHECK'}</span>
                  </button>
                </div>
              </div>
            </form>
          </section>
        </div>

        {/* 4-STEP PIPELINE CARDS */}
        <section
          aria-label="Audit pipeline steps"
          className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 items-stretch"
        >
          {pipelineSteps.map((item, idx) => {
            const stepNum = idx + 1;
            const isHighlighted = isRunning && activeStep === stepNum;
            const isDone = isRunning && activeStep > stepNum;
            return (
              <article
                key={item.step}
                className={`sa-seq sa-d${7 + idx} h-full bg-card border rounded-lg p-5 flex flex-col gap-2 transition-colors ${
                  isHighlighted
                    ? 'border-brand-blue'
                    : isDone
                    ? 'border-brand-green'
                    : 'border-hairline'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-label-xs text-muted uppercase">{item.step}</span>
                  {isHighlighted && (
                    <span className="font-mono text-label-xs text-brand-blue">Running</span>
                  )}
                  {isDone && (
                    <span className="font-mono text-label-xs text-accent-green">Done</span>
                  )}
                </div>
                <h2 className="font-headline text-card-title text-ink">{item.title}</h2>
                <p className="font-body text-body-sm text-muted">{item.desc}</p>
              </article>
            );
          })}
        </section>

        {/* RECENT CUSTOM AUDITS (IF ANY) */}
        {recentAudits.length > 0 && (
          <section className="flex flex-col gap-4">
            <h2 className="font-headline text-h2 text-ink">Recent Audits</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {recentAudits.map((audit) => (
                <article
                  key={audit.id}
                  className="bg-card border border-hairline rounded-lg p-5 flex items-center justify-between gap-4"
                >
                  <div className="flex flex-col gap-1 min-w-0">
                    <h3 className="font-headline text-card-title text-ink truncate">
                      {audit.businessName}
                    </h3>
                    <p className="font-mono text-label-xs text-muted truncate">
                      {audit.targetUrl} · Grade {audit.grade} · {audit.seoHealthScore}/100
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenExistingReport(audit)}
                    className="px-4 py-1.5 rounded-full bg-page border border-hairline text-ink font-body text-label-xs font-semibold hover:border-brand-blue shrink-0 cursor-pointer"
                  >
                    Open Report
                  </button>
                </article>
              ))}
            </div>
          </section>
        )}
      </main>

      {/* FOOTER */}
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
              onClick={() => onNavigate('dashboard', { section: 'overview' })}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Overview
            </button>
            <button
              type="button"
              onClick={() => onNavigate('dashboard', { section: 'leads' })}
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
            <button
              type="button"
              onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              SEO Audit
            </button>
          </nav>
        </div>
      </footer>

      {/* Dark entrance veil — lifts once the glowing audit card settles */}
      {entranceStage !== 'done' && (
        <div
          aria-hidden="true"
          className={`dash-veil${entranceStage === 'revealing' ? ' is-revealing' : ''}`}
        />
      )}
    </div>
  );
};

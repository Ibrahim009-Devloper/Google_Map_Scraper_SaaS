import React, { useEffect, useState } from 'react';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { WordmarkFooter } from '../components/WordmarkFooter';
import {
  AppRoute,
  CheckStatus,
  PageRankMetrics,
  PageSpeedMetrics,
  SeoReportData,
  UserSession,
} from '../types';
import { downloadWhiteLabelPdf } from '../utils/exportUtils';
import { apiFetch, extractApiError, readJson } from '../utils/api';

interface SeoReportPageProps {
  report: SeoReportData;
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
  session: UserSession | null;
  credits: number;
  notifications: { id: string; title: string; time: string; unread: boolean }[];
  onMarkNotificationsRead: () => void;
  onSignOut: () => void;
  onUpdateReport: (updated: SeoReportData) => void;
  onToast: (message: string) => void;
}

export const SeoReportPage: React.FC<SeoReportPageProps> = ({
  report,
  onNavigate,
  session,
  credits,
  notifications,
  onMarkNotificationsRead,
  onSignOut,
  onUpdateReport,
  onToast,
}) => {
  const [loadingFull, setLoadingFull] = useState(false);
  const [loadingPageSpeed, setLoadingPageSpeed] = useState(false);
  const [loadingPageRank, setLoadingPageRank] = useState(false);
  const [copiedHook, setCopiedHook] = useState(false);
  const [showFullModal, setShowFullModal] = useState(false);
  const [agencyName, setAgencyName] = useState(session?.agencyName || 'LeadPulse Agency');
  const [brandColor, setBrandColor] = useState('#075985');

  // Check cards cascade in one-by-one as they scroll into view
  useEffect(() => {
    const grids = Array.from(document.querySelectorAll<HTMLElement>('[data-sr-grid]'));
    if (grids.length === 0) return;
    const cards = grids.flatMap((grid) =>
      Array.from(grid.querySelectorAll<HTMLElement>('.sr-card'))
    );
    if (cards.length === 0) return;

    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduce || typeof IntersectionObserver === 'undefined') {
      cards.forEach((c) => c.classList.add('is-visible'));
      return;
    }

    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const el = entry.target as HTMLElement;
          const grid = el.closest<HTMLElement>('[data-sr-grid]');
          const siblings = grid ? Array.from(grid.querySelectorAll<HTMLElement>('.sr-card')) : [];
          const idx = siblings.indexOf(el);
          el.style.transitionDelay = `${(idx % 4) * 110}ms`;
          el.classList.add('is-visible');
          window.setTimeout(() => {
            el.style.transitionDelay = '0ms';
          }, 1000);
          io.unobserve(el);
        });
      },
      { threshold: 0.15, rootMargin: '0px 0px -30px 0px' }
    );
    cards.forEach((c) => {
      if (!c.classList.contains('is-visible')) io.observe(c);
    });
    return () => io.disconnect();
  }, [report]);

  const statusStyles = (status: CheckStatus) => {
    if (status === 'Pass') {
      return {
        icon: 'check_circle',
        iconColor: 'text-accent-green',
        badge: 'bg-accent-green-bg text-accent-green',
      };
    }
    if (status === 'Warning') {
      return {
        icon: 'warning',
        iconColor: 'text-accent-amber',
        badge: 'bg-accent-amber-bg text-accent-amber',
      };
    }
    return {
      icon: 'cancel',
      iconColor: 'text-accent-red',
      badge: 'bg-accent-red-bg text-accent-red',
    };
  };

  const priorityBadgeClass = () => {
    if (report.priority === 'Critical') return 'bg-accent-red-bg text-accent-red';
    if (report.priority === 'High Priority') return 'bg-accent-amber-bg text-accent-amber';
    if (report.priority === 'Medium') return 'bg-accent-blue-bg text-accent-blue';
    return 'bg-accent-green-bg text-accent-green';
  };

  const fetchPageSpeed = async (): Promise<PageSpeedMetrics | null> => {
    setLoadingPageSpeed(true);
    try {
      const res = await apiFetch('/api/seo-audit/pagespeed', {
        method: 'POST',
        body: JSON.stringify({
          url: report.finalUrl.startsWith('http') ? report.finalUrl : report.targetUrl,
          businessName: report.businessName,
        }),
      });
      const data = await readJson<Record<string, any>>(res, 'Failed to load PageSpeed metrics');
      if (!res.ok) throw new Error(extractApiError(data, 'Failed to load PageSpeed metrics.'));
      if (
        String(data.status || '').toLowerCase() === 'unavailable' ||
        (data.mobile_score == null && data.mobile == null && data.desktop_score == null && data.desktop == null)
      ) {
        onToast(data.details || 'Google PageSpeed Insights is temporarily unavailable.');
        return null;
      }
      const mapped: PageSpeedMetrics = {
        mobile: Number(data.mobile_score ?? data.mobile ?? 0),
        desktop: Number(data.desktop_score ?? data.desktop ?? 0),
        lcp: data.lcp_seconds != null ? `${data.lcp_seconds}s` : data.lcp || 'N/A',
        cls: data.cls_value != null ? String(data.cls_value) : data.cls || 'N/A',
        inp: data.inp_ms != null ? `${data.inp_ms}ms` : data.inp || 'N/A',
        fcp: data.fcp_seconds != null ? `${data.fcp_seconds}s` : data.fcp || 'N/A',
        source: data.status || data.source || 'Google PageSpeed Insights',
      };
      onUpdateReport({ ...report, pageSpeed: mapped });
      return mapped;
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Unable to load PageSpeed Insights.');
      return null;
    } finally {
      setLoadingPageSpeed(false);
    }
  };

  const fetchPageRank = async (): Promise<PageRankMetrics | null> => {
    setLoadingPageRank(true);
    try {
      const res = await apiFetch('/api/seo-audit/open-pagerank', {
        method: 'POST',
        body: JSON.stringify({
          url: report.finalUrl.startsWith('http') ? report.finalUrl : report.targetUrl,
          businessName: report.businessName,
        }),
      });
      const data = await readJson<Record<string, any>>(res, 'Failed to load PageRank');
      if (!res.ok) throw new Error(extractApiError(data, 'Failed to load PageRank.'));
      if (
        String(data.status || data.source || '').toLowerCase() === 'unavailable' &&
        data.page_rank_decimal == null
      ) {
        onToast(data.details || 'Open PageRank is temporarily unavailable.');
        return null;
      }
      const mapped: PageRankMetrics = {
        score: data.score || (data.page_rank_decimal != null ? `${data.page_rank_decimal}/10` : 'N/A'),
        globalRank: data.globalRank || (data.rank ? `#${data.rank}` : 'N/A'),
        source: data.source || data.status || 'Open PageRank',
      };
      onUpdateReport({ ...report, pageRank: mapped });
      return mapped;
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Unable to load Open PageRank.');
      return null;
    } finally {
      setLoadingPageRank(false);
    }
  };

  const handleRunFullAudit = async () => {
    setLoadingFull(true);
    onToast(
      `Running Full SEO Audit (PageSpeed, PageRank & AI summary) for ${report.businessName}...`
    );

    try {
      const targetUrl = report.finalUrl.startsWith('http') ? report.finalUrl : report.targetUrl;
      const [ps, pr, summaryRes] = await Promise.all([
        report.pageSpeed ? Promise.resolve(report.pageSpeed) : fetchPageSpeed(),
        report.pageRank ? Promise.resolve(report.pageRank) : fetchPageRank(),
        apiFetch('/api/seo-audit/generate-report', {
          method: 'POST',
          body: JSON.stringify({
            url: targetUrl,
            business_name: report.businessName,
            city: report.location || undefined,
            phone: report.phone || undefined,
            rating: Number.isFinite(Number(report.rating)) ? Number(report.rating) : undefined,
            reviews_count: report.reviewsCount || undefined,
            max_pages: report.pagesCrawled && report.pagesCrawled > 1 ? report.pagesCrawled : 20,
            sections: {
              technical_seo: true,
              onpage_seo: true,
              competitor_research: true,
              pagespeed_mobile: false,
              open_pagerank: false,
              ai_summary: true,
              ads_tracking: true,
              inner_pages: true,
            },
          }),
        }).then(async (r) => {
          const d = await readJson<Record<string, any>>(r, 'AI summary failed');
          if (!r.ok) throw new Error(extractApiError(d, 'AI summary failed'));
          const freshScore =
            typeof d.seo_health_score === 'number'
              ? d.seo_health_score
              : typeof d.raw_seo_report?.seo_health_score === 'number'
              ? d.raw_seo_report.seo_health_score
              : report.seoHealthScore;
          return {
            executiveSummary: d.executive_summary || d.executiveSummary,
            icebreakerHook: d.icebreakerHook || d.raw_seo_report?.icebreaker_hook || report.icebreakerHook,
            seoHealthScore: freshScore,
            opportunityScore: freshScore !== null ? Math.max(0, 100 - freshScore) : report.opportunityScore,
          };
        }),
      ]);

      onUpdateReport({
        ...report,
        seoHealthScore: summaryRes.seoHealthScore,
        opportunityScore: summaryRes.opportunityScore,
        pageSpeed: ps ?? report.pageSpeed,
        pageRank: pr ?? report.pageRank,
        executiveSummary: summaryRes.executiveSummary || report.executiveSummary,
        icebreakerHook: summaryRes.icebreakerHook || report.icebreakerHook,
      });
      onToast(`Full SEO Audit complete for ${report.businessName}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Full SEO Audit encountered an error.');
    } finally {
      setLoadingFull(false);
    }
  };

  const handleCopyHook = async () => {
    try {
      await navigator.clipboard.writeText(report.icebreakerHook);
    } catch {
      // ignore clipboard fallback
    }
    setCopiedHook(true);
    onToast('Copied Sales Icebreaker Hook');
    setTimeout(() => setCopiedHook(false), 1800);
  };

  const handleDownloadPdf = async () => {
    try {
      const targetUrl = report.finalUrl.startsWith('http') ? report.finalUrl : report.targetUrl;
      if (targetUrl && targetUrl.startsWith('http')) {
        const res = await apiFetch('/api/seo-audit/export-pdf', {
          method: 'POST',
          body: JSON.stringify({
            url: targetUrl,
            business_name: report.businessName,
            city: report.location || undefined,
            phone: report.phone || undefined,
            raw_seo_report: report.rawSeoReport || undefined,
            branding: {
              agency_name: agencyName,
              primary_color: brandColor,
            },
            sections: {
              technical_seo: true,
              onpage_seo: true,
              competitor_research: false,
              pagespeed_mobile: false,
              open_pagerank: false,
              ai_summary: false,
              ads_tracking: true,
              inner_pages: true,
            },
          }),
        });
        if (res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `${report.businessName.replace(/[^a-z0-9]/gi, '_')}_SEO_Audit.pdf`;
          a.click();
          URL.revokeObjectURL(url);
          onToast(`Downloaded White-Label PDF for ${report.businessName}`);
          return;
        }
      }
    } catch {
      // fallback to client-side jsPDF
    }
    downloadWhiteLabelPdf(report, agencyName, brandColor);
    onToast(`Downloaded White-Label PDF for ${report.businessName}`);
  };

  return (
    <div className="bg-page text-ink font-body antialiased min-h-screen flex flex-col">
      <WorkspaceHeader
        activeRoute="seo-report"
        onNavigate={onNavigate}
        session={session}
        credits={credits}
        notifications={notifications}
        onMarkNotificationsRead={onMarkNotificationsRead}
        onSignOut={onSignOut}
      />

      {/* MAIN CONTENT */}
      <main id="top" className="flex-1 w-full max-w-[1180px] mx-auto px-6 py-10 flex flex-col gap-8">
        {/* TOP HEADER BAR + PROMINENT REPORT ACTIONS */}
        <section className="flex flex-wrap items-start justify-between gap-5">
          <div className="flex flex-col gap-2.5">
            <button
              type="button"
              onClick={() => onNavigate('dashboard', { section: 'leads' })}
              className="inline-flex items-center gap-1.5 font-body text-body-sm font-semibold text-accent-blue hover:underline w-fit cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                arrow_back
              </span>
              <span>Back to Dashboard</span>
            </button>

            <div className="flex flex-wrap items-start gap-4">
              <p className="w-full font-mono text-label-xs text-muted uppercase tracking-wider">
                SEO Report
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <h1 className="font-headline text-h2 text-ink">{report.businessName}</h1>
                <span className={`px-3 py-1 rounded-full font-mono text-label-xs ${priorityBadgeClass()}`}>
                  {report.priority === 'Low' ? 'Low Pitch Priority' : report.priority}
                </span>
              </div>

              <div className="flex flex-col gap-1.5">
                <button
                  type="button"
                  disabled={loadingFull}
                  onClick={handleRunFullAudit}
                  className="px-7 py-3.5 rounded-full brand-gradient-btn text-card font-body text-body-md font-bold inline-flex items-center gap-2.5 shadow-md cursor-pointer hover:opacity-95 transition-opacity w-fit disabled:opacity-60 whitespace-nowrap"
                >
                  <span className="material-symbols-outlined text-[22px]" aria-hidden="true">
                    {loadingFull ? 'progress_activity' : 'bolt'}
                  </span>
                  <span>{loadingFull ? 'Running full check...' : 'Run full SEO check'}</span>
                </button>
              </div>
            </div>

            <p className="font-body text-body-sm text-muted">
              Every lead gets a free basic check. The full report adds Google speed, authority and
              pitch ideas, one lead at a time.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 pt-1">
            <button
              type="button"
              onClick={() => setShowFullModal(true)}
              className="px-5 py-2.5 rounded-full brand-gradient-btn text-card font-body text-body-sm font-semibold inline-flex items-center gap-2 cursor-pointer hover:opacity-95 transition-opacity whitespace-nowrap"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                description
              </span>
              <span>View full SEO report</span>
            </button>
            <button
              type="button"
              onClick={handleDownloadPdf}
              className="px-5 py-2.5 rounded-full bg-card border border-hairline text-ink font-body text-body-sm font-semibold inline-flex items-center gap-2 hover:border-brand-blue cursor-pointer whitespace-nowrap"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                download
              </span>
              <span>Download branded PDF</span>
            </button>
          </div>
        </section>

        {/* OVERVIEW SCORES & URL METADATA + SALES ICEBREAKER HOOK */}
        <section aria-label="Lead SEO overview" className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
          <article className="lg:col-span-7 bg-card border border-hairline rounded-lg p-6 flex flex-col justify-between gap-5">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3.5 rounded-md bg-page border border-hairline flex flex-col gap-1">
                <span className="font-body text-label-xs text-muted">Website health (higher is better)</span>
                <span className="font-mono text-h2 text-accent-amber tabular-nums">
                  {report.seoHealthScore !== null ? `${report.seoHealthScore}/100` : 'N/A'}
                </span>
              </div>
              <div className="p-3.5 rounded-md bg-page border border-hairline flex flex-col gap-1">
                <span className="font-body text-label-xs text-muted">Pitch opportunity (higher = more to fix)</span>
                <span className="font-mono text-h2 text-accent-blue tabular-nums">
                  {report.opportunityScore !== null ? `${report.opportunityScore}/100` : 'N/A'}
                </span>
              </div>
              <div className="p-3.5 rounded-md bg-page border border-hairline flex flex-col gap-1">
                <span className="font-body text-label-xs text-muted">Server response</span>
                <span className="font-mono text-card-title text-accent-green tabular-nums">
                  {report.httpTtfb}
                </span>
              </div>
              <div className="p-3.5 rounded-md bg-page border border-hairline flex flex-col gap-1">
                <span className="font-body text-label-xs text-muted">Words on page</span>
                <span className="font-mono text-card-title text-ink tabular-nums">
                  {report.wordCount}
                </span>
              </div>
            </div>

            <div className="p-4 rounded-md bg-page border border-hairline flex flex-col gap-2 text-body-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-muted">Page we checked</span>
                <span className="font-mono text-label-sm text-ink break-all">{report.targetUrl}</span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-muted">Page we landed on</span>
                <span className="font-mono text-label-sm text-ink break-all">{report.finalUrl}</span>
              </div>
              <div className="pt-2 border-t border-hairline flex flex-col gap-0.5">
                <span className="text-label-xs text-muted">Title</span>
                <span className="font-body text-body-sm font-semibold text-ink">{report.pageTitle}</span>
              </div>
              <div className="flex flex-col gap-0.5">
                <span className="text-label-xs text-muted">Main headline (H1)</span>
                <span className="font-body text-body-sm font-semibold text-ink">{report.h1}</span>
              </div>
            </div>
          </article>

          {/* Sales Icebreaker Hook */}
          <article className="lg:col-span-5 bg-card border border-hairline rounded-lg p-6 flex flex-col justify-between gap-4">
            <div className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-[20px] text-brand-sky" aria-hidden="true">
                    auto_awesome
                  </span>
                  <h2 className="font-headline text-card-title text-ink">What to say to this lead</h2>
                </div>
                <button
                  type="button"
                  onClick={handleCopyHook}
                  className="px-3.5 py-1.5 rounded-full bg-page border border-hairline text-ink font-body text-label-sm font-semibold hover:border-brand-blue cursor-pointer"
                >
                  {copiedHook ? 'Copied!' : 'Copy'}
                </button>
              </div>
              <p className="p-4 rounded-md bg-accent-blue-bg/50 border border-brand-blue/30 font-body text-body-md text-ink">
                {report.icebreakerHook}
              </p>
              {report.executiveSummary && (
                <p className="font-body text-body-sm text-muted">{report.executiveSummary}</p>
              )}
            </div>
            <div className="flex items-center justify-between pt-3 border-t border-hairline font-body text-label-sm text-muted">
              <span>
                {report.location} · {report.phone}
              </span>
              <span className="font-mono text-ink tabular-nums">
                {report.rating} ★ ({report.reviewsCount} reviews)
              </span>
            </div>
          </article>
        </section>

        {/* FREE TECHNICAL & ON-PAGE SEO (13 CHECKS) */}
        <section aria-labelledby="tech-seo-heading" className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="tech-seo-heading" className="font-headline text-h2 text-ink">
              Free Technical &amp; On-Page SEO
            </h2>
            <span className="font-mono text-label-xs text-muted">
              {report.technicalChecks.length} AUTOMATED CHECKS
            </span>
          </div>

          <div data-sr-grid className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 items-stretch">
            {report.technicalChecks.map((check) => {
              const s = statusStyles(check.status);
              return (
                <article
                  key={check.name}
                  className="sr-card h-full bg-card border border-hairline rounded-lg p-4 flex flex-col justify-between gap-2.5"
                >
                  <div className="flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`material-symbols-outlined text-[18px] ${s.iconColor}`}
                        aria-hidden="true"
                      >
                        {s.icon}
                      </span>
                      <span className={`px-2.5 py-0.5 rounded-full font-mono text-label-xs ${s.badge}`}>
                        {check.status}
                      </span>
                    </div>
                    <h3 className="font-headline text-body-md font-bold text-ink">{check.name}</h3>
                  </div>
                  <p className="font-body text-label-sm text-muted">{check.suggestion}</p>
                </article>
              );
            })}
          </div>
        </section>

        {/* LOCAL SEO & MARKETING SIGNALS (7 SIGNALS) */}
        <section aria-labelledby="local-seo-heading" className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="local-seo-heading" className="font-headline text-h2 text-ink">
              Local SEO &amp; Marketing Signals
            </h2>
            <span className="font-mono text-label-xs text-muted">
              {report.localSignals.length} LOCAL SIGNALS
            </span>
          </div>

          <div data-sr-grid className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 items-stretch">
            {report.localSignals.map((signal) => {
              const s = statusStyles(signal.status);
              return (
                <article
                  key={signal.name}
                  className="sr-card h-full bg-card border border-hairline rounded-lg p-4 flex flex-col justify-between gap-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`material-symbols-outlined text-[18px] ${s.iconColor}`}
                      aria-hidden="true"
                    >
                      {s.icon}
                    </span>
                    <span className={`px-2.5 py-0.5 rounded-full font-mono text-label-xs ${s.badge}`}>
                      {signal.status}
                    </span>
                  </div>
                  <h3 className="font-body text-body-sm font-semibold text-ink text-balance">
                    {signal.name}
                  </h3>
                </article>
              );
            })}
          </div>
        </section>

        {/* OPEN-SEO PRIORITIZED WORK QUEUE */}
        {report.workQueue && report.workQueue.length > 0 && (
          <section aria-label="Open-SEO Prioritized Work Queue" className="bg-card border border-hairline rounded-lg p-6 flex flex-col gap-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-headline text-card-title text-ink">
                  Prioritized SEO &amp; Website Work Queue
                </h2>
                <p className="font-body text-body-sm text-muted">
                  Sorted Critical → Warning → Info{report.pagesCrawled ? ` · ${report.pagesCrawled} page(s) crawled` : ''}
                  {report.isJsRendered ? ' · JS-Rendered (Partial Audit)' : ''}
                </p>
              </div>
            </div>
            <div className="flex flex-col gap-2.5">
              {report.workQueue.map((item, idx) => {
                const badgeCls =
                  item.severity === 'Critical'
                    ? 'bg-accent-red-bg text-accent-red'
                    : item.severity === 'Warning'
                    ? 'bg-accent-amber-bg text-accent-amber'
                    : 'bg-accent-blue-bg text-accent-blue';
                return (
                  <div
                    key={`${item.checkKey}-${idx}`}
                    className="p-3.5 rounded-md bg-page border border-hairline flex flex-col gap-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-body text-body-sm font-semibold text-ink">
                        {item.title}
                      </span>
                      <span className={`px-2.5 py-0.5 rounded-full font-mono text-label-xs ${badgeCls}`}>
                        {item.severity.toUpperCase()}
                      </span>
                    </div>
                    {item.evidence && (
                      <p className="font-body text-label-xs text-muted">{item.evidence}</p>
                    )}
                    {item.affectedUrls.length > 0 && (
                      <p className="font-mono text-label-xs text-muted break-all">
                        URLs: {item.affectedUrls.slice(0, 3).join(', ')}
                      </p>
                    )}
                    {item.howToFix && (
                      <p className="font-body text-label-xs text-ink">
                        <span className="font-semibold">Fix:</span> {item.howToFix}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* ON-DEMAND PAGESPEED & PAGERANK */}
        <section
          aria-label="On-demand API quota checks"
          className="grid grid-cols-1 md:grid-cols-12 gap-4 items-stretch"
        >
          <article className="md:col-span-7 bg-card border border-hairline rounded-lg p-6 flex flex-col justify-between gap-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-headline text-card-title text-ink">PageSpeed Insights</h2>
              <span className="px-2.5 py-0.5 rounded-full bg-accent-amber-bg text-accent-amber font-mono text-label-xs">
                {report.pageSpeed ? 'LOADED' : 'ON-DEMAND'}
              </span>
            </div>

            {!report.pageSpeed ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="font-body text-body-sm text-muted">
                  Uses Google PageSpeed API quota — loads only when you click
                </p>
                <button
                  type="button"
                  disabled={loadingPageSpeed}
                  onClick={fetchPageSpeed}
                  className="px-5 py-2 rounded-full bg-ink text-card font-body text-body-sm font-semibold cursor-pointer hover:opacity-90 shrink-0 disabled:opacity-60"
                >
                  {loadingPageSpeed ? 'Loading...' : 'Load PageSpeed'}
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-3 sm:grid-cols-6 gap-2.5">
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">Mobile</span>
                  <span className="font-mono text-card-title text-accent-amber tabular-nums">
                    {report.pageSpeed.mobile}
                  </span>
                </div>
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">Desktop</span>
                  <span className="font-mono text-card-title text-accent-green tabular-nums">
                    {report.pageSpeed.desktop}
                  </span>
                </div>
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">LCP</span>
                  <span className="font-mono text-card-title text-ink tabular-nums">
                    {report.pageSpeed.lcp}
                  </span>
                </div>
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">CLS</span>
                  <span className="font-mono text-card-title text-accent-green tabular-nums">
                    {report.pageSpeed.cls}
                  </span>
                </div>
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">INP</span>
                  <span className="font-mono text-card-title text-accent-amber tabular-nums">
                    {report.pageSpeed.inp}
                  </span>
                </div>
                <div className="p-3 rounded-sm bg-page border border-hairline flex flex-col">
                  <span className="text-label-xs text-muted">FCP</span>
                  <span className="font-mono text-card-title text-ink tabular-nums">
                    {report.pageSpeed.fcp}
                  </span>
                </div>
              </div>
            )}
          </article>

          <article className="md:col-span-5 bg-card border border-hairline rounded-lg p-6 flex flex-col justify-between gap-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-headline text-card-title text-ink">Open PageRank</h2>
              <span className="px-2.5 py-0.5 rounded-full bg-accent-amber-bg text-accent-amber font-mono text-label-xs">
                {report.pageRank ? 'LOADED' : 'ON-DEMAND'}
              </span>
            </div>

            {!report.pageRank ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="font-body text-body-sm text-muted">
                  Uses Open PageRank API quota — loads only when you click
                </p>
                <button
                  type="button"
                  disabled={loadingPageRank}
                  onClick={fetchPageRank}
                  className="px-5 py-2 rounded-full bg-ink text-card font-body text-body-sm font-semibold cursor-pointer hover:opacity-90 shrink-0 disabled:opacity-60"
                >
                  {loadingPageRank ? 'Loading...' : 'Load PageRank'}
                </button>
              </div>
            ) : (
              <div className="flex items-center justify-between gap-4">
                <span className="font-body text-body-sm text-muted">Domain PageRank 0–10</span>
                <div className="text-right">
                  <span className="block font-mono text-stat text-accent-blue tabular-nums">
                    {report.pageRank.score}
                  </span>
                  <span className="block font-mono text-label-xs text-muted tabular-nums">
                    {report.pageRank.globalRank}
                  </span>
                </div>
              </div>
            )}
          </article>
        </section>

        {/* LOCAL COMPETITOR COMPARISON */}
        {report.competitors.length > 0 && (
          <section
            aria-labelledby="competitor-heading"
            className="bg-card border border-hairline rounded-lg p-6 flex flex-col gap-3"
          >
            <h2 id="competitor-heading" className="font-headline text-card-title text-ink">
              Local Competitor Comparison
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse font-body text-label-sm">
                <thead>
                  <tr className="border-b border-hairline text-muted font-mono text-label-xs">
                    <th className="py-2 pr-3">Business</th>
                    <th className="py-2 px-2">Rating</th>
                    <th className="py-2 px-2">Reviews</th>
                    <th className="py-2 px-2">SEO Score</th>
                    <th className="py-2 px-2">Schema</th>
                    <th className="py-2 px-2">NAP</th>
                    <th className="py-2 pl-2">Tracking</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline">
                  {report.competitors.map((row) => (
                    <tr key={row.business}>
                      <td className="py-2.5 pr-3 font-semibold text-ink">{row.business}</td>
                      <td className="py-2.5 px-2 font-mono tabular-nums">{row.rating}</td>
                      <td className="py-2.5 px-2 font-mono tabular-nums">{row.reviews}</td>
                      <td
                        className={`py-2.5 px-2 font-mono tabular-nums ${
                          row.seoScore >= 80
                            ? 'text-accent-green'
                            : row.seoScore >= 60
                            ? 'text-accent-amber'
                            : 'text-accent-red'
                        }`}
                      >
                        {row.seoScore}
                      </td>
                      <td
                        className={`py-2.5 px-2 ${
                          row.schema === 'Yes' ? 'text-accent-green' : 'text-accent-red'
                        }`}
                      >
                        {row.schema}
                      </td>
                      <td
                        className={`py-2.5 px-2 ${
                          row.nap === 'Yes'
                            ? 'text-accent-green'
                            : row.nap === 'Partial'
                            ? 'text-accent-amber'
                            : 'text-accent-red'
                        }`}
                      >
                        {row.nap}
                      </td>
                      <td
                        className={`py-2.5 pl-2 ${
                          row.tracking === 'None' ? 'text-accent-red' : 'text-accent-green'
                        }`}
                      >
                        {row.tracking}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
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
              onClick={() => onNavigate('dashboard', { section: 'pricing' })}
              className="font-body text-body-sm text-muted hover:text-ink cursor-pointer"
            >
              Pricing
            </button>
          </nav>
        </div>
      </footer>

      {/* FULL CLIENT-READY WHITE-LABEL REPORT MODAL */}
      {showFullModal && (
        <div
          className="fixed inset-0 z-50 bg-ink/50 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => setShowFullModal(false)}
        >
          <div
            className="bg-card border border-hairline rounded-xl max-w-3xl w-full max-h-[88vh] overflow-y-auto shadow-2xl flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {/* White-label Customizer Bar */}
            <div className="p-4 bg-page border-b border-hairline flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <label className="font-mono text-label-xs text-muted uppercase">
                  Agency Name:
                  <input
                    type="text"
                    value={agencyName}
                    onChange={(e) => setAgencyName(e.target.value)}
                    className="ml-2 px-2.5 py-1 rounded-sm bg-card border border-hairline font-body text-body-sm text-ink focus:outline-none focus:border-brand-blue"
                  />
                </label>
                <label className="font-mono text-label-xs text-muted uppercase inline-flex items-center gap-2">
                  Brand Color:
                  <input
                    type="color"
                    value={brandColor}
                    onChange={(e) => setBrandColor(e.target.value)}
                    className="w-7 h-7 rounded cursor-pointer border border-hairline"
                  />
                </label>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleDownloadPdf}
                  className="px-4 py-1.5 rounded-full brand-gradient-btn text-card font-body text-label-sm font-semibold cursor-pointer"
                >
                  Download PDF
                </button>
                <button
                  type="button"
                  onClick={() => setShowFullModal(false)}
                  className="p-1.5 text-muted hover:text-ink cursor-pointer"
                  aria-label="Close"
                >
                  <span className="material-symbols-outlined text-[20px]">close</span>
                </button>
              </div>
            </div>

            {/* Client-Ready Report Sheet */}
            <div className="p-8 flex flex-col gap-6">
              <div
                className="rounded-lg p-6 text-white flex flex-wrap items-center justify-between gap-4"
                style={{ backgroundColor: brandColor }}
              >
                <div>
                  <p className="font-mono text-label-xs uppercase opacity-80">{agencyName}</p>
                  <h2 className="font-headline text-h2 mt-1">{report.businessName}</h2>
                  <p className="font-body text-body-sm opacity-90 mt-1">
                    White-Label Local SEO &amp; Technical Health Audit · {report.location}
                  </p>
                </div>
                <div className="bg-white/15 rounded-md px-5 py-3 text-center">
                  <span className="block font-mono text-label-xs uppercase opacity-80">Grade</span>
                  <span className="font-mono text-stat tabular-nums">{report.grade}</span>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3.5 rounded-md bg-page border border-hairline">
                  <span className="text-label-xs text-muted block">SEO Health</span>
                  <span className="font-mono text-h2 text-ink tabular-nums">
                    {report.seoHealthScore !== null ? `${report.seoHealthScore}/100` : 'N/A'}
                  </span>
                </div>
                <div className="p-3.5 rounded-md bg-page border border-hairline">
                  <span className="text-label-xs text-muted block">Opportunity</span>
                  <span className="font-mono text-h2 text-accent-blue tabular-nums">
                    {report.opportunityScore !== null ? `${report.opportunityScore}/100` : 'N/A'}
                  </span>
                </div>
                <div className="p-3.5 rounded-md bg-page border border-hairline">
                  <span className="text-label-xs text-muted block">Pass Checks</span>
                  <span className="font-mono text-h2 text-accent-green tabular-nums">
                    {report.technicalChecks.filter((c) => c.status === 'Pass').length}/
                    {report.technicalChecks.length}
                  </span>
                </div>
                <div className="p-3.5 rounded-md bg-page border border-hairline">
                  <span className="text-label-xs text-muted block">Priority Fixes</span>
                  <span className="font-mono text-h2 text-accent-red tabular-nums">
                    {report.technicalChecks.filter((c) => c.status === 'Fail').length}
                  </span>
                </div>
              </div>

              <div className="flex flex-col gap-2">
                <h3 className="font-headline text-card-title text-ink">Executive Summary</h3>
                <p className="font-body text-body-md text-muted">
                  {report.executiveSummary || report.icebreakerHook}
                </p>
              </div>

              <div className="flex flex-col gap-2">
                <h3 className="font-headline text-card-title text-ink">Priority Recommendations</h3>
                <ul className="flex flex-col gap-2">
                  {report.technicalChecks
                    .filter((c) => c.status !== 'Pass')
                    .slice(0, 5)
                    .map((c) => (
                      <li
                        key={c.name}
                        className="p-3 rounded-md bg-page border border-hairline flex flex-col gap-0.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-body text-body-sm font-semibold text-ink">
                            {c.name}
                          </span>
                          <span
                            className={`font-mono text-label-xs ${
                              c.status === 'Fail' ? 'text-accent-red' : 'text-accent-amber'
                            }`}
                          >
                            {c.status}
                          </span>
                        </div>
                        <span className="font-body text-label-sm text-muted">{c.suggestion}</span>
                      </li>
                    ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

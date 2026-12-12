import React, { Suspense, lazy, useEffect, useState } from 'react';
import { FeaturesPinnedSection } from '../components/FeaturesPinnedSection';
import { HowLeadPulseWorks } from '../components/HowLeadPulseWorks';
import { LeadPulseWordmark } from '../components/LeadPulseWordmark';
import { ProofGrid } from '../components/ProofGrid';
import { RealisticSnowfall } from '../components/RealisticSnowfall';
import { AppRoute } from '../types';
import { copy, copyImage, copyList, type SiteContentProps } from '../utils/siteContent';

const HeroRealEarth3D = lazy(() =>
  import('../components/HeroRealEarth3D').then((m) => ({ default: m.HeroRealEarth3D }))
);

interface LandingPageProps extends SiteContentProps {
  onNavigate: (route: AppRoute, options?: { section?: string; authMode?: 'login' | 'signup' }) => void;
}

const NICHES = [
  'Plumbers',
  'Dentists',
  'Roofers',
  'Cleaners',
  'Electricians',
  'Heating & cooling',
  'Lawyers',
  'Accountants',
  'Gyms',
  'Florists',
  'Pharmacies',
  'Restaurants',
];

export const LandingPage: React.FC<LandingPageProps> = ({ onNavigate, siteContent }) => {
  const t = (key: string, fallback: string) => copy(siteContent, key, fallback);
  const niches = copyList(siteContent, 'industries', NICHES);
  const [legalModal, setLegalModal] = useState<'terms' | 'privacy' | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const scrollToSection = (id: string) => {
    const target = document.getElementById(id);
    if (!target) return;
    const top = target.getBoundingClientRect().top + window.scrollY - 88;
    window.scrollTo({ top, behavior: 'smooth' });
  };
  // Hold the page back while the hero wordmark spells itself out letter by letter.
  const [pageReady, setPageReady] = useState(false);
  const [pageSettled, setPageSettled] = useState(false);

  useEffect(() => {
    const reduce =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (reduce) {
      setPageReady(true);
      setPageSettled(true);
      return;
    }

    // 9 letters × 110ms + 700ms rise ≈ 1.6s, then the page fades in.
    const reveal = window.setTimeout(() => setPageReady(true), 1600);
    // Backstop: hard-set the finished state so a stalled compositor can never
    // leave the page invisible.
    const settle = window.setTimeout(() => setPageSettled(true), 3200);

    return () => {
      window.clearTimeout(reveal);
      window.clearTimeout(settle);
    };
  }, []);

  useEffect(() => {
    const cards = Array.from(document.querySelectorAll<HTMLElement>('[data-lp-article]'));
    if (cards.length === 0) return;

    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced || typeof IntersectionObserver === 'undefined') {
      cards.forEach((card) => card.classList.add('is-visible'));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            const el = entry.target as HTMLElement;
            el.classList.add('is-visible');
            window.setTimeout(() => {
              el.style.transitionDelay = '0ms';
            }, 850);
            observer.unobserve(el);
          }
        });
      },
      { threshold: 0.12, rootMargin: '0px 0px -36px 0px' }
    );

    cards.forEach((card) => observer.observe(card));

    return () => observer.disconnect();
  }, []);

  return (
    <div className="bg-frame text-ink font-sans antialiased p-3 sm:p-5 min-h-screen">
      <div
        className={`min-h-screen bg-cream rounded-sheet overflow-clip flex flex-col lp-shell${
          pageReady ? '' : ' lp-hold'
        }${pageSettled ? ' lp-done' : ''}`}
      >
        {/* STICKY HEADER */}
        <header className="sticky top-0 z-30 bg-cream/90 backdrop-blur-md">
          <div className="max-w-[1160px] mx-auto px-4 sm:px-10 h-16 sm:h-20 flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
              className="flex items-center gap-2 sm:gap-2.5 shrink-0 cursor-pointer"
            >
              <span className="w-8 h-8 rounded-full bg-olive-btn text-cream-light flex items-center justify-center shrink-0">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path
                    d="M3 12H7.5L10.5 4.5L13.5 19.5L16.5 12H21"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </span>
              <span className="font-serif text-xl sm:text-2xl font-medium text-ink tracking-tight whitespace-nowrap">
                {t('brand_name', 'LeadPulse')}
              </span>
            </button>

            <nav aria-label="Primary" className="hidden md:flex items-center gap-8">
              <button
                type="button"
                onClick={() => scrollToSection('how-it-works')}
                className="font-sans text-body-sm text-muted hover:text-ink transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_how_it_works', 'How it works')}
              </button>
              <button
                type="button"
                onClick={() => scrollToSection('features')}
                className="font-sans text-body-sm text-muted hover:text-ink transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_features', 'Features')}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('pricing')}
                className="font-sans text-body-sm text-muted hover:text-ink transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_pricing', 'Pricing')}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('seo-audit')}
                className="font-sans text-body-sm text-muted hover:text-ink transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_seo_check', 'Free SEO check')}
              </button>
            </nav>

            <div className="flex items-center gap-2 sm:gap-2.5 shrink-0">
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'login' })}
                className="hidden sm:inline-flex h-10 sm:h-11 px-4 sm:px-5 rounded-full bg-cream-light border border-hairline text-ink font-sans text-body-sm items-center justify-center btn-light-pill whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_login', 'Log in')}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'signup' })}
                className="h-10 sm:h-11 px-4 sm:px-5 rounded-full bg-olive-btn text-cream-light font-sans text-xs sm:text-body-sm font-medium inline-flex items-center justify-center btn-dark-pill whitespace-nowrap shrink-0 cursor-pointer"
              >
                {t('nav_signup', 'Create account')}
              </button>
              <button
                type="button"
                aria-label="Toggle navigation menu"
                aria-expanded={mobileMenuOpen}
                onClick={() => setMobileMenuOpen((v) => !v)}
                className="md:hidden w-10 h-10 rounded-full border border-hairline bg-cream-light text-ink inline-flex items-center justify-center cursor-pointer shrink-0"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  {mobileMenuOpen ? (
                    <path d="M6 6l12 12M18 6L6 18" />
                  ) : (
                    <path d="M4 7h16M4 12h16M4 17h16" />
                  )}
                </svg>
              </button>
            </div>
          </div>

          {mobileMenuOpen && (
            <div className="md:hidden border-t border-hairline bg-cream px-5 py-4 flex flex-col gap-2">
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  scrollToSection('how-it-works');
                }}
                className="py-2.5 text-left text-sm font-medium text-ink cursor-pointer"
              >
                {t('nav_how_it_works', 'How it works')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  scrollToSection('features');
                }}
                className="py-2.5 text-left text-sm font-medium text-ink cursor-pointer"
              >
                {t('nav_features', 'Features')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  onNavigate('pricing');
                }}
                className="py-2.5 text-left text-sm font-medium text-ink cursor-pointer"
              >
                {t('nav_pricing', 'Pricing')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  onNavigate('seo-audit');
                }}
                className="py-2.5 text-left text-sm font-medium text-ink cursor-pointer"
              >
                {t('nav_seo_check', 'Free SEO check')}
              </button>
              <div className="pt-2 mt-1 border-t border-hairline flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onNavigate('login', { authMode: 'login' });
                  }}
                  className="flex-1 h-11 rounded-full bg-cream-light border border-hairline text-ink text-sm font-medium cursor-pointer"
                >
                  {t('nav_login', 'Log in')}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onNavigate('dashboard');
                  }}
                  className="flex-1 h-11 rounded-full bg-olive-btn text-cream-light text-sm font-medium cursor-pointer"
                >
                  {t('hero_cta_primary', 'Get started')}
                </button>
              </div>
            </div>
          )}
        </header>

        {/* HERO — the LeadPulse wordmark itself, copied whole from the footer */}
        <section className="hero" id="hero" aria-label="LeadPulse">
          <div className="hero-wordmark-frame">
            <LeadPulseWordmark revealLetters />
          </div>

          <div className="hero-copy">
            <h1 className="font-serif text-[clamp(1.7rem,3.4vw,2.6rem)] leading-[1.1] tracking-[-0.015em] text-ink text-balance max-w-[24ch]">
              {t('hero_headline', 'Find local businesses worth pitching')}
            </h1>
            <p className="font-sans text-body-md sm:text-body-lg text-muted max-w-[34rem] text-pretty">
              {t(
                'hero_subhead',
                'LeadPulse scans local businesses, drops the ones that already have everything, and shows you exactly who to contact — with verified emails, missing websites and websites that need work.'
              )}
            </p>
            <div className="hero-actions">
              <button
                type="button"
                onClick={() => onNavigate('dashboard')}
                className="h-12 px-7 rounded-full bg-olive-btn text-cream-light font-sans text-body-sm font-semibold inline-flex items-center justify-center btn-dark-pill whitespace-nowrap cursor-pointer"
              >
                {t('hero_cta_primary', 'Get started')}
              </button>
              <button
                type="button"
                onClick={() => scrollToSection('how-it-works')}
                className="h-12 px-7 rounded-full bg-cream-light border border-hairline text-ink font-sans text-body-sm font-semibold inline-flex items-center justify-center btn-light-pill whitespace-nowrap cursor-pointer"
              >
                {t('hero_cta_secondary', 'How it works')}
              </button>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1 font-sans text-body-sm text-muted">
              <span className="font-semibold text-ink">{t('hero_free_leads', '25 free leads')}</span>
              <span aria-hidden="true" className="text-taupe/70">·</span>
              <span>{t('hero_note_1', 'No account needed')}</span>
              <span aria-hidden="true" className="text-taupe/70">·</span>
              <span>{t('hero_note_2', 'No card')}</span>
              <span aria-hidden="true" className="text-taupe/70">·</span>
              <a
                href="/pricing"
                onClick={(event) => {
                  event.preventDefault();
                  onNavigate('pricing');
                }}
                className="font-semibold text-ink underline underline-offset-4 hover:text-olive-btn transition-colors cursor-pointer"
              >
                {t('hero_pricing_link', 'See pricing')}
              </a>
            </div>
          </div>
        </section>

        {/* MAIN CONTENT - 3D EARTH & TRUST STRIP */}
        <main
          id="top"
          className="relative z-10 w-full max-w-[1160px] mx-auto px-6 sm:px-10 pt-14 pb-20 flex flex-col gap-24"
        >
          {/* INTERACTIVE 3D EARTH */}
          <section className="flex flex-col items-center text-center gap-6">
            {/* Photorealistic Interactive 3D Earth + Corner Preview Card */}
            <div className="relative w-full max-w-[820px] h-[340px] sm:h-[500px] mt-2 rounded-[24px] overflow-hidden bg-[radial-gradient(circle_at_50%_50%,#071b36_0%,#030b1a_52%,#010308_100%)] border border-hairline/40 shadow-[0_20px_56px_rgba(12,18,32,0.28)]">
              <Suspense
                fallback={
                  <div className="w-full h-full flex items-center justify-center">
                    <div className="w-48 h-48 sm:w-72 sm:h-72 rounded-full bg-[#1a3a6b]/30 animate-pulse" />
                  </div>
                }
              >
                <HeroRealEarth3D />
              </Suspense>

              {/* Subtle edge vignette so corner card & text stay crisp */}
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#01040a]/40 via-transparent to-[#01040a]/10"
              />

              {/* Floating Dashboard Preview Card anchored to bottom-left so Earth stays unobstructed */}
              <button
                type="button"
                onClick={() => onNavigate('dashboard')}
                className="absolute bottom-3.5 left-3.5 sm:bottom-5 sm:left-5 z-10 bg-cream-light border border-hairline rounded-card px-4 py-3 flex flex-col items-start gap-1 text-left max-w-[225px] shadow-[0_12px_32px_rgba(0,0,0,0.34)] hover:border-taupe transition-colors cursor-pointer"
              >
                <span className="font-sans text-label-xs text-muted uppercase">Sample run</span>
                <div className="flex items-baseline gap-2">
                  <span className="font-serif text-[30px] leading-none text-ink tabular-nums">{t('sample_leads_total', '1,248')}</span>
                  <span className="font-sans text-label-sm text-ink">Total Leads Found</span>
                </div>
                <div className="w-full pt-1.5 border-t border-hairline flex items-center justify-between gap-2 font-sans text-label-xs text-muted">
                  <span>{t('sample_no_website', '386')} No Website</span>
                  <span>{t('sample_emails_found', '642')} Emails Found</span>
                </div>
              </button>

              {/* Static interaction cue */}
              <div className="pointer-events-none hidden sm:flex items-center gap-1.5 absolute bottom-5 right-5 z-10 px-3 py-1.5 rounded-full bg-[#0D1322]/90 border border-white/15 text-cream-light/85 font-sans text-label-xs">
                <span className="material-symbols-outlined text-[15px]">3d_rotation</span>
                <span>Drag to rotate the globe</span>
              </div>
            </div>
          </section>

          {/* TRUST STRIP + SCROLLING NICHE MARQUEE */}
          <section aria-label="Supported industries" className="flex flex-col items-center gap-6">
            <p className="font-sans text-body-sm text-[#3F382C] font-semibold text-center">
              {t('trust_strip', 'Built for agencies finding local clients')}
            </p>

            <div className="w-full overflow-hidden py-3.5 border-y border-taupe/35 bg-cream-light/70 rounded-card-sm">
              <div className="marquee-track items-center gap-12 font-serif text-2xl text-[#4A4235]">
                {[...niches, ...niches].map((niche, idx) => (
                  <span key={`${niche}-${idx}`} className="whitespace-nowrap">
                    {niche}
                  </span>
                ))}
              </div>
            </div>
          </section>
        </main>

        {/* HOW LEADPULSE WORKS — KALEO PINNED 3-STEP SCROLL SEQUENCE */}
<HowLeadPulseWorks siteContent={siteContent} />

        {/* SEPARATOR — cream barrier so the two pinned dark sections read apart */}
        <div
          aria-hidden="true"
          className="relative z-10 bg-cream h-14 sm:h-24 border-y border-hairline/60"
        />

        {/* FEATURES — PINNED 5-STEP SCROLL SEQUENCE */}
<FeaturesPinnedSection siteContent={siteContent} />

<ProofGrid siteContent={siteContent} />

        {/* LOWER SECTIONS */}
        <div className="relative z-10 flex-1 w-full max-w-[1160px] mx-auto px-6 sm:px-10 pt-24 pb-20 flex flex-col gap-28">
          {/* PROBLEM SECTION */}
          <section className="flex flex-col gap-12">
            <h2 className="font-serif text-h2-serif text-[#241F18] font-medium text-center">
              {t('problem_title', 'Manual lead hunting stopped working')}
            </h2>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 items-stretch">
              <article
                data-lp-article
                style={{ transitionDelay: '0ms' }}
                className="lp-article-card h-full bg-cream-light border border-hairline rounded-card p-7 flex flex-col gap-3 shadow-[0_6px_22px_rgba(43,38,30,0.06)]"
              >
                <h3 className="font-serif text-card-serif text-[#241F18]">{t('problem_card_1_title', 'Maps digging eats your day')}</h3>
                <p className="font-sans text-body-md text-[#4A4235] text-pretty">
                  {t(
                    'problem_card_1_body',
                    'Opening business after business on Google Maps, checking for a website, hunting for an email — hours gone for a handful of leads.'
                  )}
                </p>
              </article>

              <article
                data-lp-article
                style={{ transitionDelay: '110ms' }}
                className="lp-article-card h-full bg-cream-light border border-hairline rounded-card p-7 flex flex-col gap-3 shadow-[0_6px_22px_rgba(43,38,30,0.06)]"
              >
                <h3 className="font-serif text-card-serif text-[#241F18]">{t('problem_card_2_title', 'Most lists are stale')}</h3>
                <p className="font-sans text-body-md text-[#4A4235] text-pretty">
                  {t(
                    'problem_card_2_body',
                    'Bought lead lists go out of date fast. Numbers change, businesses close, websites appear — and you pitch the wrong door.'
                  )}
                </p>
              </article>

              <article
                data-lp-article
                style={{ transitionDelay: '220ms' }}
                className="lp-article-card h-full bg-cream-light border border-hairline rounded-card p-7 flex flex-col gap-3 shadow-[0_6px_22px_rgba(43,38,30,0.06)]"
              >
                <h3 className="font-serif text-card-serif text-[#241F18]">{t('problem_card_3_title', 'No proof to pitch with')}</h3>
                <p className="font-sans text-body-md text-[#4A4235] text-pretty">
                  {t(
                    'problem_card_3_body',
                    'Without a real score and a real report, your outreach is just another cold email asking for trust.'
                  )}
                </p>
              </article>
            </div>
          </section>

          {/* STATS STRIP */}
          <section
            aria-label="Key metrics"
            className="py-8 px-6 bg-cream-light/85 border border-hairline rounded-card grid grid-cols-2 lg:grid-cols-4 gap-8 text-center shadow-[0_4px_18px_rgba(43,38,30,0.05)]"
          >
            <div className="flex flex-col gap-1.5">
              <span className="font-serif text-stat-serif text-[#241F18] tabular-nums">{t('sample_leads_total', '1,248')}</span>
              <span className="font-sans text-body-sm text-[#4A4235] font-medium">Total Leads Found</span>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="font-serif text-stat-serif text-[#241F18] tabular-nums">{t('sample_no_website', '386')}</span>
              <span className="font-sans text-body-sm text-[#4A4235] font-medium">No Website</span>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="font-serif text-stat-serif text-[#241F18] tabular-nums">{t('sample_emails_found', '642')}</span>
              <span className="font-sans text-body-sm text-[#4A4235] font-medium">Emails Found</span>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="font-serif text-stat-serif text-[#241F18] tabular-nums">{t('sample_accuracy', '88%')}</span>
              <span className="font-sans text-body-sm text-[#4A4235] font-medium">
                {t('sample_accuracy_note', 'No-website accuracy (410 of 464)')}
              </span>
            </div>
            <p className="col-span-2 lg:col-span-4 pt-2 border-t border-hairline font-sans text-label-xs text-muted">
              {t('sample_caption', 'Sample run — 1,248 leads from a single search. Your results depend on your market.')}
            </p>
          </section>

          {/* CLOSING CTA — REALISTIC SNOWY ALPINE MOUNTAIN + LIVE FALLING SNOW */}
          <section className="relative overflow-hidden rounded-sheet bg-[#1E232B] px-8 py-20 sm:py-24 text-center flex flex-col items-center justify-center gap-7 shadow-[0_14px_38px_rgba(24,28,36,0.18)]">
            <img
              src={copyImage(siteContent, 'cta_image_url', '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg')}
              alt="Snow-covered alpine mountain peaks at twilight"
              referrerPolicy="no-referrer"
              loading="lazy"
              decoding="async"
              className="pointer-events-none select-none absolute inset-0 w-full h-full object-cover object-center z-0"
            />
            {/* Measured atmospheric twilight scrim for realistic depth and sharp text contrast */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 z-[1] bg-gradient-to-b from-[#11161E]/62 via-[#151B24]/46 to-[#0E131A]/76"
            />
            {/* Multi-depth realistic wind-swept falling snow */}
            <RealisticSnowfall />

            <h2 className="relative z-10 font-serif text-h2-serif text-cream-light max-w-lg text-balance [text-shadow:0_2px_18px_rgba(0,0,0,0.45)]">
              {t('cta_title', 'Start harvesting leads today')}
            </h2>
            <p className="relative z-10 font-sans text-body-md text-cream-light/90 max-w-md text-pretty [text-shadow:0_1px_12px_rgba(0,0,0,0.45)]">
              {t(
                'cta_body',
                'Create a free account and get 100 credits (100 leads). 1 credit = 1 lead. No card required.'
              )}
            </p>
            <button
              type="button"
              onClick={() => onNavigate('login', { authMode: 'signup' })}
              className="relative z-10 h-12 px-8 rounded-full bg-cream-light text-[#241F18] font-sans text-body-sm font-semibold inline-flex items-center justify-center btn-light-pill shadow-[0_8px_24px_rgba(0,0,0,0.28)] cursor-pointer"
            >
              {t('cta_button', 'Create free account')}
            </button>
          </section>
        </div>

        {/* MINIMAL FOOTER WITH DYNAMIC WORDMARK ABOVE & LINKS BELOW */}
        <footer className="relative z-10 pt-6 flex flex-col gap-6 overflow-hidden">
          <LeadPulseWordmark />

          <div className="max-w-[1160px] w-full mx-auto px-6 sm:px-10 pb-8 flex flex-wrap items-center justify-between gap-4">
            <span className="font-sans text-body-sm text-[#433B2F] font-medium">{t('footer_copyright', '© 2026 LeadPulse')}</span>
            <nav aria-label="Footer" className="flex flex-wrap items-center gap-6">
              {typeof siteContent.contact_email === 'string' && siteContent.contact_email.trim() && (
                <a
                  href={`mailto:${siteContent.contact_email.trim()}`}
                  className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors"
                >
                  {siteContent.contact_email.trim()}
                </a>
              )}
              <button
                type="button"
                onClick={() => onNavigate('contact')}
                className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors cursor-pointer"
              >
                {t('footer_contact_label', 'Contact Us')}
              </button>
              <button
                type="button"
                onClick={() => setLegalModal('terms')}
                className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors cursor-pointer"
              >
                {t('footer_terms_label', 'Terms of Service')}
              </button>
              <button
                type="button"
                onClick={() => setLegalModal('privacy')}
                className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors cursor-pointer"
              >
                {t('footer_privacy_label', 'Privacy Policy')}
              </button>
            </nav>
          </div>
        </footer>
      </div>

      {/* Terms / Privacy Modal */}
      {legalModal && (
        <div
          className="fixed inset-0 z-50 bg-ink/40 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => setLegalModal(null)}
        >
          <div
            className="bg-cream-light border border-hairline rounded-card max-w-lg w-full p-6 flex flex-col gap-4 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h3 className="font-serif text-card-serif text-ink">
                {legalModal === 'terms'
                  ? t('footer_terms_label', 'Terms of Service')
                  : t('footer_privacy_label', 'Privacy Policy')}
              </h3>
              <button
                type="button"
                onClick={() => setLegalModal(null)}
                className="text-muted hover:text-ink cursor-pointer"
                aria-label="Close"
              >
                <span className="material-symbols-outlined text-[20px]">close</span>
              </button>
            </div>
            <p className="font-sans text-body-md text-muted">
              {legalModal === 'terms'
                ? t(
                    'terms_body',
                    'LeadPulse provides business discovery, publicly listed contact enrichment, and technical website SEO auditing tools for agencies and B2B consultants. Users agree to comply with applicable local outreach and data protection regulations.'
                  )
                : t(
                    'privacy_body',
                    'LeadPulse processes public business directory signals and publicly accessible HTML metadata on demand. Account details and saved workspace runs remain private to your workspace.'
                  )}
            </p>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setLegalModal(null)}
                className="h-10 px-5 rounded-full bg-olive-btn text-cream-light font-sans text-body-sm cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

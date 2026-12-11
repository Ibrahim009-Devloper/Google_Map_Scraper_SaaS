import React, { useEffect, useRef, useState } from 'react';
import { LeadPulseWordmark } from '../components/LeadPulseWordmark';
import { RealisticSnowfall } from '../components/RealisticSnowfall';
import { AppRoute } from '../types';
import { apiFetch, extractApiError, readJson } from '../utils/api';
import { copy, copyImage, type SiteContentProps } from '../utils/siteContent';

interface ContactPageProps extends SiteContentProps {
  onNavigate: (
    route: AppRoute,
    options?: { section?: string; authMode?: 'login' | 'signup' }
  ) => void;
  onToast: (msg: string) => void;
}

export const ContactPage: React.FC<ContactPageProps> = ({ onNavigate, onToast, siteContent = {} }) => {
  const t = (key: string, fallback: string) => copy(siteContent, key, fallback);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [topic, setTopic] = useState('Agency Inquiry');
  const [message, setMessage] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Developer card flies up into place once it scrolls into view.
  const devCardRef = useRef<HTMLElement | null>(null);
  const [devCardIn, setDevCardIn] = useState(false);

  useEffect(() => {
    const el = devCardRef.current;
    if (!el) {
      setDevCardIn(true);
      return;
    }
    if (typeof IntersectionObserver === 'undefined') {
      setDevCardIn(true);
      return;
    }

    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setDevCardIn(true);
          io.disconnect();
        }
      },
      { threshold: 0.2 }
    );
    io.observe(el);

    // Failsafe: if the observer never fires but the card is already on screen,
    // reveal it anyway. Off-screen cards keep waiting so the flight-in still plays.
    const timer = window.setTimeout(() => {
      const rect = el.getBoundingClientRect();
      const onScreen = rect.top < window.innerHeight && rect.bottom > 0;
      if (onScreen) setDevCardIn(true);
    }, 1500);

    return () => {
      io.disconnect();
      window.clearTimeout(timer);
    };
  }, []);

  const handleCopyEmail = async () => {
    try {
      await navigator.clipboard.writeText('info@empwr3d.io');
      onToast('Copied info@empwr3d.io');
    } catch {
      onToast('Email: info@empwr3d.io');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !email.trim() || !message.trim()) {
      setFormError('Please fill in your name, email address, and message.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setFormError('Please enter a valid email address.');
      return;
    }
    setFormError(null);
    try {
      const res = await apiFetch('/api/contact', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          email: email.trim(),
          topic: topic || 'General',
          message: message.trim(),
        }),
      });
      if (!res.ok) {
        const d = await readJson<Record<string, any>>(res, 'Could not send message').catch(() => ({} as Record<string, any>));
        throw new Error(extractApiError(d, 'Could not send message.'));
      }
      setSubmitted(true);
      onToast('Message sent to the LeadPulse team!');
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to send message.');
    }
  };

  return (
    <div className="min-h-screen bg-frame p-2 sm:p-4 lg:p-5">
      <div className="min-h-screen bg-cream rounded-sheet shadow-[0_8px_40px_rgba(63,56,44,0.06)] overflow-clip flex flex-col justify-between">
        {/* STICKY TOP NAVIGATION */}
        <header className="sticky top-0 z-30 h-[72px] bg-cream/95 backdrop-blur-md border-b border-hairline/70">
          <div className="max-w-[1160px] mx-auto h-full px-6 sm:px-10 flex items-center justify-between gap-4">
            <button
              type="button"
              onClick={() => onNavigate('landing')}
              className="flex items-center gap-2.5 cursor-pointer group"
            >
              <div className="w-8 h-8 rounded-[9px] brand-gradient flex items-center justify-center shadow-xs transition-transform group-hover:scale-105">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path
                    d="M3 12h4.2l2.3-6.2 4.3 12.4 2.4-6.2H21"
                    stroke="white"
                    strokeWidth="2.3"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </div>
              <span className="font-serif text-[21px] text-[#241F18] tracking-tight font-medium">
                LeadPulse
              </span>
            </button>

            <nav aria-label="Primary" className="hidden md:flex items-center gap-7">
              <button
                type="button"
                onClick={() => onNavigate('landing')}
                className="font-sans text-body-sm text-[#433B2F] hover:text-[#241F18] font-medium transition-colors cursor-pointer"
              >
                Home
              </button>
              <button
                type="button"
                onClick={() => onNavigate('landing', { section: 'features' })}
                className="font-sans text-body-sm text-[#433B2F] hover:text-[#241F18] font-medium transition-colors cursor-pointer"
              >
                Features
              </button>
              <button
                type="button"
                onClick={() => onNavigate('landing', { section: 'how-it-works' })}
                className="font-sans text-body-sm text-[#433B2F] hover:text-[#241F18] font-medium transition-colors cursor-pointer"
              >
                How it works
              </button>
            </nav>

            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'login' })}
                className="font-sans text-body-sm text-[#241F18] hover:opacity-75 font-semibold px-3 py-2 cursor-pointer"
              >
                Log in
              </button>
              <button
                type="button"
                onClick={() => onNavigate('login', { authMode: 'signup' })}
                className="h-10 px-5 rounded-full bg-olive-btn text-cream-light font-sans text-body-sm font-medium inline-flex items-center justify-center btn-dark-pill cursor-pointer"
              >
                Start free run
              </button>
            </div>
          </div>
        </header>

        {/* CONTACT & ABOUT CONTENT */}
        <main className="max-w-[1160px] w-full mx-auto px-6 sm:px-10 py-14 sm:py-20 flex flex-col gap-16">
          {/* HERO HEADER */}
          <section className="flex flex-col gap-5 max-w-3xl">
            <button
              type="button"
              onClick={() => onNavigate('landing')}
              className="w-fit inline-flex items-center gap-1.5 font-sans text-body-sm text-[#574E40] hover:text-[#241F18] transition-colors cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]">arrow_back</span>
              <span>Back to landing page</span>
            </button>
            <p className="font-sans text-label-sm uppercase tracking-[0.14em] text-muted">
              Contact Us &amp; About LeadPulse
            </p>
            <h1 className="font-serif text-hero-serif text-[#241F18] font-medium text-balance">
              {t('contact_hero_title', 'Built for agencies that pitch with real proof.')}
            </h1>
            <p className="font-sans text-body-lg text-[#4A4235] text-pretty">
              {t(
                'contact_hero_body',
                'LeadPulse helps web agencies, local SEO specialists, and B2B consultants discover qualified local businesses directly from live Google Maps signals, enrich public contact details, and generate client-ready white-label SEO audit reports in minutes.'
              )}
            </p>
          </section>

          {/* ABOUT US & DIRECT CONTACT GRID */}
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            {/* LEFT COLUMN: ABOUT US + CONTACT INFO */}
            <div className="lg:col-span-6 flex flex-col gap-6">
              <article className="bg-cream-light border border-hairline rounded-card p-8 flex flex-col gap-5 shadow-[0_6px_22px_rgba(43,38,30,0.05)]">
                <h2 className="font-serif text-card-serif text-[#241F18]">About LeadPulse</h2>
                <p className="font-sans text-body-md text-[#4A4235] leading-relaxed">
                  Traditional lead lists go stale within weeks. Numbers disconnect, businesses build
                  new sites, and generic cold outreach fails because there is no real diagnostic proof
                  behind the pitch.
                </p>
                <p className="font-sans text-body-md text-[#4A4235] leading-relaxed">
                  We built LeadPulse to replace guesswork with live field intelligence. Type a market
                  in plain English, and our 10-worker scanning pipeline checks Google Maps profiles,
                  verifies whether a business truly lacks a website, surfaces public business emails,
                  and scores every opportunity with an instant technical SEO breakdown.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-4 border-t border-hairline">
                  <div>
                    <p className="font-serif text-[26px] text-[#241F18] leading-tight">10x</p>
                    <p className="font-sans text-label-sm text-muted mt-1">Parallel Workers</p>
                  </div>
                  <div>
                    <p className="font-serif text-[26px] text-[#241F18] leading-tight">2–4m</p>
                    <p className="font-sans text-label-sm text-muted mt-1">Per Market Scan</p>
                  </div>
                  <div>
                    <p className="font-serif text-[26px] text-[#241F18] leading-tight">100%</p>
                    <p className="font-sans text-label-sm text-muted mt-1">Live Public Data</p>
                  </div>
                </div>
              </article>




              {/* CONTACT CHANNELS */}
              <article className="bg-cream-light border border-hairline rounded-card p-8 flex flex-col gap-5 shadow-[0_6px_22px_rgba(43,38,30,0.05)]">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-serif text-card-serif text-[#241F18]">Contact Details</h2>
                  <span className="font-sans text-label-xs uppercase tracking-[0.1em] text-muted">
                    Direct Channels
                  </span>
                </div>

                <div className="divide-y divide-hairline">
                  <div className="py-3.5 flex items-center justify-between gap-4">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-9 h-9 rounded-[10px] bg-peach/70 flex items-center justify-center text-[#241F18] shrink-0">
                        <span className="material-symbols-outlined text-[18px]">mail</span>
                      </div>
                      <div className="min-w-0">
                        <p className="font-sans text-label-xs uppercase tracking-wide text-muted">
                          Email
                        </p>
                        <a
                          href={`mailto:${t('contact_info_email', 'info@empwr3d.io')}`}
                          className="font-sans text-body-md font-medium text-[#241F18] hover:underline truncate block"
                        >
                          {t('contact_info_email', 'info@empwr3d.io')}
                        </a>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={handleCopyEmail}
                      className="h-8 px-3 rounded-full border border-hairline bg-cream text-[#433B2F] hover:text-[#241F18] font-sans text-label-sm cursor-pointer shrink-0 transition-colors"
                    >
                      Copy
                    </button>
                  </div>

                  <div className="py-3.5 flex items-center gap-3">
                    <div className="w-9 h-9 rounded-[10px] bg-cream border border-hairline flex items-center justify-center text-muted shrink-0">
                      <span className="material-symbols-outlined text-[18px]">call</span>
                    </div>
                    <div>
                      <p className="font-sans text-label-xs uppercase tracking-wide text-muted">
                        Phone
                      </p>
                      <p className="font-sans text-body-md text-muted min-h-[24px]" aria-label="Phone not provided">
                        {' '}
                      </p>
                    </div>
                  </div>

                  <div className="py-3.5 flex items-center gap-3">
                    <div className="w-9 h-9 rounded-[10px] bg-cream border border-hairline flex items-center justify-center text-muted shrink-0">
                      <span className="material-symbols-outlined text-[18px]">work</span>
                    </div>
                    <div>
                      <p className="font-sans text-label-xs uppercase tracking-wide text-muted">
                        LinkedIn
                      </p>
                      <p className="font-sans text-body-md text-muted min-h-[24px]" aria-label="LinkedIn not provided">
                        {' '}
                      </p>
                    </div>
                  </div>

                  <div className="py-3.5 flex items-center gap-3">
                    <div className="w-9 h-9 rounded-[10px] bg-cream border border-hairline flex items-center justify-center text-muted shrink-0">
                      <span className="material-symbols-outlined text-[18px]">photo_camera</span>
                    </div>
                    <div>
                      <p className="font-sans text-label-xs uppercase tracking-wide text-muted">
                        Instagram
                      </p>
                      <p className="font-sans text-body-md text-muted min-h-[24px]" aria-label="Instagram not provided">
                        {' '}
                      </p>
                    </div>
                  </div>
                </div>
              </article>
            </div>

            {/* RIGHT COLUMN: CONTACT FORM + ABOUT DEVELOPER */}
            <div className="lg:col-span-6 flex flex-col gap-6">
              <article className="bg-cream-light border border-hairline rounded-card p-8 flex flex-col gap-5 shadow-[0_6px_22px_rgba(43,38,30,0.05)]">
                <div>
                  <h2 className="font-serif text-card-serif text-[#241F18]">Send us a message</h2>
                  <p className="font-sans text-body-sm text-muted mt-1">
                    Questions about agency plans, custom audits, or partnerships? Write to us below.
                  </p>
                </div>

                {submitted ? (
                  <div className="rounded-card-sm border border-hairline bg-cream p-6 flex flex-col gap-4">
                    <div className="flex items-center gap-2.5 text-[#065F46]">
                      <span className="material-symbols-outlined text-[22px]">check_circle</span>
                      <p className="font-sans text-body-md font-semibold">
                        Message ready to send
                      </p>
                    </div>
                    <p className="font-sans text-body-sm text-[#4A4235]">
                      Thanks, {name}. You can send this directly to{' '}
                      <span className="font-semibold text-[#241F18]">info@empwr3d.io</span> using
                      your email client or send another inquiry below.
                    </p>
                    <div className="flex flex-wrap items-center gap-3">
                      <a
                        href={`mailto:info@empwr3d.io?subject=${encodeURIComponent(
                          `[LeadPulse - ${topic}] from ${name}`
                        )}&body=${encodeURIComponent(`${message}\n\nReply to: ${email}`)}`}
                        className="h-10 px-5 rounded-full bg-olive-btn text-cream-light font-sans text-body-sm font-medium inline-flex items-center gap-2 btn-dark-pill"
                      >
                        <span>Open in Email App</span>
                        <span className="material-symbols-outlined text-[16px]">arrow_outward</span>
                      </a>
                      <button
                        type="button"
                        onClick={() => {
                          setSubmitted(false);
                          setMessage('');
                        }}
                        className="h-10 px-4 rounded-full border border-hairline text-[#433B2F] font-sans text-body-sm hover:text-[#241F18] cursor-pointer"
                      >
                        Write another
                      </button>
                    </div>
                  </div>
                ) : (
                  <form onSubmit={handleSubmit} className="flex flex-col gap-4" noValidate>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <label className="flex flex-col gap-1.5">
                        <span className="font-sans text-label-sm text-[#433B2F]">Your Name</span>
                        <input
                          type="text"
                          value={name}
                          onChange={(e) => setName(e.target.value)}
                          placeholder="Ibrahim Shake"
                          className="h-11 px-3.5 rounded-[12px] bg-cream border border-hairline font-sans text-body-md text-[#241F18] placeholder:text-taupe focus:outline-none focus:border-olive-btn"
                        />
                      </label>
                      <label className="flex flex-col gap-1.5">
                        <span className="font-sans text-label-sm text-[#433B2F]">Email Address</span>
                        <input
                          type="email"
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          placeholder="you@agency.com"
                          className="h-11 px-3.5 rounded-[12px] bg-cream border border-hairline font-sans text-body-md text-[#241F18] placeholder:text-taupe focus:outline-none focus:border-olive-btn"
                        />
                      </label>
                    </div>

                    <label className="flex flex-col gap-1.5">
                      <span className="font-sans text-label-sm text-[#433B2F]">Topic</span>
                      <select
                        value={topic}
                        onChange={(e) => setTopic(e.target.value)}
                        className="h-11 px-3.5 rounded-[12px] bg-cream border border-hairline font-sans text-body-md text-[#241F18] focus:outline-none focus:border-olive-btn"
                      >
                        <option value="Agency Inquiry">Agency Inquiry</option>
                        <option value="White-Label Reports">White-Label Reports</option>
                        <option value="Technical Support">Technical Support</option>
                        <option value="Partnership">Partnership</option>
                      </select>
                    </label>

                    <label className="flex flex-col gap-1.5">
                      <span className="font-sans text-label-sm text-[#433B2F]">Message</span>
                      <textarea
                        rows={4}
                        value={message}
                        onChange={(e) => setMessage(e.target.value)}
                        placeholder="Tell us about your agency or how we can help..."
                        className="p-3.5 rounded-[12px] bg-cream border border-hairline font-sans text-body-md text-[#241F18] placeholder:text-taupe focus:outline-none focus:border-olive-btn resize-y"
                      />
                    </label>

                    {formError && (
                      <p className="font-sans text-body-sm text-accent-red">{formError}</p>
                    )}

                    <button
                      type="submit"
                      className="h-11 px-6 rounded-full bg-olive-btn text-cream-light font-sans text-body-sm font-medium inline-flex items-center justify-center gap-2 btn-dark-pill cursor-pointer w-full sm:w-fit"
                    >
                      <span>Send Message</span>
                      <span className="material-symbols-outlined text-[17px]">send</span>
                    </button>
                  </form>
                )}
              </article>

              {/* ABOUT DEVELOPER SECTION */}
              <article
                ref={devCardRef}
                className={`dev-card${devCardIn ? ' is-in' : ''} relative overflow-hidden rounded-card bg-[#1E232B] border border-cream-light/12 p-8 flex flex-col gap-5 shadow-[0_12px_32px_rgba(24,28,36,0.14)]`}
              >
                {/* Realistic snowy alpine forest backdrop */}
                <img
                  src={copyImage(siteContent, 'contact_hero_image_url', '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg')}
                  alt=""
                  aria-hidden="true"
                  loading="lazy"
                  decoding="async"
                  className="pointer-events-none select-none absolute inset-0 w-full h-full object-cover object-center z-0 scale-[1.06]"
                />
                {/* Deep charcoal scrim keeps text contrast while letting the forest read */}
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 z-[1] bg-gradient-to-b from-[#141922]/66 via-[#1A2029]/60 to-[#0D1219]/80"
                />
                {/* Wind-swept falling snow */}
                <RealisticSnowfall />

                <div className="relative z-10 flex flex-col gap-5">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex flex-col gap-1">
                    <span className="font-sans text-label-xs uppercase tracking-[0.14em] text-peach">
                      About Developer
                    </span>
                    <h2 className="font-serif text-card-serif text-cream-light">
                      Ibrahim Shake
                    </h2>
                  </div>
                  <div className="w-11 h-11 rounded-[12px] bg-cream-light/10 border border-cream-light/15 flex items-center justify-center text-peach shrink-0">
                    <span className="material-symbols-outlined text-[22px]">code</span>
                  </div>
                </div>

                <p className="font-sans text-body-md text-cream-light/92 leading-relaxed [text-shadow:0_1px_2px_rgba(12,17,24,0.55)]">
                  LeadPulse is designed and engineered by Ibrahim Shake — focused on building
                  high-performance web products, lead discovery engines, and refined user interfaces.
                  Explore more projects, case studies, and engineering work on the portfolio website.
                </p>

                <div className="pt-2 flex flex-wrap items-center justify-between gap-4 border-t border-cream-light/15">
                  <div className="flex flex-col">
                    <span className="font-sans text-label-xs uppercase tracking-wider text-cream-light/60">
                      Portfolio Website
                    </span>
                    <span className="font-mono text-body-sm text-cream-light">
                      https://ibrahimshake.devs.li/
                    </span>
                  </div>
                  <a
                    href="https://ibrahimshake.devs.li/"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="h-10 px-5 rounded-full bg-cream-light text-[#241F18] font-sans text-body-sm font-semibold inline-flex items-center gap-2 btn-light-pill"
                  >
                    <span>Visit Portfolio</span>
                    <span className="material-symbols-outlined text-[17px]">arrow_outward</span>
                  </a>
                </div>
                </div>
              </article>
            </div>
          </section>
        </main>

        {/* FOOTER WITH DYNAMIC WORDMARK ABOVE & LINKS BELOW */}
        <footer className="relative z-10 pt-6 flex flex-col gap-6 overflow-hidden">
          <LeadPulseWordmark />

          <div className="max-w-[1160px] w-full mx-auto px-6 sm:px-10 pb-8 flex flex-wrap items-center justify-between gap-4">
            <span className="font-sans text-body-sm text-[#433B2F] font-medium">© 2026 LeadPulse</span>
            <nav aria-label="Footer" className="flex items-center gap-6">
              <button
                type="button"
                onClick={() => onNavigate('landing')}
                className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors cursor-pointer"
              >
                Home
              </button>
              <a
                href="https://ibrahimshake.devs.li/"
                target="_blank"
                rel="noopener noreferrer"
                className="font-sans text-body-sm text-[#433B2F] font-medium hover:text-[#241F18] transition-colors"
              >
                Developer Portfolio
              </a>
            </nav>
          </div>
        </footer>
      </div>
    </div>
  );
};

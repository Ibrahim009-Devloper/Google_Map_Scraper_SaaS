import React, { useEffect, useRef } from 'react';
import { RealisticSnowfall } from './RealisticSnowfall';

interface FeatureStepConfig {
  title: string;
  paragraph: string;
  bullets: string[];
  imageSrc: string;
  imageAlt: string;
  backdropSrc: string;
  backdropAlt: string;
  backdropClassName?: string;
}

const WORD_STAGGER = 12; // ms per word — crisp & smooth alongside card entrance

const FEATURE_STEPS: FeatureStepConfig[] = [
  {
    title: 'No-website businesses, ready to pitch',
    paragraph:
      'Find real local businesses that still do not have a website of their own — the easiest prospects to sell a new site to.',
    bullets: [
      'Checks whether a listed link is a real business site or just a social page',
      'Filters out third-party directories so you never waste time on dead leads',
      'Marks social-only businesses clearly for fast outreach',
    ],
    imageSrc: '/src/assets/images/feat_storefront_dusk_1796656360337.jpg',
    imageAlt:
      'Warmly lit artisan bakery and workshop storefront along a quiet cobblestone lane at blue hour',
    backdropSrc: '/src/assets/images/feat_bg_fjord_1796656360154.jpg',
    backdropAlt:
      'Dramatic dark Nordic mountain cliffs and pine ridges reflected in still fjord waters',
  },
  {
    title: 'Verified emails from real websites',
    paragraph:
      'Collect working business email addresses straight from the company’s own website instead of guessing or buying stale lists.',
    bullets: [
      'Visits Contact, About, and team pages automatically to find real emails',
      'Blocks directory, helpdesk, and spam-trap addresses before export',
      'When you ask for verified emails, only leads with a confirmed email appear',
    ],
    imageSrc: '/src/assets/images/feat_email_correspondence_1796656360824.jpg',
    imageAlt:
      'Overhead view of a dark walnut desk with a silver laptop, linen letterhead cards and fountain pen',
    backdropSrc: '/assets/aistudio/pine-watt-2Hzmz15wGik-unsplash_20047f6c.jpg',
    backdropAlt: 'Misty evergreen forest ridge veiled in cool mountain fog',
  },
  {
    title: 'Instant 0–100 SEO health score',
    paragraph:
      'Spot weak, slow, or outdated business websites at a glance so you know who needs help most and what to pitch first.',
    bullets: [
      'Gives every website a clear 0–100 health score and pitch priority',
      'Lists missing page titles, broken links, and security issues clearly',
      'Loads Google PageSpeed and site authority on demand for any lead',
    ],
    imageSrc: '/src/assets/images/feat_seo_observatory_1796656359878.jpg',
    imageAlt:
      'Modern coastal glass skyline illuminated in warm amber and deep cobalt at twilight',
    backdropSrc: '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg',
    backdropAlt: 'Snow-covered alpine mountain peaks at dusk',
  },
  {
    title: 'White-label reports and exports',
    paragraph:
      'Turn any audit into a polished client PDF under your agency’s name, or download clean spreadsheets ready for your team.',
    bullets: [
      'Add your own agency logo, brand name, and colors to every PDF report',
      'Export CSV, JSON, or a 3-sheet Excel workbook in a single click',
      'Every Excel report sorts website fixes from most urgent to minor',
    ],
    imageSrc: '/src/assets/images/feat_brand_report_1796656361032.jpg',
    imageAlt:
      'Minimalist cream linen-bound brand report open on travertine stone in warm studio light',
    backdropSrc: '/src/assets/images/feat_bg_fjord_1796656360154.jpg',
    backdropAlt: 'Atmospheric dark coastal cliffs and still twilight water',
    backdropClassName: 'how-city-img--nocturne',
  },
  {
    title: 'Ask for any rule in plain English',
    paragraph:
      'Search for specific business conditions — like restaurants offering online delivery without table booking, companies hiring a role, or shops selling a specific item.',
    bullets: [
      'Reads careers pages, job boards, menus, and online catalogs automatically',
      'Checks yes-and-no rules together (for example: online order, no table booking)',
      'Shows the exact website link and quote that proved every match',
    ],
    imageSrc: '/src/assets/images/feat_ai_prompts_1796986369261.jpg',
    imageAlt:
      'Warm wooden desk lamp glowing over an open notebook, pen and coffee mug on a dark table',
    backdropSrc: '/src/assets/images/feat_bg_fjord_1796656360154.jpg',
    backdropAlt:
      'Dramatic dark Nordic mountain cliffs and pine ridges reflected in still fjord waters',
  },
  {
    title: 'Smart filters at agency speed',
    paragraph:
      'Combine exact star ratings, review counts, and multi-neighborhood city searches to build clean lists fast without duplicates.',
    bullets: [
      'Filter by exact ratings (like under 4 stars) and review ranges',
      'Splits big cities into local neighborhoods — 500 leads in ~90 seconds',
      'Removes duplicate businesses across neighborhoods automatically',
    ],
    imageSrc: '/src/assets/images/earth_satellite_map_1796642090941.jpg',
    imageAlt:
      'Detailed satellite view of illuminated city neighborhoods and road networks from above',
    backdropSrc: '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg',
    backdropAlt: 'Snow-covered alpine mountain peaks at dusk',
  },
];

function renderWordSpans(text: string, startDelay: number) {
  const words = text.trim().split(/\s+/);
  return words.map((word, idx) => (
    <React.Fragment key={`${word}-${idx}`}>
      <span className="w" style={{ transitionDelay: `${startDelay + idx * WORD_STAGGER}ms` }}>
        {word}
      </span>
      {idx < words.length - 1 ? ' ' : null}
    </React.Fragment>
  ));
}

export const FeaturesPinnedSection: React.FC = () => {
  const sectionRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const stepRefs = useRef<Array<HTMLDivElement | null>>([]);
  const backdropRefs = useRef<Array<HTMLImageElement | null>>([]);

  useEffect(() => {
    const section = sectionRef.current;
    const stage = stageRef.current;
    if (!section || !stage) return;

    const reduceMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) return;

    section.classList.add('live');

    const steps = stepRefs.current;
    const backdrops = backdropRefs.current;
    let rafPending = false;
    let rafId = 0;
    let disposed = false;
    let lastStateKey = -1;
    let lastBackdropIndex = 0;
    let hasEntered = false;

    const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);

    const applyStates = (activeIndex: number, entered: boolean) => {
      for (let i = 0; i < steps.length; i++) {
        const step = steps[i];
        if (!step) continue;

        if (!entered) {
          step.dataset.state = 'upcoming';
          step.classList.remove('on');
          continue;
        }

        if (i < activeIndex) {
          step.dataset.state = 'past';
          step.classList.remove('on');
        } else if (i === activeIndex) {
          step.dataset.state = 'active';
          step.classList.add('on');
        } else {
          step.dataset.state = 'upcoming';
          step.classList.remove('on');
        }
      }

      if (activeIndex !== lastBackdropIndex) {
        lastBackdropIndex = activeIndex;
        for (let i = 0; i < backdrops.length; i++) {
          backdrops[i]?.classList.toggle('is-active', i === activeIndex);
        }
      }
    };

    const render = () => {
      rafPending = false;
      if (disposed) return;

      const rect = section.getBoundingClientRect();
      const total = section.offsetHeight - window.innerHeight;
      const p = total > 0 ? clamp01(-rect.top / total) : 0;

      if (!hasEntered && rect.top <= window.innerHeight * 0.9 && rect.bottom > 60) {
        hasEntered = true;
      }

      const activeIndex = Math.min(FEATURE_STEPS.length - 1, Math.floor(p * FEATURE_STEPS.length));
      const stateKey = hasEntered ? activeIndex : -2;

      if (stateKey !== lastStateKey) {
        lastStateKey = stateKey;
        applyStates(activeIndex, hasEntered);
      }
    };

    const schedule = () => {
      if (!rafPending && !disposed) {
        rafPending = true;
        rafId = requestAnimationFrame(render);
      }
    };

    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    render();

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      section.classList.remove('live');
      steps.forEach((step) => {
        if (!step) return;
        step.classList.remove('on');
        delete step.dataset.state;
      });
      backdrops.forEach((img, idx) => {
        img?.classList.toggle('is-active', idx === 0);
      });
    };
  }, []);

  return (
    <section
      ref={sectionRef}
      className="how how--features"
      id="features"
      aria-label="Features"
    >
      <div className="how-pin">
        <div className="how-bg" aria-hidden="true">
          {FEATURE_STEPS.map((step, i) => (
            <img
              key={`${step.title}-${i}`}
              ref={(el) => {
                backdropRefs.current[i] = el;
              }}
              src={step.backdropSrc}
              alt={step.backdropAlt}
              referrerPolicy="no-referrer"
              loading={i === 0 ? undefined : 'lazy'}
              decoding="async"
              className={`how-city-img${step.backdropClassName ? ` ${step.backdropClassName}` : ''}${
                i === 0 ? ' is-active' : ''
              }`}
            />
          ))}
          <div className="how-scrim" />
          <RealisticSnowfall />
        </div>

        <div className="how-inner">
          <div className="how-head">
            <p className="eyebrow">Features</p>
            <h2 className="headline">Everything you need to win local clients.</h2>
          </div>

          <div ref={stageRef} className="how-stage">
            {FEATURE_STEPS.map((step, i) => {
              const titleWords = step.title.trim().split(/\s+/);
              const paraWords = step.paragraph.trim().split(/\s+/);
              const afterTitle = 20 + titleWords.length * WORD_STAGGER;
              const ruleDelay = afterTitle + 10;
              const paraStartDelay = afterTitle + 40;
              let nextDelay = paraStartDelay + paraWords.length * WORD_STAGGER + 30;

              return (
                <div
                  key={step.title}
                  ref={(el) => {
                    stepRefs.current[i] = el;
                  }}
                  className="how-step"
                >
                  <div className="how-detail">
                    <h3>{renderWordSpans(step.title, 20)}</h3>
                    <svg
                      className="how-rule"
                      style={{ transitionDelay: `${ruleDelay}ms` }}
                      width="100"
                      height="6"
                      viewBox="0 0 100 6"
                      fill="none"
                      aria-hidden="true"
                    >
                      <path
                        d="M1 3.2 C 10 1.2, 18 5, 27 3.4 C 36 1.8, 44 4.6, 53 3.1 C 62 1.6, 70 4.9, 79 3.3 C 87 1.9, 94 4.2, 99 3"
                        stroke="#FDF9F0"
                        strokeOpacity="0.88"
                        strokeWidth="1.2"
                        strokeLinecap="round"
                      />
                    </svg>
                    <p>{renderWordSpans(step.paragraph, paraStartDelay)}</p>
                    <ul className="how-bullets">
                      {step.bullets.map((bullet, bIdx) => {
                        const bDelay = nextDelay;
                        const bWords = bullet.trim().split(/\s+/);
                        nextDelay += bWords.length * WORD_STAGGER + 24;
                        return (
                          <li key={bIdx}>
                            <span
                              className="how-bullet-dot"
                              style={{ transitionDelay: `${bDelay}ms` }}
                              aria-hidden="true"
                            />
                            <span>{renderWordSpans(bullet, bDelay)}</span>
                          </li>
                        );
                      })}
                    </ul>
                  </div>

                  <figure className="how-card">
                    <img
                      src={step.imageSrc}
                      alt={step.imageAlt}
                      referrerPolicy="no-referrer"
                      loading="lazy"
                    />
                  </figure>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
};

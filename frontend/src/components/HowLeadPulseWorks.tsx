import React, { useEffect, useRef } from 'react';
import { RealisticSnowfall } from './RealisticSnowfall';
import { copy, copyImage, type SiteContentProps } from '../utils/siteContent';

interface HowStepConfig {
  title: string;
  paragraph: string;
  bullets: string[];
  imageSrc: string;
  imageAlt: string;
  cityImageSrc: string;
  cityImageAlt: string;
}

const WORD_STAGGER = 12; // ms per word — crisp & smooth alongside card entrance

const HOW_STEPS: HowStepConfig[] = [
  {
    title: 'Describe who you want',
    paragraph:
      'Just type a simple sentence in plain English — who you want, where they are, and what matters to you.',
    bullets: [
      'Write like you talk — no complex menus or toggle switches needed',
      'Works for any city, neighborhood, or specific type of business',
      'Automatically picks the right website and email checks for your search',
    ],
    imageSrc: '/src/assets/images/kaleo_map_1796622968192.jpg',
    imageAlt:
      'A large location pin standing on a city map, with smaller pins marking businesses around it',
    cityImageSrc: '/src/assets/images/snowy_city_london_1796632059278.jpg',
    cityImageAlt: 'Snowfall over an East London brick street at winter dusk',
  },
  {
    title: 'LeadPulse checks every site',
    paragraph:
      'We collect matching businesses from Google Maps, visit their real websites, and verify every detail before it reaches your list.',
    bullets: [
      'Finds businesses with no website, or checks active websites in seconds',
      'Pulls real public emails directly from Contact and About pages',
      'Delivers up to 500 clean, duplicate-free leads in about 90 seconds',
    ],
    imageSrc: '/src/assets/images/kaleo_workspace_1796622970102.jpg',
    imageAlt:
      'A quiet workspace close-up — laptop, open notebook and a cup of coffee on a dark desk',
    cityImageSrc: '/src/assets/images/snowy_city_manhattan_1796632059456.jpg',
    cityImageAlt: 'Snowy New York City avenue glowing softly at winter twilight',
  },
  {
    title: 'Export and win the client',
    paragraph:
      'Download a clean spreadsheet ready for outreach, or send a branded SEO report showing the business exactly what to fix.',
    bullets: [
      'Download CSV, JSON, or a ready-to-use 3-sheet Excel workbook',
      'Copy verified emails and phone numbers with a single click',
      'Create a white-label PDF report featuring your own logo and colors',
    ],
    imageSrc: '/src/assets/images/kaleo_aerial_1796622970334.jpg',
    imageAlt:
      'An aerial view straight down over a city street intersection, crosswalks and tram lines',
    cityImageSrc: '/src/assets/images/snowy_city_zurich_1796632147510.jpg',
    cityImageAlt: 'Snow-covered European city rooftops and riverfront in Zurich at winter twilight',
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

export const HowLeadPulseWorks: React.FC<SiteContentProps> = ({ siteContent = {} }) => {
  // Admin console (#content) can rewrite the section headline and the 3 steps;
  // images and layout stay shipped as-is.
  const steps = HOW_STEPS.map((step, idx) => ({
    ...step,
    title: copy(siteContent, `how_step_${idx + 1}_title`, step.title),
    paragraph: copy(siteContent, `how_step_${idx + 1}_body`, step.paragraph),
    imageSrc: copyImage(siteContent, `how_step_${idx + 1}_image_url`, step.imageSrc),
  }));
  const sectionRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const stepRefs = useRef<Array<HTMLDivElement | null>>([]);
  const cityImgRefs = useRef<Array<HTMLImageElement | null>>([]);

  useEffect(() => {
    const howSection = sectionRef.current;
    const howStage = stageRef.current;
    if (!howSection || !howStage) return;

    const reduceMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) return;

    howSection.classList.add('live');

    const howSteps = stepRefs.current;
    const cityImgs = cityImgRefs.current;
    let rafPending = false;
    let rafId = 0;
    let disposed = false;
    let lastStateKey = -1;
    let lastCityIndex = 0;
    let hasEntered = false;

    const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);

    const applyStates = (activeIndex: number, entered: boolean) => {
      for (let i = 0; i < howSteps.length; i++) {
        const step = howSteps[i];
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

      if (activeIndex !== lastCityIndex) {
        lastCityIndex = activeIndex;
        for (let i = 0; i < cityImgs.length; i++) {
          cityImgs[i]?.classList.toggle('is-active', i === activeIndex);
        }
      }
    };

    const renderHow = () => {
      rafPending = false;
      if (disposed) return;

      const rect = howSection.getBoundingClientRect();
      const total = howSection.offsetHeight - window.innerHeight;
      const p = total > 0 ? clamp01(-rect.top / total) : 0;

      if (!hasEntered && rect.top <= window.innerHeight * 0.9 && rect.bottom > 60) {
        hasEntered = true;
      }

      const activeIndex = p < 0.33 ? 0 : p < 0.67 ? 1 : 2;
      const stateKey = hasEntered ? activeIndex : -2;

      if (stateKey !== lastStateKey) {
        lastStateKey = stateKey;
        applyStates(activeIndex, hasEntered);
      }
    };

    const scheduleHow = () => {
      if (!rafPending && !disposed) {
        rafPending = true;
        rafId = requestAnimationFrame(renderHow);
      }
    };

    window.addEventListener('scroll', scheduleHow, { passive: true });
    window.addEventListener('resize', scheduleHow);
    renderHow();

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('scroll', scheduleHow);
      window.removeEventListener('resize', scheduleHow);
      howSection.classList.remove('live');
      howSteps.forEach((step) => {
        if (!step) return;
        step.classList.remove('on');
        delete step.dataset.state;
      });
      cityImgs.forEach((img, idx) => {
        img?.classList.toggle('is-active', idx === 0);
      });
    };
  }, []);

  return (
    <section
      ref={sectionRef}
      className="how"
      id="how-it-works"
      aria-label="How LeadPulse works"
    >
      <div className="how-pin">
        <div className="how-bg" aria-hidden="true">
          {HOW_STEPS.map((step, i) => (
            <img
              key={step.cityImageSrc}
              ref={(el) => {
                cityImgRefs.current[i] = el;
              }}
              src={step.cityImageSrc}
              alt={step.cityImageAlt}
              referrerPolicy="no-referrer"
              loading={i === 0 ? undefined : 'lazy'}
              decoding="async"
              className={`how-city-img${i === 0 ? ' is-active' : ''}`}
            />
          ))}
          <div className="how-scrim" />
          <RealisticSnowfall />
        </div>

        <div className="how-inner">
          <div className="how-head">
            <p className="eyebrow">How it works</p>
            <h2 className="headline">{copy(siteContent, 'how_title', 'How LeadPulse works.')}</h2>
          </div>

          <div ref={stageRef} className="how-stage">
            {steps.map((step, i) => {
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

import React, { useEffect, useRef } from 'react';
import { RealisticSnowfall } from './RealisticSnowfall';

interface FeatureStepConfig {
  title: string;
  paragraph: string;
  imageSrc: string;
  imageAlt: string;
  backdropSrc: string;
  backdropAlt: string;
  backdropClassName?: string;
}

const WORD_STAGGER = 16; // ms per word — crisp & smooth alongside card entrance

const FEATURE_STEPS: FeatureStepConfig[] = [
  {
    title: 'No-website leads, ready to pitch',
    paragraph:
      '386 of 1,248 leads in a single run had no website at all — the easiest pitch in local marketing. 88% accuracy on No Website detection, verified across 464 checked rows.',
    imageSrc: '/src/assets/images/feat_storefront_dusk_1796656360337.jpg',
    imageAlt:
      'Warmly lit artisan bakery and workshop storefront along a quiet cobblestone lane at blue hour',
    backdropSrc: '/src/assets/images/feat_bg_fjord_1796656360154.jpg',
    backdropAlt:
      'Dramatic dark Nordic mountain cliffs and pine ridges reflected in still fjord waters',
  },
  {
    title: 'Verified public emails',
    paragraph:
      '642 emails found in the same run. Only businesses with a real public email make the list when you switch Must Have Email on. Every email is taken from the business’s own website.',
    imageSrc: '/src/assets/images/feat_email_correspondence_1796656360824.jpg',
    imageAlt:
      'Overhead view of a dark walnut desk with a silver laptop, linen letterhead cards and fountain pen',
    backdropSrc: '/assets/aistudio/pine-watt-2Hzmz15wGik-unsplash_20047f6c.jpg',
    backdropAlt: 'Misty evergreen forest ridge veiled in cool mountain fog',
  },
  {
    title: 'SEO score on every lead',
    paragraph:
      'Every website gets a free technical SEO audit with a 0–100 score and a pitch priority — Critical, High, Medium or Low. PageSpeed and PageRank load on demand, one lead at a time.',
    imageSrc: '/src/assets/images/feat_seo_observatory_1796656359878.jpg',
    imageAlt:
      'Modern coastal glass skyline illuminated in warm amber and deep cobalt at twilight',
    backdropSrc: '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg',
    backdropAlt: 'Snow-covered alpine mountain peaks at dusk',
  },
  {
    title: 'Your report, your brand',
    paragraph:
      'Open any lead’s full SEO report and download a white-label PDF with your agency’s name, logo and colours. One click, client-ready.',
    imageSrc: '/src/assets/images/feat_brand_report_1796656361032.jpg',
    imageAlt:
      'Minimalist cream linen-bound brand report open on travertine stone in warm studio light',
    backdropSrc: '/src/assets/images/feat_bg_fjord_1796656360154.jpg',
    backdropAlt: 'Atmospheric dark coastal cliffs and still twilight water',
    backdropClassName: 'how-city-img--nocturne',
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

      const activeIndex = p < 0.25 ? 0 : p < 0.5 ? 1 : p < 0.75 ? 2 : 3;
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
            <h2 className="headline">Built to pitch with proof.</h2>
          </div>

          <div ref={stageRef} className="how-stage">
            {FEATURE_STEPS.map((step, i) => {
              const titleWords = step.title.trim().split(/\s+/);
              const afterTitle = 20 + titleWords.length * WORD_STAGGER;
              const ruleDelay = afterTitle + 10;
              const paraStartDelay = afterTitle + 40;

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

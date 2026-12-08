import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { RealisticSnowfall } from './RealisticSnowfall';

interface BackdropSlide {
  src: string;
  label: string;
  objectPosition: string;
  zoomFrom: string;
  zoomTo: string;
}

const WORDMARK_SLIDES: BackdropSlide[] = [
  {
    src: '/src/assets/images/snowy_alpine_mountain_1796616427163.jpg',
    label: 'Snowy alpine mountain peaks',
    objectPosition: '50% 42%',
    zoomFrom: 'scale(1) translate3d(0%, 0%, 0)',
    zoomTo: 'scale(1.09) translate3d(-1.2%, -0.8%, 0)',
  },
  {
    src: '/src/assets/images/snowy_city_london_1796632059278.jpg',
    label: 'Snowy London street',
    objectPosition: '50% 52%',
    zoomFrom: 'scale(1.06) translate3d(1%, 0%, 0)',
    zoomTo: 'scale(1) translate3d(-1%, -0.6%, 0)',
  },
  {
    src: '/assets/aistudio/pine-watt-2Hzmz15wGik-unsplash_20047f6c.jpg',
    label: 'Misty evergreen forest valley',
    objectPosition: '50% 45%',
    zoomFrom: 'scale(1) translate3d(-0.8%, 0.4%, 0)',
    zoomTo: 'scale(1.09) translate3d(1.2%, -0.8%, 0)',
  },
  {
    src: '/src/assets/images/snowy_city_manhattan_1796632059456.jpg',
    label: 'Snowy Manhattan avenue',
    objectPosition: '50% 54%',
    zoomFrom: 'scale(1.07) translate3d(-1%, 0%, 0)',
    zoomTo: 'scale(1) translate3d(1%, -0.5%, 0)',
  },
  {
    src: '/src/assets/images/snowy_city_zurich_1796632147510.jpg',
    label: 'Snowy Zurich riverfront skyline',
    objectPosition: '50% 48%',
    zoomFrom: 'scale(1) translate3d(0.8%, -0.4%, 0)',
    zoomTo: 'scale(1.08) translate3d(-1.2%, 0.6%, 0)',
  },
];

const WORDMARK_LETTERS = 'LEADPULSE'.split('');
/** Tracking the single-text version used, applied manually between letters. */
const WORDMARK_TRACKING = -6;

interface LeadPulseWordmarkProps {
  /**
   * Hero copy: the letters punch through the cream band one at a time on first
   * load. Off by default so the footer copy simply sits there.
   */
  revealLetters?: boolean;
}

interface WordmarkState {
  active: number;
  prev: number;
  revealed: boolean;
}

export const LeadPulseWordmark: React.FC<LeadPulseWordmarkProps> = ({ revealLetters = false }) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  // The hero and the footer each render one of these, so the SVG mask needs a
  // per-instance id — duplicate ids would make one copy borrow the other's mask.
  const maskId = `leadpulse-wordmark-${React.useId().replace(/:/g, '')}`;
  // Only the active + outgoing slide stay mounted so at most two large
  // images are decoded at any moment; crossfade still plays identically.
  const [state, setState] = React.useState<WordmarkState>({ active: 0, prev: -1, revealed: true });
  const [isVisible, setIsVisible] = useState(true);

  // Per-letter positioning: the hero animates each glyph on its own, so every
  // letter becomes a separate <text> and their x offsets are measured from the
  // live font (and re-measured once webfonts land) to keep the word exact.
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [letterBoxes, setLetterBoxes] = useState<{ x: number; w: number }[] | null>(null);

  useLayoutEffect(() => {
    if (!revealLetters) return;
    const svg = svgRef.current;
    if (!svg) return;

    const measure = () => {
      const nodes = Array.from(svg.querySelectorAll<SVGTextElement>('text[data-wm-letter]'));
      if (nodes.length !== WORDMARK_LETTERS.length) return;
      const widths = nodes.map((node) => node.getComputedTextLength());
      const total =
        widths.reduce((sum, width) => sum + width, 0) + WORDMARK_TRACKING * (widths.length - 1);
      let cursor = (1200 - total) / 2;
      setLetterBoxes(
        widths.map((width) => {
          const x = cursor;
          cursor += width + WORDMARK_TRACKING;
          return { x: Number(x.toFixed(2)), w: Number(width.toFixed(2)) };
        })
      );
    };

    measure();
    void document.fonts?.ready.then(measure).catch(() => undefined);
  }, [revealLetters]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(
      (entries) => {
        setIsVisible(Boolean(entries[0]?.isIntersecting));
      },
      { threshold: 0.05 }
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (prefersReduced || !isVisible) return;

    const timer = window.setInterval(() => {
      setState((s) => ({
        active: (s.active + 1) % WORDMARK_SLIDES.length,
        prev: s.active,
        revealed: false,
      }));
    }, 3600);

    return () => window.clearInterval(timer);
  }, [isVisible]);

  // Two-phase reveal: let the incoming slide paint once while hidden,
  // then fade it in so the crossfade stays smooth without keeping every slide decoded.
  useEffect(() => {
    if (state.revealed) return;
    let raf2 = 0;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        setState((s) => (s.revealed ? s : { ...s, revealed: true }));
      });
    });
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
    };
  }, [state.revealed, state.active]);

  return (
    <div ref={containerRef} className="w-full overflow-hidden">
      <div className="relative w-full aspect-[1200/162] overflow-hidden">
        <div className="pointer-events-none absolute inset-[2px] overflow-hidden bg-[#141921]">
          {WORDMARK_SLIDES.map((slide, idx) => {
            const isMounted = idx === state.active || idx === state.prev;
            if (!isMounted) return null;
            const isActive = idx === state.active;
            const shown = isActive && state.revealed;
            return (
              <img
                key={slide.src}
                src={slide.src}
                alt=""
                aria-hidden="true"
                referrerPolicy="no-referrer"
                decoding="async"
                style={{
                  objectPosition: slide.objectPosition,
                  transform: isActive ? slide.zoomTo : slide.zoomFrom,
                  transition:
                    'opacity 1300ms cubic-bezier(0.22, 1, 0.36, 1), transform 4200ms cubic-bezier(0.25, 0.46, 0.45, 0.94)',
                }}
                className={`pointer-events-none select-none absolute inset-0 w-full h-full object-cover z-0 will-change-[opacity,transform] ${
                  shown ? 'opacity-100' : 'opacity-0'
                }`}
              />
            );
          })}

          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 z-[1] bg-gradient-to-b from-[#11161E]/46 via-[#151B24]/30 to-[#0E131A]/58"
          />
          <RealisticSnowfall />
        </div>

        <svg
          ref={svgRef}
          viewBox="0 0 1200 162"
          preserveAspectRatio="xMidYMid slice"
          className="relative z-10 w-full h-full block pointer-events-none select-none"
          aria-label="LEADPULSE"
        >
          <defs>
            <mask
              id={maskId}
              maskUnits="userSpaceOnUse"
              x="0"
              y="0"
              width="1200"
              height="162"
            >
              <rect x="0" y="0" width="1200" height="162" fill="white" />
              {revealLetters ? (
                WORDMARK_LETTERS.map((letter, idx) => (
                  <text
                    key={`${letter}-${idx}`}
                    data-wm-letter={idx}
                    x={letterBoxes?.[idx]?.x ?? 600}
                    y={148}
                    fill="black"
                    fontFamily="'Newsreader', Georgia, serif"
                    fontSize="188"
                    fontWeight="500"
                  >
                    {letter}
                  </text>
                ))
              ) : (
                <text
                  x="600"
                  y="148"
                  textAnchor="middle"
                  fill="black"
                  fontFamily="'Newsreader', Georgia, serif"
                  fontSize="188"
                  fontWeight="500"
                  letterSpacing="-6"
                >
                  LEADPULSE
                </text>
              )}
            </mask>
          </defs>
          <rect
            x="0"
            y="0"
            width="1200"
            height="162"
            fill="#F7F1E6"
            mask={`url(#${maskId})`}
          />
        </svg>

        {/* Letter flight: cream caps sit over each glyph and slide up out of the
            band, so every letter surfaces from below and settles into its slot.
            Solid-colour layers only — the whole effect is a composited transform. */}
        {revealLetters && (
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-20 overflow-hidden">
            {letterBoxes ? (
              letterBoxes.map((box, idx) => (
                <span
                  key={`wm-cover-${idx}`}
                  className="wm-cover absolute top-0 block h-[calc(100%+44px)] bg-[#F7F1E6]"
                  style={{
                    left: `${((box.x - 1.5) / 1200) * 100}%`,
                    width: `${((box.w + 3) / 1200) * 100}%`,
                    animationDelay: `${idx * 110}ms`,
                  }}
                />
              ))
            ) : (
              <span className="absolute inset-0 block bg-[#F7F1E6]" />
            )}
          </div>
        )}
      </div>
    </div>
  );
};

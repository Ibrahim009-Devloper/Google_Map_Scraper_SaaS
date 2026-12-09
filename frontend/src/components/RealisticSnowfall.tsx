import React, { useEffect, useRef } from 'react';

interface SnowParticle {
  x: number;
  y: number;
  layer: 0 | 1 | 2; // 0 = far distant dust, 1 = mid crisp flakes, 2 = near soft bokeh
  size: number;
  speedY: number;
  windFactor: number;
  swayAmp: number;
  swayFreq: number;
  phase: number;
  alpha: number;
}

function createFlakeSprite(radius: number, innerStop: number, coreAlpha: number): HTMLCanvasElement {
  const dim = radius * 2;
  const c = document.createElement('canvas');
  c.width = dim;
  c.height = dim;
  const ctx = c.getContext('2d');
  if (ctx) {
    const g = ctx.createRadialGradient(radius, radius, 0, radius, radius, radius);
    g.addColorStop(0, `rgba(255, 255, 255, ${coreAlpha})`);
    g.addColorStop(innerStop, `rgba(244, 248, 255, ${coreAlpha * 0.72})`);
    g.addColorStop(0.75, `rgba(226, 236, 248, ${coreAlpha * 0.22})`);
    g.addColorStop(1, 'rgba(226, 236, 248, 0)');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(radius, radius, radius, 0, Math.PI * 2);
    ctx.fill();
  }
  return c;
}

/**
 * Photorealistic 3-depth-plane snowfall canvas scoped to its parent container.
 * Uses pre-rendered bokeh sprites (far/mid/near), organic wind gusts, and automatic
 * off-screen IntersectionObserver pausing for smooth 60 FPS on mobile and low-spec devices.
 */
export const RealisticSnowfall: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const parent = canvas.parentElement;
    if (!parent) return;

    const ctx = canvas.getContext('2d', { alpha: true });
    if (!ctx) return;

    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    // 3 optical depth sprites: crisp distant grain, soft mid flake, softly blurred foreground bokeh
    const sprites: [HTMLCanvasElement, HTMLCanvasElement, HTMLCanvasElement] = [
      createFlakeSprite(8, 0.32, 0.92),
      createFlakeSprite(12, 0.38, 0.95),
      createFlakeSprite(18, 0.22, 0.78),
    ];

    const isLowSpecOrMobile =
      window.innerWidth < 768 || (navigator.hardwareConcurrency || 4) <= 4;
    const totalCount = isLowSpecOrMobile ? 46 : 78;

    let viewW = parent.clientWidth || 960;
    let viewH = parent.clientHeight || 360;
    let dpr = isLowSpecOrMobile ? 1 : Math.min(window.devicePixelRatio || 1, 1.5);

    const resize = () => {
      viewW = parent.clientWidth || 960;
      viewH = parent.clientHeight || 360;
      dpr =
        window.innerWidth < 768 || isLowSpecOrMobile
          ? 1
          : Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.max(1, Math.floor(viewW * dpr));
      canvas.height = Math.max(1, Math.floor(viewH * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();

    const makeParticle = (randomY: boolean): SnowParticle => {
      const r = Math.random();
      // 52% far snow, 36% mid snow, 12% near out-of-focus foreground bokeh
      const layer: 0 | 1 | 2 = r < 0.52 ? 0 : r < 0.88 ? 1 : 2;

      if (layer === 0) {
        return {
          x: Math.random() * viewW,
          y: randomY ? Math.random() * viewH : -8,
          layer,
          size: 2.2 + Math.random() * 2.2,
          speedY: 14 + Math.random() * 12,
          windFactor: 0.45 + Math.random() * 0.25,
          swayAmp: 4 + Math.random() * 6,
          swayFreq: 0.5 + Math.random() * 0.5,
          phase: Math.random() * Math.PI * 2,
          alpha: 0.34 + Math.random() * 0.32,
        };
      }
      if (layer === 1) {
        return {
          x: Math.random() * viewW,
          y: randomY ? Math.random() * viewH : -12,
          layer,
          size: 4.4 + Math.random() * 3.4,
          speedY: 28 + Math.random() * 20,
          windFactor: 0.85 + Math.random() * 0.35,
          swayAmp: 9 + Math.random() * 10,
          swayFreq: 0.65 + Math.random() * 0.65,
          phase: Math.random() * Math.PI * 2,
          alpha: 0.52 + Math.random() * 0.36,
        };
      }
      return {
        x: Math.random() * viewW,
        y: randomY ? Math.random() * viewH : -20,
        layer,
        size: 9.5 + Math.random() * 7.5,
        speedY: 48 + Math.random() * 28,
        windFactor: 1.35 + Math.random() * 0.45,
        swayAmp: 14 + Math.random() * 14,
        swayFreq: 0.75 + Math.random() * 0.6,
        phase: Math.random() * Math.PI * 2,
        alpha: 0.32 + Math.random() * 0.28,
      };
    };

    const particles: SnowParticle[] = Array.from({ length: totalCount }, () => makeParticle(true));

    const drawStatic = () => {
      ctx.clearRect(0, 0, viewW, viewH);
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        ctx.globalAlpha = p.alpha;
        ctx.drawImage(sprites[p.layer], p.x, p.y, p.size, p.size);
      }
      ctx.globalAlpha = 1;
    };

    if (prefersReducedMotion) {
      drawStatic();
      const ro = new ResizeObserver(resize);
      ro.observe(parent);
      return () => ro.disconnect();
    }

    let isVisible = true;
    let rafId = 0;
    let lastTime = performance.now();
    let elapsed = 0;

    const scheduleRender = () => {
      if (!rafId && isVisible && !document.hidden) {
        rafId = requestAnimationFrame(render);
      }
    };

    const render = (now: number) => {
      rafId = 0;
      if (!isVisible || document.hidden) {
        lastTime = now;
        return;
      }

      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;
      elapsed += dt;

      // Subtle natural alpine wind gust sweeping gently left-to-right
      const gust = 12 + Math.sin(elapsed * 0.35) * 9 + Math.sin(elapsed * 0.87) * 4;

      ctx.clearRect(0, 0, viewW, viewH);

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.y += p.speedY * dt;
        p.x += gust * p.windFactor * dt;

        const flutterX = p.x + Math.sin(elapsed * p.swayFreq + p.phase) * p.swayAmp;

        if (p.y > viewH + p.size) {
          p.y = -p.size;
          p.x = Math.random() * (viewW + 80) - 40;
        }
        if (p.x > viewW + 40) {
          p.x = -30;
        } else if (p.x < -40) {
          p.x = viewW + 30;
        }

        ctx.globalAlpha = p.alpha;
        ctx.drawImage(sprites[p.layer], flutterX, p.y, p.size, p.size);
      }
      ctx.globalAlpha = 1;

      scheduleRender();
    };

    scheduleRender();

    const io =
      typeof IntersectionObserver !== 'undefined'
        ? new IntersectionObserver(
            (entries) => {
              const nextVisible = Boolean(entries[0]?.isIntersecting);
              if (nextVisible === isVisible) return;
              isVisible = nextVisible;
              if (isVisible && !document.hidden) {
                lastTime = performance.now();
                scheduleRender();
              } else if (rafId) {
                cancelAnimationFrame(rafId);
                rafId = 0;
              }
            },
            { threshold: 0.02 }
          )
        : null;
    io?.observe(parent);

    const onVisibility = () => {
      if (!document.hidden && isVisible) {
        lastTime = performance.now();
        scheduleRender();
      } else if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
    };
    document.addEventListener('visibilitychange', onVisibility);

    const ro = new ResizeObserver(resize);
    ro.observe(parent);

    return () => {
      cancelAnimationFrame(rafId);
      document.removeEventListener('visibilitychange', onVisibility);
      io?.disconnect();
      ro.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 w-full h-full block z-[2]"
    />
  );
};

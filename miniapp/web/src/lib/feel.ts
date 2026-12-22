/**
 * Tiered Game Feel (Juice) Engine — aligned with `game-feel` skill:
 * - Trauma-based decaying micro-shake on visual-only board containers (real-time RAF decay)
 * - Always snaps cleanly back to rest transform (no drift)
 * - Respects `prefers-reduced-motion` and optional user reduced-motion toggle
 * - Proportional feedback tiers: small / medium / large
 */

export type FeedbackTier = 'small' | 'medium' | 'large';

const REDUCE_MOTION_KEY = 'arena_reduce_motion_v1';

export function isReducedMotion(): boolean {
  try {
    const saved = localStorage.getItem(REDUCE_MOTION_KEY);
    if (saved === '1') return true;
    if (saved === '0') return false;
  } catch {}
  if (typeof window !== 'undefined' && window.matchMedia) {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  return false;
}

export function setReducedMotion(on: boolean): void {
  try {
    localStorage.setItem(REDUCE_MOTION_KEY, on ? '1' : '0');
  } catch {}
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('reduce-motion', on);
  }
}

export function syncReducedMotionClass(): void {
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('reduce-motion', isReducedMotion());
  }
}

interface ShakeState {
  trauma: number;
  t: number;
  lastTs: number;
  raf: number;
}

const shakeStates = new WeakMap<HTMLElement, ShakeState>();

const TIER_TRAUMA: Record<FeedbackTier, number> = {
  small: 0.18,
  medium: 0.42,
  large: 0.78,
};

/**
 * Add decaying trauma shake to a visual container element (never layout-shifting).
 * Uses summed sines under trauma^2 so it feels organic rather than static jitter.
 */
export function triggerBoardShake(el: HTMLElement | null, tier: FeedbackTier): void {
  if (!el || isReducedMotion()) return;
  const amount = TIER_TRAUMA[tier];
  let st = shakeStates.get(el);
  if (!st) {
    st = { trauma: 0, t: 0, lastTs: performance.now(), raf: 0 };
    shakeStates.set(el, st);
  }
  if (st.trauma <= 0) {
    st.lastTs = performance.now();
  }
  st.trauma = Math.min(1, st.trauma + amount);

  if (st.raf) return;

  const maxOffset = 7;
  const maxRot = 0.65; // degrees
  const decay = 3.2;

  const step = (now: number) => {
    const dt = Math.min(0.05, Math.max(0.001, (now - st!.lastTs) / 1000));
    st!.lastTs = now;
    st!.trauma = Math.max(0, st!.trauma - decay * dt);

    if (st!.trauma <= 0.001) {
      st!.trauma = 0;
      st!.raf = 0;
      el.style.transform = '';
      return;
    }

    const shake = st!.trauma * st!.trauma;
    st!.t += dt * 42;
    const dx = Math.sin(st!.t * 1.7) * maxOffset * shake;
    const dy = Math.sin(st!.t * 2.3) * maxOffset * 0.7 * shake;
    const rot = Math.sin(st!.t * 1.1) * maxRot * shake;
    el.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0) rotate(${rot.toFixed(2)}deg)`;
    st!.raf = requestAnimationFrame(step);
  };

  st.raf = requestAnimationFrame(step);
}

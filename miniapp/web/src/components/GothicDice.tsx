/**
 * Death Note Bone Dice — shared by Snakes & Ladders and Ludo.
 * Features weathered parchment bone surface, hairline cracks, dried-crimson pips,
 * tumble animation with squash-and-stretch landing, and accessible touch target.
 */
import { useEffect, useState } from 'preact/hooks';
import { isReducedMotion } from '../lib/feel';

interface GothicDiceProps {
  value: number | null;
  rolling?: boolean;
  canRoll: boolean;
  label?: string;
  size?: number;
  onRoll: () => void;
}

const PIP_MAP: Record<number, [number, number][]> = {
  1: [[50, 50]],
  2: [
    [28, 28],
    [72, 72],
  ],
  3: [
    [27, 27],
    [50, 50],
    [73, 73],
  ],
  4: [
    [28, 28],
    [72, 28],
    [28, 72],
    [72, 72],
  ],
  5: [
    [27, 27],
    [73, 27],
    [50, 50],
    [27, 73],
    [73, 73],
  ],
  6: [
    [28, 24],
    [72, 24],
    [28, 50],
    [72, 50],
    [28, 76],
    [72, 76],
  ],
};

export function GothicDice({
  value,
  rolling = false,
  canRoll,
  label = 'تاس بنداز',
  size = 64,
  onRoll,
}: GothicDiceProps) {
  const [animFace, setAnimFace] = useState<number>(value || 6);

  useEffect(() => {
    if (!rolling) {
      if (value) setAnimFace(value);
      return;
    }
    if (isReducedMotion()) {
      if (value) setAnimFace(value);
      return;
    }
    let idx = 0;
    const seq = [2, 5, 3, 6, 1, 4];
    const id = window.setInterval(() => {
      idx = (idx + 1) % seq.length;
      setAnimFace(seq[idx]);
    }, 68);
    return () => clearInterval(id);
  }, [rolling, value]);

  const face = Math.max(1, Math.min(6, rolling ? animFace : value || 6));
  const pips = PIP_MAP[face] || PIP_MAP[6];

  return (
    <button
      type="button"
      class={`gothic-dice-btn${canRoll ? ' ready' : ''}${rolling ? ' rolling' : ''}`}
      disabled={!canRoll}
      onClick={onRoll}
      aria-label={canRoll ? label : `عدد تاس ${face}`}
    >
      <div class="gothic-dice-cube" style={{ width: size, height: size }}>
        <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden="true">
          <defs>
            <linearGradient id="gd-bone" x1="0" y1="0" x2="100" y2="100" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#f4ebd8" />
              <stop offset="55%" stop-color="#dfd1b5" />
              <stop offset="100%" stop-color="#b9a582" />
            </linearGradient>
            <radialGradient id="gd-pip" cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#dc2626" />
              <stop offset="60%" stop-color="#8b1419" />
              <stop offset="100%" stop-color="#450a0a" />
            </radialGradient>
          </defs>
          {/* Outer dark iron bevel */}
          <rect x="4" y="4" width="92" height="92" rx="18" fill="url(#gd-bone)" stroke="#3d3126" stroke-width="4" />
          <rect x="10" y="10" width="80" height="80" rx="13" fill="none" stroke="#ffffff" stroke-opacity="0.35" stroke-width="1.5" />
          {/* Subtle antique bone crack */}
          <path
            d="M15 22 L24 28 L21 35 M84 74 L76 69 L79 62"
            stroke="#5a4734"
            stroke-opacity="0.32"
            stroke-width="1.3"
            fill="none"
            stroke-linecap="round"
          />
          {pips.map(([cx, cy], i) => (
            <g key={i}>
              <circle cx={cx + 0.8} cy={cy + 1.2} r="8.2" fill="#2b1e16" fill-opacity="0.35" />
              <circle cx={cx} cy={cy} r="7.8" fill="url(#gd-pip)" stroke="#3f0b0e" stroke-width="1.1" />
              <circle cx={cx - 2.1} cy={cy - 2.1} r="1.9" fill="#fca5a5" fill-opacity="0.45" />
            </g>
          ))}
        </svg>
      </div>
      <span class="gothic-dice-label">
        {rolling ? 'در حال چرخش...' : canRoll ? label : value ? `تاس: ${value}` : 'منتظر نوبت'}
      </span>
    </button>
  );
}

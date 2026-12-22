/**
 * Death Note Gothic Playing Cards for Iranian Hokm (Reference #2 & #7):
 * - Aged parchment face with dark gothic serif corner indices
 * - Faceted crimson ruby Diamonds, gothic Spades/Hearts/Clubs pips (2–10)
 * - Ornate Death Note Ace of Spades with black feather, thorns & glossy crimson apple (pure SVG)
 * - Ultra-compact WebP Death Note anime gothic court portraits (K, Q, J) blended onto parchment
 * - Obsidian gothic iron cross & chains card back (pure SVG)
 */

import kingImg from '../assets/cards/king.webp';
import queenImg from '../assets/cards/queen.webp';
import jackImg from '../assets/cards/jack.webp';
import { UiIcon } from '../components/GothicUiIcons';

export type SuitCode = 'S' | 'H' | 'D' | 'C';

export const SUIT_INFO: Record<SuitCode, { fa: string; red: boolean }> = {
  S: { fa: 'پیک', red: false },
  H: { fa: 'دل', red: true },
  D: { fa: 'خشت', red: true },
  C: { fa: 'گشنیز', red: false },
};

export function SuitIcon({
  suit,
  size = 16,
  className = '',
}: {
  suit: SuitCode;
  size?: number;
  className?: string;
}) {
  const red = SUIT_INFO[suit].red;
  const fill = red ? '#a61c24' : '#161310';
  const hi = red ? '#ef4444' : '#4a4339';

  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      class={className}
      fill={fill}
      aria-hidden="true"
    >
      {suit === 'S' && (
        <>
          <path d="M12 2.2C8.4 6.7 3.8 10.1 3.8 14.3c0 2.7 2 4.6 4.4 4.6 1.4 0 2.5-.6 3.1-1.5-.2 1.6-.9 3.1-2.5 4.4h6.4c-1.6-1.3-2.3-2.8-2.5-4.4.6.9 1.7 1.5 3.1 1.5 2.4 0 4.4-1.9 4.4-4.6 0-4.2-4.6-7.6-8.2-12.1Z" />
          <path d="M12 6.2L14 12.2L12 15.2L10 12.2Z" fill={hi} fill-opacity="0.35" />
        </>
      )}
      {suit === 'H' && (
        <>
          <path d="M12 21.4C11.5 21 3.4 15.1 3.4 9.1c0-3.1 2.3-5.4 5.1-5.4 1.6 0 2.9.8 3.5 2 .6-1.2 1.9-2 3.5-2 2.8 0 5.1 2.3 5.1 5.4 0 6-8.1 11.9-8.6 12.3Z" />
          <path d="M8.5 6.2C7.1 6.4 6 7.5 5.9 9.1C6.7 8.1 7.6 7.4 8.8 7.2Z" fill={hi} fill-opacity="0.55" />
        </>
      )}
      {suit === 'D' && (
        /* Faceted ruby diamond pip matching Reference #2 */
        <>
          <path d="M12 1.8 20.6 12 12 22.2 3.4 12 12 1.8Z" fill={fill} />
          <path d="M12 1.8 15.8 12 12 22.2 8.2 12 12 1.8Z" fill={hi} fill-opacity="0.35" />
          <path d="M12 5.4 15.6 12 12 12Z" fill="#fca5a5" fill-opacity="0.48" />
          <path d="M12 1.8 20.6 12 12 22.2 3.4 12Z" fill="none" stroke="#5e0d14" stroke-width="0.8" />
        </>
      )}
      {suit === 'C' && (
        <>
          <path d="M12 2.8a4.1 4.1 0 0 0-3.8 5.6 4.2 4.2 0 1 0-1.1 8.2c1.5 0 2.8-.8 3.6-1.9-.2 2.1-.9 4.1-2.6 5.9h7.8c-1.7-1.8-2.4-3.8-2.6-5.9.8 1.1 2.1 1.9 3.6 1.9a4.2 4.2 0 1 0-1.1-8.2A4.1 4.1 0 0 0 12 2.8Z" />
          <circle cx="12" cy="11.2" r="1.4" fill={hi} fill-opacity="0.4" />
        </>
      )}
    </svg>
  );
}

/** Standard playing card pip coordinates [x%, y%, flipped?] */
const PIP_LAYOUTS: Record<string, [number, number, boolean?][]> = {
  '2': [[50, 22], [50, 78, true]],
  '3': [[50, 20], [50, 50], [50, 80, true]],
  '4': [[32, 22], [68, 22], [32, 78, true], [68, 78, true]],
  '5': [[32, 22], [68, 22], [50, 50], [32, 78, true], [68, 78, true]],
  '6': [[32, 20], [68, 20], [32, 50], [68, 50], [32, 80, true], [68, 80, true]],
  '7': [[32, 20], [68, 20], [50, 35], [32, 50], [68, 50], [32, 80, true], [68, 80, true]],
  '8': [[32, 19], [68, 19], [50, 34], [32, 50], [68, 50], [50, 66, true], [32, 81, true], [68, 81, true]],
  '9': [[32, 18], [68, 18], [32, 39], [68, 39], [50, 50], [32, 61, true], [68, 61, true], [32, 82, true], [68, 82, true]],
  T: [[32, 18], [68, 18], [50, 31], [32, 41], [68, 41], [32, 59, true], [68, 59, true], [50, 69, true], [32, 82, true], [68, 82, true]],
};

const COURT_IMAGES: Record<'J' | 'Q' | 'K', string> = {
  K: kingImg,
  Q: queenImg,
  J: jackImg,
};

function CourtArtwork({ rank, suit }: { rank: 'J' | 'Q' | 'K'; suit: SuitCode }) {
  const red = SUIT_INFO[suit].red;
  return (
    <div
      class="pcard-court"
      style={{
        borderColor: red ? 'rgba(158, 27, 36, 0.45)' : 'rgba(28, 24, 20, 0.45)',
      }}
    >
      <img
        src={COURT_IMAGES[rank]}
        alt=""
        class="pcard-court-img"
        draggable={false}
        decoding="async"
      />
      <div class="pcard-court-frame" />
    </div>
  );
}

function AceArtwork({ suit, idPrefix = '' }: { suit: SuitCode; idPrefix?: string }) {
  if (suit === 'S') {
    const appleGradId = `${idPrefix}dn-apple`;
    /* Death Note Ace of Spades: Ornate Spade + Black Shinigami Feather + Glossy Red Apple (Reference #2) */
    return (
      <div class="pcard-ace-ornate">
        <svg viewBox="0 0 64 88" width="100%" height="100%" aria-hidden="true">
          <defs>
            <radialGradient id={appleGradId} cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#ff7a7a" />
              <stop offset="40%" stop-color="#dc2626" />
              <stop offset="85%" stop-color="#7f1d1d" />
              <stop offset="100%" stop-color="#3b070b" />
            </radialGradient>
          </defs>
          {/* Ink splatter specks */}
          <circle cx="13" cy="20" r="1.4" fill="#181410" opacity="0.55" />
          <circle cx="52" cy="18" r="1.1" fill="#181410" opacity="0.45" />
          <circle cx="15" cy="70" r="1.2" fill="#181410" opacity="0.45" />
          <circle cx="51" cy="68" r="1.6" fill="#181410" opacity="0.5" />
          {/* Thorny vine circle */}
          <circle cx="32" cy="44" r="24" fill="none" stroke="#2c241d" stroke-width="1" stroke-dasharray="4 2.5" opacity="0.5" />
          {/* Ornate Black Spade */}
          <path
            d="M31 18C23.5 27.5 13 35 13 44.5c0 5.8 4.4 9.8 9.6 9.8 3.1 0 5.4-1.3 6.8-3.3-.4 3.6-2 7-5.6 10.2h14.4c-3.6-3.2-5.2-6.6-5.6-10.2 1.4 2 3.7 3.3 6.8 3.3 5.2 0 9.6-4 9.6-9.8 0-9.5-10.5-17-18-26.5Z"
            fill="#14110e"
            stroke="#3a3026"
            stroke-width="1"
          />
          {/* Inner silver filigree scrollwork */}
          <path
            d="M31 27C28 32 23 36 23 42C23 45 26 47 31 45C36 47 39 45 39 42C39 36 34 32 31 27Z"
            fill="none"
            stroke="#c5b494"
            stroke-width="1"
            stroke-opacity="0.6"
          />
          {/* Diagonal Shinigami Black Feather */}
          <g transform="rotate(34 34 38)">
            <path
              d="M36 10C41 19 42 35 37 50C35 55 32 58 30 60C28 53 27 42 29 31C30 22 33 15 36 10Z"
              fill="#1c1e24"
              stroke="#e5d7be"
              stroke-width="0.9"
            />
            <path d="M36 12C34 29 32 48 28 65" stroke="#d4c3a3" stroke-width="1.1" stroke-linecap="round" />
          </g>
          {/* Glossy Crimson Death Note Apple */}
          <path d="M46 44C47 41 49 40 50 40" stroke="#3f2b1d" stroke-width="1.4" stroke-linecap="round" fill="none" />
          <path
            d="M45 44.5C41 44 37.5 47.2 37.5 52C37.5 57.5 41.2 61.5 45 61C46.2 60.8 46.8 60.8 48 61C51.8 61.5 55.5 57.5 55.5 52C55.5 47.2 52 44 48 44.5C46.8 44.7 46.2 44.7 45 44.5Z"
            fill={`url(#${appleGradId})`}
            stroke="#450a0a"
            stroke-width="1"
          />
          <ellipse cx="42.5" cy="49.5" rx="2" ry="3.2" fill="#fecaca" opacity="0.55" transform="rotate(-18 42.5 49.5)" />
        </svg>
      </div>
    );
  }
  const color = SUIT_INFO[suit].red ? '#9e1b24' : '#161310';
  return (
    <div class="pcard-ace-ornate">
      <div
        class="pcard-ace-ring"
        style={{ borderColor: SUIT_INFO[suit].red ? 'rgba(158, 27, 36, 0.36)' : 'rgba(22, 19, 16, 0.32)' }}
      >
        <SuitIcon suit={suit} size={32} />
      </div>
      <span class="pcard-ace-glow" style={{ background: color }} />
    </div>
  );
}

export function PlayingCard({
  code,
  trump,
  size = 'md',
  compact = false,
  idPrefix = '',
}: {
  code: string;
  trump?: string | null;
  size?: 'xs' | 'sm' | 'md' | 'lg';
  compact?: boolean;
  idPrefix?: string;
}) {
  const rawRank = code[0] || 'A';
  const rankDisplay = rawRank === 'T' ? '10' : rawRank;
  const suit = (code[1] || 'S') as SuitCode;
  const meta = SUIT_INFO[suit] || SUIT_INFO.S;
  const isTrump = Boolean(trump && suit === trump);
  const isCourt = rawRank === 'J' || rawRank === 'Q' || rawRank === 'K';
  const isAce = rawRank === 'A';
  const pips = !compact && size !== 'xs' ? PIP_LAYOUTS[rawRank] : undefined;

  return (
    <div class={`pcard sz-${size}${meta.red ? ' red' : ''}${isTrump ? ' trump' : ''}`}>
      <div class="pcard-sheen" />

      {/* Top-left corner index */}
      <div class="pcard-idx tl">
        <span class="pcard-rank">{rankDisplay}</span>
        <SuitIcon suit={suit} size={size === 'lg' ? 14 : size === 'md' ? 12 : 10} />
      </div>

      {/* Trump mini crown badge */}
      {isTrump && <span class="pcard-trump-crown" title="حکم"><UiIcon name="crown" size={11} /></span>}

      {/* Card Center Art */}
      <div class="pcard-body">
        {isAce ? (
          <AceArtwork suit={suit} idPrefix={idPrefix} />
        ) : isCourt ? (
          <CourtArtwork rank={rawRank as 'J' | 'Q' | 'K'} suit={suit} />
        ) : pips && (size === 'md' || size === 'lg') ? (
          <div class="pcard-pips">
            {pips.map(([x, y, flip], idx) => (
              <span
                key={idx}
                class={`pip${flip ? ' flip' : ''}`}
                style={{ left: `${x}%`, top: `${y}%` }}
              >
                <SuitIcon suit={suit} size={size === 'lg' ? 15 : 11} />
              </span>
            ))}
          </div>
        ) : (
          <div class="pcard-single-center">
            <SuitIcon suit={suit} size={size === 'sm' ? 24 : 18} />
          </div>
        )}
      </div>

      {/* Bottom-right mirrored corner index */}
      <div class="pcard-idx br">
        <span class="pcard-rank">{rankDisplay}</span>
        <SuitIcon suit={suit} size={size === 'lg' ? 14 : size === 'md' ? 12 : 10} />
      </div>
    </div>
  );
}

/** Obsidian Gothic Cross & Chains Card Back (matching Reference #2 & #7) */
export function CardBack({ size = 'xs' }: { size?: 'xs' | 'sm' | 'md' }) {
  return (
    <div class={`pcard-back sz-${size}`} aria-hidden="true">
      <div class="pcard-back-inner">
        <svg viewBox="0 0 36 52" width="100%" height="100%">
          {/* Inner gothic iron frame */}
          <rect
            x="2"
            y="2"
            width="32"
            height="48"
            rx="2.5"
            fill="none"
            stroke="#8e97a8"
            stroke-width="1"
            stroke-opacity="0.72"
          />
          {/* Subtle chains */}
          <path
            d="M3 12L18 6L33 12M3 40L18 46L33 40"
            fill="none"
            stroke="#646d7e"
            stroke-width="0.9"
            stroke-dasharray="2 1.4"
          />
          {/* Silver Gothic Ornate Cross */}
          <path
            d="M18 9L20.4 19.5L28 21.5L20.4 23.5L18 43L15.6 23.5L8 21.5L15.6 19.5Z"
            fill="#94a3b8"
            fill-opacity="0.82"
            stroke="#0f1218"
            stroke-width="0.8"
          />
          <circle cx="18" cy="21.5" r="2" fill="#e2e8f0" />
        </svg>
      </div>
    </div>
  );
}

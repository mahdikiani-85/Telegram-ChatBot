/**
 * Pure-SVG / CSS Death Note Gothic Atmosphere & Ornate Filigree Overlays.
 * Zero external network assets — renders crisply at any DPI and respects reduced-motion.
 */

export function GothicCorners({
  variant = 'iron',
  size = 24,
}: {
  variant?: 'iron' | 'crimson' | 'gold';
  size?: number;
}) {
  const stroke =
    variant === 'crimson'
      ? '#b91c1c'
      : variant === 'gold'
        ? '#c9a252'
        : '#6e7685';
  const hi =
    variant === 'crimson'
      ? '#ef4444'
      : variant === 'gold'
        ? '#edd089'
        : '#9da5b4';

  const cornerSvg = (cls: string) => (
    <svg
      class={`gothic-corner ${cls}`}
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M2 30V10C2 5.6 5.6 2 10 2H30"
        stroke={stroke}
        stroke-width="1.6"
        stroke-linecap="round"
      />
      <path
        d="M5 24V12C5 8.1 8.1 5 12 5H24"
        stroke={hi}
        stroke-width="0.9"
        stroke-opacity="0.65"
      />
      <path
        d="M2 2L9 9M2 14C6 14 9 11 9 7M14 2C14 6 11 9 7 9"
        stroke={hi}
        stroke-width="1.05"
        stroke-linecap="round"
        stroke-opacity="0.85"
      />
      <path d="M5.5 5.5L8 3.8L7.2 7.2L3.8 8L5.5 5.5Z" fill={hi} fill-opacity="0.85" />
    </svg>
  );

  return (
    <span class="gothic-corners-layer" aria-hidden="true">
      {cornerSvg('tl')}
      {cornerSvg('tr')}
      {cornerSvg('bl')}
      {cornerSvg('br')}
    </span>
  );
}

/** Single vector Shinigami raven feather */
function FeatherSVG({ className }: { className: string }) {
  return (
    <svg class={className} viewBox="0 0 64 140" fill="none" aria-hidden="true">
      <path
        d="M34 4C46 18 54 44 50 74C47 96 36 114 26 126C24 108 16 94 14 70C12 46 21 19 34 4Z"
        fill="url(#dn-feather-grad)"
      />
      {/* Notch cuts in feather barbs */}
      <path
        d="M46 36L35 44M49 62L36 68M17 52L29 58M20 84L31 86"
        stroke="#080a0d"
        stroke-width="2.2"
        stroke-linecap="round"
      />
      {/* Quill spine */}
      <path
        d="M34 8C33 44 30 92 24 136"
        stroke="#272c36"
        stroke-width="1.8"
        stroke-linecap="round"
      />
      <defs>
        <linearGradient id="dn-feather-grad" x1="14" y1="4" x2="50" y2="128" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#1e222b" stop-opacity="0.92" />
          <stop offset="55%" stop-color="#0d1016" stop-opacity="0.88" />
          <stop offset="100%" stop-color="#050608" stop-opacity="0.72" />
        </linearGradient>
      </defs>
    </svg>
  );
}

/** Gothic decorative iron chain diagonal for Chess & dramatic arenas */
export function GothicChains() {
  const link = (i: number) => (
    <g key={i} transform={`translate(${i * 18}, 0)`}>
      <rect
        x="1"
        y="3"
        width="16"
        height="9"
        rx="4.5"
        fill="none"
        stroke="#363d49"
        stroke-width="2.6"
      />
      <rect
        x="2"
        y="4"
        width="14"
        height="7"
        rx="3.5"
        fill="none"
        stroke="#667082"
        stroke-width="0.8"
        stroke-opacity="0.55"
      />
      <line x1="12" y1="7.5" x2="22" y2="7.5" stroke="#222730" stroke-width="3" stroke-linecap="round" />
      <line x1="12" y1="7" x2="22" y2="7" stroke="#5a6373" stroke-width="0.9" stroke-linecap="round" />
    </g>
  );

  return (
    <div class="gothic-chains" aria-hidden="true">
      <svg class="chain-strand c-tl" viewBox="0 0 220 16" width="220" height="16">
        {Array.from({ length: 12 }, (_, i) => link(i))}
      </svg>
      <svg class="chain-strand c-tr" viewBox="0 0 220 16" width="220" height="16">
        {Array.from({ length: 12 }, (_, i) => link(i))}
      </svg>
      <svg class="chain-strand c-br" viewBox="0 0 200 16" width="200" height="16">
        {Array.from({ length: 11 }, (_, i) => link(i))}
      </svg>
    </div>
  );
}

/** Ambient drifting Shinigami feathers + Death Note subtle ruled lines */
export function GothicAtmosphere({
  chains = false,
  ruled = true,
}: {
  chains?: boolean;
  ruled?: boolean;
}) {
  return (
    <div class={`dn-atmosphere${ruled ? ' with-rules' : ''}`} aria-hidden="true">
      {chains && <GothicChains />}
      <div class="dn-feathers">
        <FeatherSVG className="dn-feather f1" />
        <FeatherSVG className="dn-feather f2" />
        <FeatherSVG className="dn-feather f3" />
        <FeatherSVG className="dn-feather f4" />
        <FeatherSVG className="dn-feather f5" />
      </div>
    </div>
  );
}

/** Ornate gothic horizontal divider with central diamond spire (used above bottom nav & headers) */
export function GothicNavCrest() {
  return (
    <svg
      class="gothic-nav-crest"
      viewBox="0 0 180 18"
      width="180"
      height="18"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M4 13H68C75 13 80 9 90 2C100 9 105 13 112 13H176"
        stroke="#5d6575"
        stroke-width="1.2"
        stroke-linecap="round"
      />
      <path
        d="M78 13L90 4.5L102 13L90 16.5Z"
        fill="#141820"
        stroke="#8d96a6"
        stroke-width="1.1"
      />
      <circle cx="90" cy="11" r="2.2" fill="#dc2626" />
      <path d="M56 13C62 11 66 8 70 11M124 13C118 11 114 8 110 11" stroke="#767f91" stroke-width="0.9" />
    </svg>
  );
}

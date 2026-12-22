/**
 * Pure Forged-Vector Death Note Gothic Game Sigils & Emblems.
 * Eliminates every single platform emoji across Billiards, Ludo, and Snakes & Ladders.
 * Can be rendered both as standalone <svg> elements in HUDs/legends AND inside board <svg>s via <g>.
 */

/** Shinigami Iron Heater-Shield with Crimson Cross (Blocks Snake Bite) */
export function SigilShieldG() {
  return (
    <g>
      <path
        d="M 0 -17 L 14 -12 V -1 C 14 9 7 15 0 19 C -7 15 -14 9 -14 -1 V -12 Z"
        fill="#1e293b"
        stroke="#93c5fd"
        stroke-width="2.2"
        stroke-linejoin="round"
      />
      <path
        d="M 0 -13 L 10 -9.5 V -1.5 C 10 6.5 5 11.5 0 14.5 C -5 11.5 -10 6.5 -10 -1.5 V -9.5 Z"
        fill="#0f172a"
        stroke="#475569"
        stroke-width="1"
      />
      <path d="M 0 -10 V 11 M -7 -2 H 7" stroke="#ef4444" stroke-width="2.8" stroke-linecap="round" />
      <circle cx="0" cy="-2" r="2.3" fill="#fef08a" />
    </g>
  );
}

/** Shinigami Raven Quill Feather (Bonus Extra Roll) */
export function SigilFeatherG() {
  return (
    <g>
      <path
        d="M 9 -16 C 14 -7 12 4 3 11 C -2 14 -6 15 -10 16 C -8 9 -6 1 0 -7 C 4 -12 7 -15 9 -16 Z"
        fill="#1e2430"
        stroke="#fbbf24"
        stroke-width="1.9"
        stroke-linejoin="round"
      />
      <path d="M 8 -14 C 3 -4 -3 7 -11 17" stroke="#fde68a" stroke-width="2" stroke-linecap="round" />
      <path d="M 10 -5 L 4 -3 M 7 3 L 0 4" stroke="#0b0d12" stroke-width="1.8" stroke-linecap="round" />
    </g>
  );
}

/** Chained Death Note Black Grimoire (Curse Rival) */
export function SigilGrimoireG() {
  return (
    <g>
      <rect x="-12" y="-15" width="24" height="30" rx="3" fill="#111318" stroke="#f87171" stroke-width="2" />
      <line x1="-7" y1="-15" x2="-7" y2="15" stroke="#7f1d1d" stroke-width="2" />
      {/* Diagonal Iron Chains */}
      <path d="M -12 -7 L 12 7 M -12 7 L 12 -7" stroke="#94a3b8" stroke-width="1.8" stroke-dasharray="3 2" />
      {/* Center Crimson Cross Clasp */}
      <path d="M 2 -6 V 6 M -3 -1 H 7" stroke="#ef4444" stroke-width="2.2" stroke-linecap="round" />
    </g>
  );
}

/** Glossy Crimson Ryuk Apple (+3 Leap) */
export function SigilAppleG() {
  return (
    <g>
      <path
        d="M 0 -9 C -4 -12 -13 -10 -13 -1 C -13 8 -6 15 -1 15 C 0 15 0 14 1 15 C 6 15 13 8 13 -1 C 13 -10 4 -12 0 -9 Z"
        fill="#dc2626"
        stroke="#fecaca"
        stroke-width="1.6"
      />
      <path d="M 0 -9 C 0 -14 4 -17 7 -16" stroke="#d4b483" stroke-width="2.2" stroke-linecap="round" fill="none" />
      <ellipse cx="-5" cy="-3" rx="3" ry="1.8" transform="rotate(-30 -5 -3)" fill="#ffffff" fill-opacity="0.55" />
    </g>
  );
}

/** Swirling Soul Abyss Portal (+6 Warp in Graveyard Ludo) */
export function SigilPortalG() {
  return (
    <g>
      <circle cx="0" cy="0" r="15" fill="#2e1065" stroke="#c084fc" stroke-width="2" />
      <path
        d="M 0 -11 C 7 -11 11 -5 9 2 C 7 8 0 10 -5 6 C -9 3 -8 -4 -3 -6 C 1 -7 4 -3 2 1"
        fill="none"
        stroke="#e9d5ff"
        stroke-width="2.4"
        stroke-linecap="round"
      />
      <circle cx="0" cy="0" r="2.6" fill="#f0abfc" />
    </g>
  );
}

/** Golden Winged Gale Chevron (+3 Boost in Ludo) */
export function SigilGaleG() {
  return (
    <g>
      <path
        d="M -10 6 L 0 -6 L 10 6 M -10 13 L 0 1 L 10 13"
        fill="none"
        stroke="#fde047"
        stroke-width="3.2"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <path d="M 0 -14 L 3.5 -8 H -3.5 Z" fill="#fef08a" />
    </g>
  );
}

/** Crimson Blood-Thorn Trap (-3 Curse in Graveyard Ludo) */
export function SigilTrapG() {
  return (
    <g>
      <polygon
        points="0,-15 4,-4 15,0 4,4 0,15 -4,4 -15,0 -4,-4"
        fill="#991b1b"
        stroke="#fca5a5"
        stroke-width="1.8"
        stroke-linejoin="round"
      />
      <circle cx="0" cy="0" r="4" fill="#ef4444" />
    </g>
  );
}

/** 8-Pointed Forged Gothic Safe Star */
export function SigilSafeStarG({ light = false }: { light?: boolean }) {
  const fill = light ? '#fef3c7' : '#523b1c';
  const stroke = light ? '#78350f' : '#c9a252';
  return (
    <g>
      <polygon
        points="0,-15 3.5,-5 13,-9 6,-1 15,3 5,5 9,14 0,7 -9,14 -5,5 -15,3 -6,-1 -13,-9 -3.5,-5"
        fill={fill}
        stroke={stroke}
        stroke-width="1.2"
        stroke-linejoin="round"
      />
      <circle cx="0" cy="0" r="2.6" fill={light ? '#dc2626' : '#fde68a'} />
    </g>
  );
}

/** Gothic Iron & Gold Crown Centerpiece */
export function SigilCrownG() {
  return (
    <g>
      <path
        d="M -16 10 L -19 -7 L -9 1 L 0 -12 L 9 1 L 19 -7 L 16 10 Z"
        fill="#c9a252"
        stroke="#291d09"
        stroke-width="2"
        stroke-linejoin="round"
      />
      <rect x="-16" y="9" width="32" height="5" rx="1.5" fill="#8a6723" stroke="#291d09" stroke-width="1.5" />
      <circle cx="0" cy="2" r="3" fill="#dc2626" stroke="#fef08a" stroke-width="0.9" />
      <circle cx="-10" cy="4" r="1.8" fill="#fef08a" />
      <circle cx="10" cy="4" r="1.8" fill="#fef08a" />
    </g>
  );
}

/** Standalone inline 18px SVG wrappers for HUD legends & buttons */
export function MiniSigil({
  kind,
  size = 16,
}: {
  kind: 'shield' | 'feather' | 'grimoire' | 'apple' | 'portal' | 'gale' | 'trap' | 'star' | 'cues' | 'rotate';
  size?: number;
}) {
  if (kind === 'cues') {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <line x1="3" y1="19" x2="17" y2="5" stroke="#e5d7be" stroke-width="2.1" stroke-linecap="round" />
        <line x1="3" y1="19" x2="8.5" y2="13.5" stroke="#dc2626" stroke-width="2.5" stroke-linecap="round" />
        <line x1="7" y1="21" x2="21" y2="7" stroke="#c9a252" stroke-width="2.1" stroke-linecap="round" />
        <line x1="7" y1="21" x2="12.5" y2="15.5" stroke="#1e2430" stroke-width="2.6" stroke-linecap="round" />
      </svg>
    );
  }
  if (kind === 'rotate') {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="4" y="6" width="16" height="12" rx="2.5" />
        <path d="M9 12h6M13 9.5L15.5 12 13 14.5" />
      </svg>
    );
  }
  return (
    <svg viewBox="-20 -20 40 40" width={size} height={size} aria-hidden="true" style={{ verticalAlign: 'middle', flexShrink: 0 }}>
      {kind === 'shield' && <SigilShieldG />}
      {kind === 'feather' && <SigilFeatherG />}
      {kind === 'grimoire' && <SigilGrimoireG />}
      {kind === 'apple' && <SigilAppleG />}
      {kind === 'portal' && <SigilPortalG />}
      {kind === 'gale' && <SigilGaleG />}
      {kind === 'trap' && <SigilTrapG />}
      {kind === 'star' && <SigilSafeStarG light />}
    </svg>
  );
}

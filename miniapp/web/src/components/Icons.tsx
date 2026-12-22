/**
 * Death Note Gothic SVG Icons & Game Emblems
 * Inspired directly by the gothic Death Note reference sheets:
 * - Old-English 'L' Monogram
 * - 4 detailed gothic game medallions (Chess, Hokm, Connect4, XO)
 * - Crisp gothic UI icons (zero external downloads)
 */
import type { GameKey } from '../types';

/** Iconic Old-English Blackletter 'L' Monogram */
export function IconLMonogram({ size = 24 }: { size?: number }) {
  return (
    <svg viewBox="0 0 36 36" width={size} height={size} fill="none" aria-hidden="true">
      <path
        d="M11 6.5C13.5 5.4 16.6 5.2 19.2 6.2C17.4 7.3 16.6 8.8 16.4 11.4L15.6 24.4C15.5 26.2 16.5 27.1 18.6 27.1C21.6 27.1 24.1 25.9 26.5 23.6L25.4 29.8C22.2 30.8 18.8 31.1 14.4 30.4C11.4 30 9.6 29.9 7.8 30.6L8.4 28.6C10.1 27.9 10.9 26.8 11 24.4L11.8 11.4C11.9 9.2 11.2 8.2 9.4 7.7L11 6.5Z"
        fill="#f1ece1"
        stroke="#0a0c10"
        stroke-width="0.8"
      />
      <path
        d="M14.2 10.5L13.5 24.2"
        stroke="#1c2028"
        stroke-width="0.9"
        stroke-opacity="0.45"
      />
      <path
        d="M8.8 29.3C11.2 28.4 13.6 28.7 16.5 29.2C19.6 29.7 22.5 29.4 24.8 28.6"
        stroke="#dc2626"
        stroke-width="0.8"
        stroke-opacity="0.55"
      />
    </svg>
  );
}

/** Detailed Gothic Game Artwork Medallions (Pure SVG, zero image fetches) */
export function GameArt({ game, size = 48 }: { game: GameKey; size?: number }) {
  switch (game) {
    case 'chess':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-ch-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#2c1218" />
              <stop offset="55%" stop-color="#140d12" />
              <stop offset="100%" stop-color="#090a0d" />
            </linearGradient>
            <radialGradient id="ga-ch-glow" cx="50%" cy="40%" r="55%">
              <stop offset="0%" stop-color="#dc2626" stop-opacity="0.48" />
              <stop offset="100%" stop-color="#090a0d" stop-opacity="0" />
            </radialGradient>
            <linearGradient id="ga-ch-knight" x1="20" y1="10" x2="46" y2="56" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#4d5563" />
              <stop offset="45%" stop-color="#1d2129" />
              <stop offset="100%" stop-color="#0b0d11" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-ch-bg)" stroke="#685258" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" fill="url(#ga-ch-glow)" stroke="#3e2d33" stroke-width="0.9" />
          {/* Gothic cathedral lancet arches */}
          <path d="M12 46V26C12 18 16 13 20 11C24 13 28 18 28 26V46" stroke="#8f242c" stroke-width="1.1" stroke-opacity="0.55" />
          <path d="M36 46V26C36 18 40 13 44 11C48 13 52 18 52 26V46" stroke="#8f242c" stroke-width="1.1" stroke-opacity="0.55" />
          {/* Checkered floor */}
          <path d="M8 48H56L52 57H12L8 48Z" fill="#181216" />
          <path d="M18 48L16 57M32 48V57M46 48L48 57M10 52.5H54" stroke="#53373d" stroke-width="0.9" stroke-opacity="0.6" />
          {/* Sculpted Obsidian Knight */}
          <path
            d="M20 53H44V49.5H20V53ZM22.5 49.5L24.5 44.5H39.5L41.5 49.5H22.5ZM24.5 44.5C25.5 39 29.5 36.5 30.5 32.5C27 33.5 23.5 34.8 20.8 33.8C19.3 33.2 19 31.2 20 29.4L23.2 24.4L22 21.8L25.4 18.8L24.6 14.5L29 16.8C32.2 14.2 37.5 15 41 18.8C44.5 22.8 45.2 29.2 43 35.5C41.8 39 40.5 41.5 39.5 44.5H24.5Z"
            fill="url(#ga-ch-knight)"
            stroke="#94a3b8"
            stroke-width="1.2"
            stroke-linejoin="round"
          />
          {/* Crimson knight eye & mane ridge */}
          <circle cx="27.2" cy="23.5" r="1.4" fill="#ef4444" />
          <path d="M36 19.5C39.5 23.5 40.5 29.5 38.5 35.5" stroke="#64748b" stroke-width="1.1" stroke-linecap="round" />
          {/* Corner iron studs */}
          <circle cx="7" cy="7" r="1.3" fill="#9ca3af" />
          <circle cx="57" cy="7" r="1.3" fill="#9ca3af" />
          <circle cx="7" cy="57" r="1.3" fill="#9ca3af" />
          <circle cx="57" cy="57" r="1.3" fill="#9ca3af" />
        </svg>
      );

    case 'hokm':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-hk-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#20242c" />
              <stop offset="100%" stop-color="#0b0d11" />
            </linearGradient>
            <linearGradient id="ga-hk-card" x1="22" y1="12" x2="48" y2="52" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#1b1e25" />
              <stop offset="100%" stop-color="#090b0f" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-hk-bg)" stroke="#6c7380" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" stroke="#393f4b" stroke-width="0.9" />
          {/* Back fanned cards */}
          <rect x="12" y="18" width="21" height="30" rx="3.5" fill="#171a20" stroke="#9ca3af" stroke-width="1.2" transform="rotate(-18 22 33)" />
          <rect x="18" y="15" width="21" height="30" rx="3.5" fill="#1b1e26" stroke="#b6bdc9" stroke-width="1.2" transform="rotate(-7 28 30)" />
          {/* Front Ace of Spades Gothic Card */}
          <g transform="rotate(11 39 33)">
            <rect x="27" y="14" width="24" height="35" rx="4" fill="url(#ga-hk-card)" stroke="#e2d5be" stroke-width="1.5" />
            <rect x="29.5" y="16.5" width="19" height="30" rx="2.5" stroke="#dc2626" stroke-width="0.9" stroke-opacity="0.7" />
            {/* Crimson glowing spade */}
            <path
              d="M39 22.5C36 26.8 32.5 29.8 32.5 33.4C32.5 35.8 34.3 37.3 36.4 37.3C37.6 37.3 38.4 36.8 39 36C39.6 36.8 40.4 37.3 41.6 37.3C43.7 37.3 45.5 35.8 45.5 33.4C45.5 29.8 42 26.8 39 22.5Z"
              fill="#7f1d1d"
              stroke="#ef4444"
              stroke-width="1.2"
            />
            <path d="M36.5 40.2H41.5L39 36.5L36.5 40.2Z" fill="#ef4444" />
            <text x="31" y="23" fill="#e8dcc4" font-size="6.5" font-weight="800" font-family="Georgia, serif">A</text>
          </g>
          {/* Subtle crimson glow */}
          <circle cx="40" cy="34" r="14" fill="#dc2626" fill-opacity="0.14" />
        </svg>
      );

    case 'connect4':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-c4-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#221820" />
              <stop offset="100%" stop-color="#0b0d11" />
            </linearGradient>
            <radialGradient id="ga-c4-red" cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#f87171" />
              <stop offset="55%" stop-color="#b91c1c" />
              <stop offset="100%" stop-color="#450a0a" />
            </radialGradient>
            <radialGradient id="ga-c4-gold" cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#fef08a" />
              <stop offset="55%" stop-color="#c9a252" />
              <stop offset="100%" stop-color="#6b4d16" />
            </radialGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-c4-bg)" stroke="#6c5a60" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" stroke="#3c2f34" stroke-width="0.9" />
          {/* Gothic Iron Rack */}
          <rect x="10" y="13" width="44" height="36" rx="5" fill="#171b23" stroke="#6c7585" stroke-width="1.6" />
          <path d="M8 49H56V52.5H8V49Z" fill="#272d38" stroke="#6c7585" stroke-width="1.1" />
          {/* 4x3 Holes & Tokens */}
          {[
            [18, 21, 'empty'], [27.3, 21, 'empty'], [36.6, 21, 'red'], [46, 21, 'empty'],
            [18, 31, 'red'], [27.3, 31, 'gold'], [36.6, 31, 'red'], [46, 31, 'gold'],
            [18, 41, 'red'], [27.3, 41, 'red'], [36.6, 41, 'gold'], [46, 41, 'red'],
          ].map(([cx, cy, kind], i) => (
            <circle
              key={i}
              cx={cx as number}
              cy={cy as number}
              r="3.6"
              fill={kind === 'red' ? 'url(#ga-c4-red)' : kind === 'gold' ? 'url(#ga-c4-gold)' : '#090b0f'}
              stroke={kind === 'empty' ? '#3d4452' : '#181014'}
              stroke-width="1"
            />
          ))}
        </svg>
      );

    case 'xo':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-xo-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#1e222b" />
              <stop offset="100%" stop-color="#0a0c10" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-xo-bg)" stroke="#687080" stroke-width="1.8" />
          {/* Stone Grid lines */}
          <path d="M24 9V55M42 9V55M9 24H55M9 42H55" stroke="#454d5c" stroke-width="1.6" stroke-linecap="round" />
          {/* Crimson Gothic Blade X */}
          <g>
            <path
              d="M12 12L24 21L36 12L27 24L36 36L24 27L12 36L21 24L12 12Z"
              fill="#b91c1c"
              stroke="#fca5a5"
              stroke-width="1.1"
              stroke-linejoin="round"
            />
            <path d="M16 16L32 32M32 16L16 32" stroke="#fecaca" stroke-width="1.1" stroke-opacity="0.7" />
          </g>
          {/* Silver-Blue Filigree Ring O */}
          <g>
            <circle cx="42" cy="42" r="10.5" fill="none" stroke="#93c5fd" stroke-width="3.6" />
            <circle cx="42" cy="42" r="10.5" fill="none" stroke="#e2e8f0" stroke-width="1.2" stroke-dasharray="3 2" />
            <path d="M42 29L43.6 32.5H40.4L42 29ZM42 55L43.6 51.5H40.4L42 55ZM29 42L32.5 40.4V43.6L29 42ZM55 42L51.5 40.4V43.6L55 42Z" fill="#dbeafe" />
          </g>
        </svg>
      );

    case 'billiards':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-bl-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#331117" />
              <stop offset="52%" stop-color="#141c27" />
              <stop offset="100%" stop-color="#080a0e" />
            </linearGradient>
            <radialGradient id="ga-bl-spot" cx="50%" cy="42%" r="58%">
              <stop offset="0%" stop-color="#dc2626" stop-opacity="0.38" />
              <stop offset="100%" stop-color="#080a0e" stop-opacity="0" />
            </radialGradient>
            <radialGradient id="ga-bl-8" cx="34%" cy="28%" r="72%">
              <stop offset="0%" stop-color="#5c6475" />
              <stop offset="40%" stop-color="#171a22" />
              <stop offset="85%" stop-color="#07080c" />
              <stop offset="100%" stop-color="#020305" />
            </radialGradient>
            <radialGradient id="ga-bl-red" cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#fca5a5" />
              <stop offset="45%" stop-color="#b91c1c" />
              <stop offset="100%" stop-color="#3f080c" />
            </radialGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-bl-bg)" stroke="#726068" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" fill="url(#ga-bl-spot)" stroke="#3e333c" stroke-width="0.9" />
          <path d="M8 15V8H15M49 8H56V15M8 49V56H15M49 56H56V49" stroke="#9ca3af" stroke-width="1.1" stroke-opacity="0.55" />
          <g stroke-linecap="round">
            <line x1="10" y1="53" x2="53" y2="10" stroke="#090b10" stroke-width="4.6" />
            <line x1="10" y1="53" x2="53" y2="10" stroke="#dfd2b8" stroke-width="2.6" />
            <line x1="10" y1="53" x2="25" y2="38" stroke="#181c24" stroke-width="3.4" />
            <line x1="21" y1="42" x2="25" y2="38" stroke="#dc2626" stroke-width="3.4" />
            <path d="M8 55L13 50M7 51L13 57" stroke="#cbd5e1" stroke-width="1.8" />
            <circle cx="10.5" cy="53.5" r="1.8" fill="#ef4444" />
            <line x1="54" y1="53" x2="11" y2="10" stroke="#090b10" stroke-width="4.6" />
            <line x1="54" y1="53" x2="11" y2="10" stroke="#c9a252" stroke-width="2.4" />
            <line x1="54" y1="53" x2="39" y2="38" stroke="#1e1518" stroke-width="3.4" />
            <circle cx="53.5" cy="53.5" r="2.1" fill="#eab308" stroke="#1f1608" stroke-width="0.8" />
          </g>
          <circle cx="20" cy="24" r="8.2" fill="url(#ga-bl-red)" stroke="#1f090c" stroke-width="1" />
          <circle cx="18.2" cy="22" r="2.5" fill="#fff" fill-opacity="0.32" />
          <circle cx="36" cy="36" r="14.5" fill="url(#ga-bl-8)" stroke="#94a3b8" stroke-width="1.2" />
          <circle cx="35.5" cy="35.5" r="6.3" fill="#f3ead8" stroke="#1e2430" stroke-width="0.8" />
          <text x="35.5" y="38.8" text-anchor="middle" fill="#090b10" font-size="9.5" font-weight="900" font-family="Georgia, serif">8</text>
          <path d="M26 27C28.5 23.8 33 22.4 37.5 23.2" stroke="#ffffff" stroke-width="1.8" stroke-linecap="round" stroke-opacity="0.45" />
          <circle cx="7" cy="7" r="1.3" fill="#9ca3af" />
          <circle cx="57" cy="7" r="1.3" fill="#9ca3af" />
          <circle cx="7" cy="57" r="1.3" fill="#9ca3af" />
          <circle cx="57" cy="57" r="1.3" fill="#9ca3af" />
        </svg>
      );

    case 'ludo':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-ld-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#2c1419" />
              <stop offset="55%" stop-color="#151820" />
              <stop offset="100%" stop-color="#080a0d" />
            </linearGradient>
            <linearGradient id="ga-ld-bone" x1="18" y1="14" x2="46" y2="44" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#faf3e3" />
              <stop offset="55%" stop-color="#dfd0b2" />
              <stop offset="100%" stop-color="#9e8964" />
            </linearGradient>
            <linearGradient id="ga-ld-obs" x1="8" y1="24" x2="26" y2="56" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#566073" />
              <stop offset="50%" stop-color="#1d222c" />
              <stop offset="100%" stop-color="#080a0e" />
            </linearGradient>
            <linearGradient id="ga-ld-red" x1="38" y1="26" x2="56" y2="58" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#f87171" />
              <stop offset="48%" stop-color="#b91c1c" />
              <stop offset="100%" stop-color="#450a0a" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-ld-bg)" stroke="#7c6855" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" stroke="#42352c" stroke-width="0.9" />
          <path d="M7 43L32 32L57 43L32 57L7 43Z" fill="#181215" stroke="#8c6d46" stroke-width="1.1" />
          <path d="M19.5 37.5L32 44L44.5 37.5L32 32L19.5 37.5Z" fill="#7f1d1d" fill-opacity="0.85" />
          <path d="M13 43L25 49.5L32 44L19.5 37.5L13 43Z" fill="#991b1b" fill-opacity="0.65" />
          <path d="M51 43L39 49.5L32 44L44.5 37.5L51 43Z" fill="#854d0e" fill-opacity="0.65" />
          <g>
            <polygon points="32,11 47,19 32,27 17,19" fill="#f7eedb" stroke="#2c2219" stroke-width="1.3" stroke-linejoin="round" />
            <polygon points="17,19 32,27 32,43 17,35" fill="url(#ga-ld-bone)" stroke="#2c2219" stroke-width="1.3" stroke-linejoin="round" />
            <polygon points="47,19 32,27 32,43 47,35" fill="#bfa982" stroke="#2c2219" stroke-width="1.3" stroke-linejoin="round" />
            <path d="M27 15L30 19L28 22M39 29L36 33" stroke="#4a3728" stroke-width="0.9" />
            <circle cx="32" cy="19" r="1.5" fill="#991b1b" />
            <circle cx="26" cy="19" r="1.3" fill="#991b1b" />
            <circle cx="38" cy="19" r="1.3" fill="#991b1b" />
            <circle cx="32" cy="15.2" r="1.3" fill="#991b1b" />
            <circle cx="32" cy="22.8" r="1.3" fill="#991b1b" />
            <circle cx="21.5" cy="25.5" r="1.4" fill="#7f1d1d" />
            <circle cx="24.5" cy="31" r="1.4" fill="#7f1d1d" />
            <circle cx="27.5" cy="36.5" r="1.4" fill="#7f1d1d" />
            <circle cx="41.5" cy="26.5" r="1.4" fill="#5f1115" />
            <circle cx="37.5" cy="34.5" r="1.4" fill="#5f1115" />
          </g>
          <g>
            <ellipse cx="16.5" cy="52.5" rx="7.5" ry="3.2" fill="#0d1016" stroke="#94a3b8" stroke-width="1.1" />
            <path d="M11 52C12 45 13.8 41 14.5 38H18.5C19.2 41 21 45 22 52H11Z" fill="url(#ga-ld-obs)" stroke="#cbd5e1" stroke-width="1.1" />
            <circle cx="16.5" cy="33.5" r="4.4" fill="url(#ga-ld-obs)" stroke="#cbd5e1" stroke-width="1.1" />
          </g>
          <g>
            <ellipse cx="47.5" cy="52.5" rx="7.5" ry="3.2" fill="#3b070b" stroke="#fca5a5" stroke-width="1.1" />
            <path d="M42 52C43 45 44.8 41 45.5 38H49.5C50.2 41 52 45 53 52H42Z" fill="url(#ga-ld-red)" stroke="#fca5a5" stroke-width="1.1" />
            <circle cx="47.5" cy="33.5" r="4.4" fill="url(#ga-ld-red)" stroke="#fecaca" stroke-width="1.1" />
          </g>
        </svg>
      );

    case 'snakes':
      return (
        <svg viewBox="0 0 64 64" width={size} height={size} fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="ga-sn-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#291d17" />
              <stop offset="55%" stop-color="#14171e" />
              <stop offset="100%" stop-color="#08090c" />
            </linearGradient>
            <linearGradient id="ga-sn-body" x1="20" y1="10" x2="52" y2="56" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#4b5e54" />
              <stop offset="50%" stop-color="#25332d" />
              <stop offset="100%" stop-color="#0e1412" />
            </linearGradient>
            <radialGradient id="ga-sn-apple" cx="35%" cy="30%" r="70%">
              <stop offset="0%" stop-color="#fca5a5" />
              <stop offset="45%" stop-color="#dc2626" />
              <stop offset="100%" stop-color="#450a0a" />
            </radialGradient>
          </defs>
          <rect x="2" y="2" width="60" height="60" rx="12" fill="url(#ga-sn-bg)" stroke="#7c6652" stroke-width="1.8" />
          <rect x="5" y="5" width="54" height="54" rx="9" stroke="#3d3228" stroke-width="0.9" />
          <g opacity="0.24">
            <rect x="8" y="8" width="12" height="12" fill="#e6d8be" />
            <rect x="32" y="8" width="12" height="12" fill="#e6d8be" />
            <rect x="20" y="20" width="12" height="12" fill="#e6d8be" />
            <rect x="44" y="20" width="12" height="12" fill="#e6d8be" />
            <rect x="8" y="32" width="12" height="12" fill="#e6d8be" />
            <rect x="32" y="32" width="12" height="12" fill="#e6d8be" />
            <rect x="20" y="44" width="12" height="12" fill="#e6d8be" />
            <rect x="44" y="44" width="12" height="12" fill="#e6d8be" />
          </g>
          <g stroke="#c9a252" stroke-linecap="round">
            <line x1="13" y1="53" x2="27" y2="15" stroke="#090b0f" stroke-width="4.2" />
            <line x1="21" y1="55" x2="35" y2="17" stroke="#090b0f" stroke-width="4.2" />
            <line x1="13" y1="53" x2="27" y2="15" stroke-width="2.2" />
            <line x1="21" y1="55" x2="35" y2="17" stroke-width="2.2" />
            <path d="M15.5 47L23.5 49M18 40L26 42M20.5 33L28.5 35M23 26L31 28M25.5 19L33.5 21" stroke-width="1.8" />
          </g>
          <circle cx="16" cy="17" r="6.4" fill="url(#ga-sn-apple)" stroke="#2b070a" stroke-width="1.1" />
          <path d="M16 10.6C16.2 8.8 17.8 7.8 19.2 8" stroke="#c9a252" stroke-width="1.3" stroke-linecap="round" />
          <ellipse cx="14" cy="14.5" rx="1.8" ry="1.1" transform="rotate(-28 14 14.5)" fill="#fff" fill-opacity="0.48" />
          <path
            d="M42 17C53 20 53 30 43 34C32 38 33 48 44 51C49 52.5 52 54.5 50 57"
            stroke="#06080b"
            stroke-width="8.5"
            stroke-linecap="round"
          />
          <path
            d="M42 17C53 20 53 30 43 34C32 38 33 48 44 51C49 52.5 52 54.5 50 57"
            stroke="url(#ga-sn-body)"
            stroke-width="6"
            stroke-linecap="round"
          />
          <path
            d="M42 17C53 20 53 30 43 34C32 38 33 48 44 51"
            stroke="#94a39e"
            stroke-width="1.4"
            stroke-dasharray="2.5 3.5"
            stroke-linecap="round"
          />
          <path d="M44 12L49 9M45 14.5L51 13" stroke="#9ca3af" stroke-width="1.5" stroke-linecap="round" />
          <path d="M35 16L42 12L46 16.5L41 20.5L35 18Z" fill="#293832" stroke="#090c10" stroke-width="1.2" stroke-linejoin="round" />
          <path d="M35 17.2L30 17.5L28 15.8M30 17.5L28 19.2" stroke="#ef4444" stroke-width="1.2" stroke-linecap="round" />
          <circle cx="39.5" cy="15.6" r="1.4" fill="#ef4444" />
          <circle cx="39.2" cy="15.5" r="0.5" fill="#fef08a" />
        </svg>
      );
  }
}

export function IconGamepad({ size = 20 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="2" y="6" width="20" height="12" rx="4" />
      <path d="M6 12h4M8 10v4" />
      <circle cx="15.5" cy="11" r="1" fill="currentColor" />
      <circle cx="17.5" cy="13" r="1" fill="currentColor" />
    </svg>
  );
}

export function IconSound({ on }: { on: boolean }) {
  return on ? (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M11 5L6 9H2v6h4l5 4V5z" />
      <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
      <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M11 5L6 9H2v6h4l5 4V5z" />
      <line x1="23" y1="9" x2="17" y2="15" />
      <line x1="17" y1="9" x2="23" y2="15" />
    </svg>
  );
}

export function IconBack() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M9 18l6-6-6-6" />
    </svg>
  );
}

export function IconHome() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
      <rect x="3" y="3" width="7.5" height="7.5" rx="1.6" />
      <rect x="13.5" y="3" width="7.5" height="7.5" rx="1.6" />
      <rect x="3" y="13.5" width="7.5" height="7.5" rx="1.6" />
      <rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.6" />
    </svg>
  );
}

export function IconRooms() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </svg>
  );
}

export function IconTrophy() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6" />
      <path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18" />
      <path d="M4 22h16" />
      <path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22" />
      <path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22" />
      <path d="M18 2H6v7a6 6 0 0 0 12 0V2Z" />
    </svg>
  );
}

export function IconUser() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <circle cx="12" cy="8" r="4" />
      <path d="M20 21a8 8 0 1 0-16 0" />
    </svg>
  );
}

export function IconShield() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <path d="M12 7v9" stroke-opacity="0.7" />
    </svg>
  );
}

export function IconFlip() {
  return (
    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M17 2l4 4-4 4" />
      <path d="M3 11v-1a4 4 0 0 1 4-4h14" />
      <path d="M7 22l-4-4 4-4" />
      <path d="M21 13v1a4 4 0 0 1-4 4H3" />
    </svg>
  );
}

export function IconPalette() {
  return (
    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <circle cx="13.5" cy="6.5" r=".8" fill="currentColor" />
      <circle cx="17.5" cy="10.5" r=".8" fill="currentColor" />
      <circle cx="8.5" cy="7.5" r=".8" fill="currentColor" />
      <circle cx="6.5" cy="12.5" r=".8" fill="currentColor" />
      <path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z" />
    </svg>
  );
}

export function IconFlag() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z" />
      <line x1="4" y1="22" x2="4" y2="15" />
    </svg>
  );
}

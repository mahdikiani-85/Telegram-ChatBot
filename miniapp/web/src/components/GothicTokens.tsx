/**
 * Custom Death Note Gothic Vector Game Tokens (Pure SVG — zero downloads):
 * - GothicXMark: Crimson beveled gothic blade cross
 * - GothicOMark: Silver-blue ornate gothic filigree ring
 * - Connect4Coin: Crimson Shinigami-feather medallion (P0) & Antique Gold L-Crown medallion (P1)
 * - HokmCompassMedallion: Silver-iron gothic thorn compass emblem for the Hokm table center
 */
import { SuitIcon, type SuitCode } from '../games/PlayingCard';
import { UiIcon } from './GothicUiIcons';

/** Crimson Gothic 4-Blade Cross (XO Player 0) */
export function GothicXMark({ className = 'xo-svg' }: { className?: string }) {
  return (
    <svg viewBox="0 0 100 100" class={`${className} xo-mark-x`} aria-label="X">
      <defs>
        <linearGradient id="dn-x-blade" x1="12" y1="12" x2="88" y2="88" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#ff6b74" />
          <stop offset="35%" stop-color="#dc2626" />
          <stop offset="70%" stop-color="#991b1b" />
          <stop offset="100%" stop-color="#4c090e" />
        </linearGradient>
        <linearGradient id="dn-x-hi" x1="88" y1="12" x2="12" y2="88" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#fecaca" />
          <stop offset="50%" stop-color="#ef4444" />
          <stop offset="100%" stop-color="#7f1d1d" />
        </linearGradient>
      </defs>
      {/* Outer dark shadow blade silhouette */}
      <path
        d="M14 14L41 34L50 38L59 34L86 14L66 41L62 50L66 59L86 86L59 66L50 62L41 66L14 86L34 59L38 50L34 41Z"
        fill="url(#dn-x-blade)"
        stroke="#2a070b"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
      {/* Metallic bevel edge highlight */}
      <path
        d="M17 17L42 36L50 40L58 36L83 17L64 42L60 50L64 58L83 83L58 64L50 60L42 64L17 83L36 58L40 50L36 42Z"
        fill="none"
        stroke="url(#dn-x-hi)"
        stroke-width="1.6"
        stroke-opacity="0.88"
      />
      {/* Faceted ruby inner spines */}
      <path d="M23 23L44 44M77 23L56 44M23 77L44 56M77 77L56 56" stroke="#fecaca" stroke-width="2" stroke-linecap="round" stroke-opacity="0.72" />
      {/* Center diamond gem */}
      <path d="M50 41L59 50L50 59L41 50Z" fill="#ef4444" stroke="#fee2e2" stroke-width="1.3" />
      <path d="M50 45L55 50L50 55L45 50Z" fill="#7f1d1d" />
      {/* Corner inner ruby diamonds */}
      <polygon points="29,29 33,27 35,31 31,33" fill="#fca5a5" opacity="0.85" />
      <polygon points="71,29 69,33 65,31 67,27" fill="#fca5a5" opacity="0.85" />
      <polygon points="29,71 31,67 35,69 33,73" fill="#fca5a5" opacity="0.85" />
      <polygon points="71,71 67,73 65,69 69,67" fill="#fca5a5" opacity="0.85" />
    </svg>
  );
}

/** Silver-Blue Ornate Gothic Filigree Ring (XO Player 1) */
export function GothicOMark({ className = 'xo-svg' }: { className?: string }) {
  return (
    <svg viewBox="0 0 100 100" class={`${className} xo-mark-o`} aria-label="O">
      <defs>
        <linearGradient id="dn-o-metal" x1="15" y1="15" x2="85" y2="85" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#f1f5f9" />
          <stop offset="35%" stop-color="#93c5fd" />
          <stop offset="68%" stop-color="#64748b" />
          <stop offset="100%" stop-color="#334155" />
        </linearGradient>
      </defs>
      {/* Main metallic ring */}
      <circle
        cx="50"
        cy="50"
        r="32"
        fill="none"
        stroke="#0f172a"
        stroke-width="13"
      />
      <circle
        cx="50"
        cy="50"
        r="32"
        fill="none"
        stroke="url(#dn-o-metal)"
        stroke-width="9.5"
      />
      {/* Inner recessed gothic filigree track */}
      <circle
        cx="50"
        cy="50"
        r="32"
        fill="none"
        stroke="#1e293b"
        stroke-width="3.6"
        stroke-dasharray="7 5"
      />
      {/* Specular rim rings */}
      <circle cx="50" cy="50" r="36.5" fill="none" stroke="#dbeafe" stroke-width="1" stroke-opacity="0.7" />
      <circle cx="50" cy="50" r="27.2" fill="none" stroke="#bae6fd" stroke-width="1" stroke-opacity="0.75" />
      {/* 4 Cardinal Gothic Diamond Spikes */}
      {[0, 90, 180, 270].map((deg) => (
        <g key={deg} transform={`rotate(${deg} 50 50)`}>
          <path
            d="M50 7L55.5 18L50 24L44.5 18Z"
            fill="url(#dn-o-metal)"
            stroke="#1e293b"
            stroke-width="1.3"
            stroke-linejoin="round"
          />
          <path d="M50 10.5L52.4 17.5L50 20.5L47.6 17.5Z" fill="#e0f2fe" opacity="0.85" />
        </g>
      ))}
      {/* 4 Diagonal Subtle Scrolls */}
      {[45, 135, 225, 315].map((deg) => (
        <circle
          key={deg}
          cx="50"
          cy="18"
          r="2.1"
          fill="#e2e8f0"
          stroke="#1e293b"
          stroke-width="0.9"
          transform={`rotate(${deg} 50 50)`}
        />
      ))}
    </svg>
  );
}

/** Connect 4 Ornate Medallion Token: Crimson Feather (P0) vs Antique Gold L-Crown (P1) */
export function Connect4Coin({
  player,
  className = '',
}: {
  player: 0 | 1;
  className?: string;
}) {
  const isCrimson = player === 0;
  return (
    <svg viewBox="0 0 80 80" class={`c4-coin-svg ${className}`} aria-hidden="true">
      <defs>
        <radialGradient id={`c4-grad-${player}`} cx="34%" cy="28%" r="72%">
          {isCrimson ? (
            <>
              <stop offset="0%" stop-color="#f87171" />
              <stop offset="38%" stop-color="#b91c1c" />
              <stop offset="78%" stop-color="#6b1015" />
              <stop offset="100%" stop-color="#2e0608" />
            </>
          ) : (
            <>
              <stop offset="0%" stop-color="#fef3c7" />
              <stop offset="38%" stop-color="#d4ad5a" />
              <stop offset="78%" stop-color="#8b6928" />
              <stop offset="100%" stop-color="#453210" />
            </>
          )}
        </radialGradient>
        <radialGradient id={`c4-inner-${player}`} cx="40%" cy="35%" r="65%">
          {isCrimson ? (
            <>
              <stop offset="0%" stop-color="#dc2626" />
              <stop offset="65%" stop-color="#7f1d1d" />
              <stop offset="100%" stop-color="#3f080b" />
            </>
          ) : (
            <>
              <stop offset="0%" stop-color="#e8c878" />
              <stop offset="65%" stop-color="#a88437" />
              <stop offset="100%" stop-color="#5d4416" />
            </>
          )}
        </radialGradient>
      </defs>

      {/* Outer Metallic Coin Rim */}
      <circle
        cx="40"
        cy="40"
        r="37"
        fill={`url(#c4-grad-${player})`}
        stroke={isCrimson ? '#2a0608' : '#3a280a'}
        stroke-width="2"
      />
      {/* Beveled Inner Dish */}
      <circle
        cx="40"
        cy="40"
        r="28.5"
        fill={`url(#c4-inner-${player})`}
        stroke={isCrimson ? '#fca5a5' : '#fef08a'}
        stroke-width="1"
        stroke-opacity="0.55"
      />
      {/* 8 Gothic Notched Rim Studs */}
      {[0, 45, 90, 135, 180, 225, 270, 315].map((deg) => (
        <polygon
          key={deg}
          points="40,5 42.3,10.5 40,12.5 37.7,10.5"
          fill={isCrimson ? '#fca5a5' : '#fef3c7'}
          fill-opacity="0.78"
          transform={`rotate(${deg} 40 40)`}
        />
      ))}

      {/* Center Embossed Emblem */}
      {isCrimson ? (
        /* Embossed Shinigami Feather */
        <g transform="translate(40,40) rotate(26) translate(-40,-40)">
          <path
            d="M42 18C49 25 51 38 47 50C44 56 39 60 36 62C34 55 31 46 31 37C31 28 36 21 42 18Z"
            fill="#2b0609"
            stroke="#f87171"
            stroke-width="1.1"
            stroke-opacity="0.65"
          />
          <path d="M41 21C40 35 38 51 35 65" stroke="#fca5a5" stroke-width="1.3" stroke-linecap="round" stroke-opacity="0.7" />
          <path d="M47 32L40 36M47 43L39 46M32 39L39 42" stroke="#7f1d1d" stroke-width="1.3" stroke-linecap="round" />
        </g>
      ) : (
        /* Embossed Royal Gothic Crown with 'L' */
        <g>
          <path
            d="M23 48L20 31L30 37L40 24L50 37L60 31L57 48H23Z"
            fill="#6c4d18"
            stroke="#fef3c7"
            stroke-width="1.2"
            stroke-linejoin="round"
            stroke-opacity="0.85"
          />
          <rect
            x="24"
            y="48.5"
            width="32"
            height="5.5"
            rx="2"
            fill="#563c11"
            stroke="#fde68a"
            stroke-width="1"
            stroke-opacity="0.75"
          />
          <circle cx="40" cy="22" r="2.2" fill="#fef3c7" />
          <circle cx="20" cy="29" r="1.7" fill="#fef3c7" />
          <circle cx="60" cy="29" r="1.7" fill="#fef3c7" />
          {/* Gothic L inside crown */}
          <path
            d="M37.5 35.5H40V43.5H43.5V45.5H37.5V35.5Z"
            fill="#fef3c7"
            opacity="0.92"
          />
        </g>
      )}
    </svg>
  );
}

/** Silver-Iron Gothic Thorn Compass Medallion for Hokm Velvet Table Center */
export function HokmCompassMedallion({
  trump,
  red,
}: {
  trump: SuitCode | null;
  red?: boolean;
}) {
  return (
    <div class="hokm-medallion" aria-hidden="true">
      <svg viewBox="0 0 180 180" width="164" height="164" class="hokm-compass-svg">
        <defs>
          <linearGradient id="hk-iron" x1="20" y1="20" x2="160" y2="160" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stop-color="#cbd5e1" stop-opacity="0.75" />
            <stop offset="50%" stop-color="#64748b" stop-opacity="0.55" />
            <stop offset="100%" stop-color="#1e293b" stop-opacity="0.7" />
          </linearGradient>
        </defs>
        {/* Outer double gothic rings */}
        <circle cx="90" cy="90" r="62" fill="rgba(10,12,16,0.22)" stroke="url(#hk-iron)" stroke-width="3.2" />
        <circle cx="90" cy="90" r="52" fill="none" stroke="url(#hk-iron)" stroke-width="1.6" stroke-dasharray="6 4" />
        <circle cx="90" cy="90" r="38" fill="rgba(10,12,16,0.34)" stroke="url(#hk-iron)" stroke-width="2" />
        {/* 8 Gothic Spikes around compass */}
        {[0, 45, 90, 135, 180, 225, 270, 315].map((deg, idx) => {
          const major = idx % 2 === 0;
          return (
            <g key={deg} transform={`rotate(${deg} 90 90)`}>
              <path
                d={major ? 'M90 6L98 30L90 38L82 30Z' : 'M90 18L95 34L90 40L85 34Z'}
                fill="url(#hk-iron)"
                stroke="#0f172a"
                stroke-width="1.1"
              />
              {major && (
                <path d="M90 11L93 29L90 33L87 29Z" fill="#e2e8f0" fill-opacity="0.45" />
              )}
            </g>
          );
        })}
      </svg>
      <div class="hokm-medallion-core">
        {trump ? (
          <span class={`medallion-suit${red ? ' red' : ''}`}>
            <SuitIcon suit={trump} size={30} />
          </span>
        ) : (
          <span class="medallion-crown"><UiIcon name="crown" size={26} /></span>
        )}
      </div>
    </div>
  );
}

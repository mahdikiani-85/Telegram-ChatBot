/**
 * Central Death Note Gothic UI Icon & Emote Library.
 * Replaces every single platform/system emoji across the entire Mini App
 * with crisp, cohesive gothic icons (zero emoji dependency, razor-sharp at 14px..48px).
 */

export type UiIconName =
  | 'bolt'
  | 'bot'
  | 'megaphone'
  | 'users'
  | 'user'
  | 'globe'
  | 'lock'
  | 'crown'
  | 'trophy'
  | 'medal1'
  | 'medal2'
  | 'medal3'
  | 'gem'
  | 'gift'
  | 'masks'
  | 'brain'
  | 'chat'
  | 'refresh'
  | 'copy'
  | 'share'
  | 'check'
  | 'checkCircle'
  | 'ban'
  | 'wrench'
  | 'dotGreen'
  | 'lightbulb'
  | 'flag'
  | 'exit'
  | 'eye'
  | 'scales'
  | 'feather'
  | 'finishFlag'
  | 'handshake'
  | 'flame'
  | 'sparkle'
  | 'infinity'
  | 'shield'
  | 'chartUp'
  | 'chartBar'
  | 'sliders'
  | 'ticket'
  | 'trash'
  | 'plus'
  | 'rocket'
  | 'scroll'
  | 'clock'
  | 'bell'
  | 'award'
  | 'gamepad'
  | 'dice'
  | 'kingWhite'
  | 'kingBlack'
  | 'close'
  | 'star'
  | 'undo';

interface UiIconProps {
  name: UiIconName;
  size?: number;
  className?: string;
}

export function UiIcon({ name, size = 16, className = 'ui-ico' }: UiIconProps) {
  const base = {
    viewBox: '0 0 24 24',
    width: size,
    height: size,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': 1.9,
    'stroke-linecap': 'round' as const,
    'stroke-linejoin': 'round' as const,
    class: className,
    'aria-hidden': 'true' as const,
    style: { display: 'inline-block', verticalAlign: '-0.18em', flexShrink: 0 },
  };

  switch (name) {
    case 'bolt':
      return (
        <svg {...base}>
          <path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" fill="currentColor" fill-opacity="0.22" />
        </svg>
      );
    case 'bot':
      return (
        <svg {...base}>
          <rect x="4" y="8" width="16" height="12" rx="3" fill="currentColor" fill-opacity="0.14" />
          <path d="M12 4v4M9 4h6M2 13h2M20 13h2" />
          <circle cx="9.2" cy="13.5" r="1.2" fill="currentColor" />
          <circle cx="14.8" cy="13.5" r="1.2" fill="currentColor" />
          <path d="M9.5 17h5" />
        </svg>
      );
    case 'megaphone':
      return (
        <svg {...base}>
          <path d="M3 11v2a1 1 0 0 0 1 1h2l5 5v-6l8-4V5l-8 4H4a1 1 0 0 0-1 1z" fill="currentColor" fill-opacity="0.14" />
          <path d="M19 9a3 3 0 0 1 0 6" />
        </svg>
      );
    case 'users':
      return (
        <svg {...base}>
          <circle cx="9" cy="8" r="3.2" />
          <path d="M3 19c0-3.2 2.7-5 6-5s6 1.8 6 5" />
          <circle cx="16.5" cy="9" r="2.5" />
          <path d="M16.5 14c2.3 0 4.5 1.3 4.5 4.2" />
        </svg>
      );
    case 'user':
      return (
        <svg {...base}>
          <circle cx="12" cy="8" r="3.6" />
          <path d="M4.5 20c0-3.8 3.4-6 7.5-6s7.5 2.2 7.5 6" />
        </svg>
      );
    case 'globe':
      return (
        <svg {...base}>
          <circle cx="12" cy="12" r="9" />
          <path d="M3 12h18M12 3a13 13 0 0 1 0 18M12 3a13 13 0 0 0 0 18" />
        </svg>
      );
    case 'lock':
      return (
        <svg {...base}>
          <rect x="5" y="11" width="14" height="10" rx="2.5" fill="currentColor" fill-opacity="0.16" />
          <path d="M8 11V7.5a4 4 0 0 1 8 0V11" />
          <circle cx="12" cy="16" r="1.2" fill="currentColor" />
        </svg>
      );
    case 'crown':
      return (
        <svg {...base} stroke="#eab308">
          <path d="M3 17L5 7l4.5 4L12 5l2.5 6L19 7l2 10H3z" fill="#c9a252" fill-opacity="0.32" />
          <path d="M4 20h16" stroke="#fde68a" />
          <circle cx="12" cy="13.5" r="1.4" fill="#ef4444" stroke="none" />
        </svg>
      );
    case 'trophy':
      return (
        <svg {...base} stroke="#eab308">
          <path d="M7 4h10v5a5 5 0 0 1-10 0V4z" fill="#c9a252" fill-opacity="0.28" />
          <path d="M7 6H4a2 2 0 0 0 0 4h3M17 6h3a2 2 0 0 1 0 4h-3M12 14v5M8 20h8" />
        </svg>
      );
    case 'medal1':
    case 'medal2':
    case 'medal3': {
      const col = name === 'medal1' ? '#facc15' : name === 'medal2' ? '#e2e8f0' : '#f59e0b';
      const num = name === 'medal1' ? '1' : name === 'medal2' ? '2' : '3';
      return (
        <svg {...base} stroke={col}>
          <path d="M8 3l4 6 4-6" stroke-width="1.6" />
          <circle cx="12" cy="15" r="6" fill={col} fill-opacity="0.22" />
          <text x="12" y="18" text-anchor="middle" fill={col} stroke="none" font-size="8.5" font-weight="900" font-family="Georgia, serif">
            {num}
          </text>
        </svg>
      );
    }
    case 'gem':
      return (
        <svg {...base} stroke="#7dd3fc">
          <path d="M6 4h12l4 5.5L12 21 2 9.5 6 4z" fill="#38bdf8" fill-opacity="0.22" />
          <path d="M2 9.5h20M8.5 4L12 21l3.5-17" stroke-width="1.3" />
        </svg>
      );
    case 'gift':
      return (
        <svg {...base} stroke="#f87171">
          <rect x="3" y="8" width="18" height="4" rx="1" fill="#ef4444" fill-opacity="0.2" />
          <path d="M5 12v8a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-8M12 8v13" />
          <path d="M12 8H8.5a2 2 0 1 1 0-4C11 4 12 8 12 8zm0 0h3.5a2 2 0 1 0 0-4C13 4 12 8 12 8z" />
        </svg>
      );
    case 'masks':
      return (
        <svg {...base} stroke="#d4b483">
          <path d="M4 5c4-1 8-1 12 0v6c0 4.5-3 7.5-6 8.5C7 18.5 4 15.5 4 11V5z" fill="#c9a252" fill-opacity="0.16" />
          <path d="M8 10h.01M12 10h.01M8 14c1.2 1 2.8 1 4 0" />
          <path d="M16 8c2 .2 3.5.7 4 1v5c0 3.2-1.8 5.4-4 6.5" stroke-opacity="0.7" />
        </svg>
      );
    case 'brain':
      return (
        <svg {...base} stroke="#c084fc">
          <path d="M9.5 4a3.5 3.5 0 0 0-3.2 4.8A3.5 3.5 0 0 0 6 15a3.5 3.5 0 0 0 5.5 2.8V4.5A2.5 2.5 0 0 0 9.5 4z" fill="#a855f7" fill-opacity="0.16" />
          <path d="M14.5 4a3.5 3.5 0 0 1 3.2 4.8A3.5 3.5 0 0 1 18 15a3.5 3.5 0 0 1-5.5 2.8V4.5A2.5 2.5 0 0 1 14.5 4z" fill="#a855f7" fill-opacity="0.16" />
        </svg>
      );
    case 'chat':
      return (
        <svg {...base}>
          <path d="M21 11.5a8.5 8.5 0 0 1-12.6 7.4L3 20.5l1.6-4.8A8.5 8.5 0 1 1 21 11.5z" fill="currentColor" fill-opacity="0.14" />
        </svg>
      );
    case 'refresh':
      return (
        <svg {...base}>
          <path d="M20 11a8 8 0 1 0 2 5.3M20 4v7h-7" />
        </svg>
      );
    case 'copy':
      return (
        <svg {...base}>
          <rect x="9" y="9" width="11" height="11" rx="2" fill="currentColor" fill-opacity="0.14" />
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
        </svg>
      );
    case 'share':
      return (
        <svg {...base}>
          <path d="M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M16 6l-4-4-4 4M12 2v13" />
        </svg>
      );
    case 'check':
      return (
        <svg {...base}>
          <path d="M5 12.5l4.5 4.5L19 7.5" stroke-width="2.3" />
        </svg>
      );
    case 'checkCircle':
      return (
        <svg {...base} stroke="#4ade80">
          <circle cx="12" cy="12" r="9" fill="#22c55e" fill-opacity="0.16" />
          <path d="M8.5 12.5l2.5 2.5 5-5.5" stroke-width="2.2" />
        </svg>
      );
    case 'ban':
      return (
        <svg {...base} stroke="#f87171">
          <circle cx="12" cy="12" r="9" fill="#ef4444" fill-opacity="0.16" />
          <path d="M6.5 6.5l11 11" />
        </svg>
      );
    case 'wrench':
      return (
        <svg {...base} stroke="#fbbf24">
          <path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.3 2.3-3-3 2.3-2.3z" fill="#eab308" fill-opacity="0.2" />
        </svg>
      );
    case 'dotGreen':
      return (
        <svg {...base} stroke="none">
          <circle cx="12" cy="12" r="6" fill="#22c55e" />
          <circle cx="12" cy="12" r="9" fill="#22c55e" fill-opacity="0.24" />
        </svg>
      );
    case 'lightbulb':
      return (
        <svg {...base} stroke="#fbbf24">
          <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5V15h8v-1.5A6 6 0 0 0 12 3z" fill="#eab308" fill-opacity="0.16" />
        </svg>
      );
    case 'flag':
      return (
        <svg {...base} stroke="#f87171">
          <path d="M5 3v18M5 4h12l-2.5 4.5L17 13H5" fill="#dc2626" fill-opacity="0.22" />
        </svg>
      );
    case 'exit':
      return (
        <svg {...base}>
          <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
        </svg>
      );
    case 'eye':
      return (
        <svg {...base}>
          <path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z" />
          <circle cx="12" cy="12" r="2.7" fill="currentColor" />
        </svg>
      );
    case 'scales':
      return (
        <svg {...base} stroke="#cbd5e1">
          <path d="M12 3v17M5 7h14M8 20h8M5 7L2.5 13h5L5 7zm14 0l-2.5 6h5L19 7z" fill="#94a3b8" fill-opacity="0.18" />
        </svg>
      );
    case 'feather':
      return (
        <svg {...base} stroke="#fca5a5">
          <path d="M19 4c-5 0-10 4-13 10l-2 6 6-2c6-3 10-8 10-13l-1-1z" fill="#991b1b" fill-opacity="0.3" />
          <path d="M16 7L5 19" />
        </svg>
      );
    case 'finishFlag':
      return (
        <svg {...base} stroke="#e6d8be">
          <path d="M5 3v18M5 4h13v9H5" fill="#e6d8be" fill-opacity="0.16" />
          <path d="M9 4v9M13 4v9M5 8.5h13" stroke-width="1.3" />
        </svg>
      );
    case 'handshake':
      return (
        <svg {...base} stroke="#e6d8be">
          <path d="M3 12l4-4 4 2 4-2 6 5-3 3-3-2-3 3-3-1-6-4z" fill="#c9a252" fill-opacity="0.2" />
        </svg>
      );
    case 'flame':
      return (
        <svg {...base} stroke="#f97316">
          <path d="M12 2c2 3.5 6 5.8 6 11a6 6 0 1 1-12 0c0-2.8 1.5-5 3-6.5 0 2 1.2 3 2 3 .5-2.5 0-5.5 1-7.5z" fill="#ef4444" fill-opacity="0.35" />
        </svg>
      );
    case 'sparkle':
      return (
        <svg {...base} stroke="#fde047">
          <path d="M12 2l2.3 7.2L21.5 12l-7.2 2.3L12 21.5l-2.3-7.2L2.5 12l7.2-2.8L12 2z" fill="#eab308" fill-opacity="0.28" />
        </svg>
      );
    case 'infinity':
      return (
        <svg {...base} stroke="#7dd3fc">
          <path d="M18.2 8.5a3.5 3.5 0 0 1 0 7c-2.5 0-4.2-2.2-6.2-3.5-2-1.3-3.7-3.5-6.2-3.5a3.5 3.5 0 0 0 0 7c2.5 0 4.2-2.2 6.2-3.5 2-1.3 3.7-3.5 6.2-3.5z" />
        </svg>
      );
    case 'shield':
      return (
        <svg {...base} stroke="#93c5fd">
          <path d="M12 3l8 3v6c0 5-3.4 8.2-8 9.5C7.4 20.2 4 17 4 12V6l8-3z" fill="#3b82f6" fill-opacity="0.18" />
        </svg>
      );
    case 'chartUp':
      return (
        <svg {...base} stroke="#4ade80">
          <path d="M3 19h18M5 15l5-5 4 3 5-6M15 7h4v4" />
        </svg>
      );
    case 'chartBar':
      return (
        <svg {...base} stroke="#7dd3fc">
          <path d="M4 20h16M7 20v-7M12 20V8M17 20v-11" stroke-width="2.4" />
        </svg>
      );
    case 'sliders':
      return (
        <svg {...base}>
          <path d="M4 7h16M4 17h16" />
          <circle cx="9" cy="7" r="2.2" fill="currentColor" />
          <circle cx="15" cy="17" r="2.2" fill="currentColor" />
        </svg>
      );
    case 'ticket':
      return (
        <svg {...base} stroke="#eab308">
          <path d="M3 8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4V8z" fill="#c9a252" fill-opacity="0.2" />
          <path d="M13 6v12" stroke-dasharray="2 2" />
        </svg>
      );
    case 'trash':
      return (
        <svg {...base}>
          <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5" />
        </svg>
      );
    case 'plus':
      return (
        <svg {...base}>
          <path d="M12 5v14M5 12h14" stroke-width="2.2" />
        </svg>
      );
    case 'rocket':
      return (
        <svg {...base} stroke="#f87171">
          <path d="M14 4c3 0 6 0 6 0s0 3 0 6c0 4-3 7-7 9l-4-4c2-4 5-7 5-11z" fill="#ef4444" fill-opacity="0.2" />
          <path d="M9 15l-4 1 1-4M13 11a1.5 1.5 0 1 0 0-.01" />
        </svg>
      );
    case 'scroll':
      return (
        <svg {...base} stroke="#d4b483">
          <path d="M6 4h11a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6a2 2 0 0 1 1-1.7z" fill="#c9a252" fill-opacity="0.16" />
          <path d="M9 9h6M9 13h6M9 17h4" />
        </svg>
      );
    case 'clock':
      return (
        <svg {...base}>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3 2" />
        </svg>
      );
    case 'bell':
      return (
        <svg {...base} stroke="#fbbf24">
          <path d="M18 16H6l1.5-2V10a4.5 4.5 0 1 1 9 0v4L18 16zM10 19a2 2 0 0 0 4 0" fill="#eab308" fill-opacity="0.18" />
        </svg>
      );
    case 'award':
      return (
        <svg {...base} stroke="#eab308">
          <circle cx="12" cy="9" r="5.5" fill="#c9a252" fill-opacity="0.22" />
          <path d="M8.5 14l-1.5 7 5-2.5 5 2.5-1.5-7" />
        </svg>
      );
    case 'gamepad':
      return (
        <svg {...base}>
          <rect x="2" y="6" width="20" height="12" rx="4" fill="currentColor" fill-opacity="0.14" />
          <path d="M6 12h4M8 10v4" />
          <circle cx="15.5" cy="11" r="1" fill="currentColor" />
          <circle cx="17.5" cy="13" r="1" fill="currentColor" />
        </svg>
      );
    case 'dice':
      return (
        <svg {...base}>
          <rect x="4" y="4" width="16" height="16" rx="3.5" fill="currentColor" fill-opacity="0.14" />
          <circle cx="8.5" cy="8.5" r="1.1" fill="currentColor" />
          <circle cx="15.5" cy="8.5" r="1.1" fill="currentColor" />
          <circle cx="12" cy="12" r="1.1" fill="currentColor" />
          <circle cx="8.5" cy="15.5" r="1.1" fill="currentColor" />
          <circle cx="15.5" cy="15.5" r="1.1" fill="currentColor" />
        </svg>
      );
    case 'kingWhite':
      return (
        <svg {...base} stroke="#f3ede0">
          <path d="M12 3v4M10 5h4M7 19h10l1.5-8-3.5 2-3-4-3 4-3.5-2L7 19z" fill="#f3ede0" fill-opacity="0.28" />
        </svg>
      );
    case 'kingBlack':
      return (
        <svg {...base} stroke="#94a3b8">
          <path d="M12 3v4M10 5h4M7 19h10l1.5-8-3.5 2-3-4-3 4-3.5-2L7 19z" fill="#1e2430" />
        </svg>
      );
    case 'close':
      return (
        <svg {...base}>
          <path d="M6 6l12 12M18 6L6 18" stroke-width="2.1" />
        </svg>
      );
    case 'star':
      return (
        <svg {...base} stroke="#facc15">
          <path
            d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9L12 3z"
            fill="#eab308"
            fill-opacity="0.28"
          />
        </svg>
      );
    case 'undo':
      return (
        <svg {...base}>
          <path d="M9 14L4 9l5-5" />
          <path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11" />
        </svg>
      );
  }
}

/**
 * Bespoke Death Note Gothic Emote Icons (replaces all smiley emojis in EmoteBar & floating seat pops!)
 */
export function EmoteIcon({ emote, size = 18 }: { emote: string; size?: number }) {
  switch (emote) {
    case 'gg':
      return <UiIcon name="handshake" size={size} />;
    case 'nice':
      return <UiIcon name="crown" size={size} />;
    case 'fire':
      return <UiIcon name="flame" size={size} />;
    case 'think':
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="#93c5fd" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style={{ display: 'inline-block', verticalAlign: 'middle' }}>
          <circle cx="12" cy="11" r="8" fill="#1e293b" />
          <path d="M9.5 9a2.5 2.5 0 1 1 3.7 2.2c-.8.4-1.2 1-1.2 1.8" />
          <circle cx="12" cy="16.2" r="0.9" fill="#93c5fd" stroke="none" />
        </svg>
      );
    case 'wow':
      return <UiIcon name="bolt" size={size} />;
    case 'laugh':
      return <UiIcon name="masks" size={size} />;
    case 'oops':
      return <UiIcon name="feather" size={size} />;
    default:
      return <UiIcon name="sparkle" size={size} />;
  }
}

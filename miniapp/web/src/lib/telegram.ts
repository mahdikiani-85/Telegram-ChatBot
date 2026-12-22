/** Telegram Mini App SDK bridge with safe browser fallbacks. */

interface TgWebApp {
  initData: string;
  initDataUnsafe?: { start_param?: string; user?: { id: number; first_name?: string } };
  colorScheme?: 'dark' | 'light';
  platform?: string;
  ready: () => void;
  expand: () => void;
  disableVerticalSwipes?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  openTelegramLink?: (url: string) => void;
  BackButton?: {
    show: () => void;
    hide: () => void;
    onClick: (fn: () => void) => void;
    offClick: (fn: () => void) => void;
  };
  HapticFeedback?: {
    impactOccurred: (style: 'light' | 'medium' | 'heavy' | 'rigid' | 'soft') => void;
    notificationOccurred: (type: 'error' | 'success' | 'warning') => void;
    selectionChanged: () => void;
  };
}

function getTg(): TgWebApp | null {
  const w = window as unknown as { Telegram?: { WebApp?: TgWebApp } };
  return w.Telegram?.WebApp || null;
}

export function initTelegram(): void {
  const tg = getTg();
  if (!tg) return;
  try {
    tg.ready();
    tg.expand();
    tg.disableVerticalSwipes?.();
    tg.setHeaderColor?.('#080a0d');
    tg.setBackgroundColor?.('#080a0d');
  } catch {
    // ignore SDK version differences
  }
}

export function getInitData(): string {
  return getTg()?.initData || '';
}

export function isInTelegram(): boolean {
  return Boolean(getTg()?.initData);
}

export function getInitialRoomCode(): string | null {
  try {
    const url = new URL(window.location.href);
    const q = url.searchParams.get('room');
    if (q && /^[A-Za-z0-9]{4,12}$/.test(q)) return q.toUpperCase();
    const sp = (getTg()?.initDataUnsafe?.start_param || '').trim();
    const m = sp.match(/(?:^|_)r_([A-Za-z0-9]{4,12})$/);
    if (m) return m[1].toUpperCase();
  } catch {
    // ignore
  }
  return null;
}

export function getInitialTab(): 'home' | 'rooms' | 'board' | 'profile' | 'admin' {
  try {
    const url = new URL(window.location.href);
    const q = url.searchParams.get('tab');
    if (q === 'rooms' || q === 'board' || q === 'profile' || q === 'admin') {
      return q;
    }
    const sp = (getTg()?.initDataUnsafe?.start_param || '').trim();
    if (sp === 'lb' || sp.endsWith('_lb')) return 'board';
  } catch {
    // ignore
  }
  return 'home';
}

export function haptic(kind: 'tap' | 'move' | 'heavy' | 'success' | 'error' | 'select'): void {
  const h = getTg()?.HapticFeedback;
  if (!h) return;
  try {
    if (kind === 'select') h.selectionChanged();
    else if (kind === 'success') h.notificationOccurred('success');
    else if (kind === 'error') h.notificationOccurred('error');
    else if (kind === 'heavy') h.impactOccurred('heavy');
    else if (kind === 'move') h.impactOccurred('medium');
    else h.impactOccurred('light');
  } catch {
    // ignore
  }
}

export function setBackButton(visible: boolean, handler?: () => void): () => void {
  const bb = getTg()?.BackButton;
  if (!bb) return () => {};
  try {
    if (visible && handler) {
      bb.onClick(handler);
      bb.show();
      return () => {
        try {
          bb.offClick(handler);
        } catch {}
      };
    }
    bb.hide();
  } catch {
    // ignore
  }
  return () => {};
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.readOnly = true;
      ta.setAttribute('aria-hidden', 'true');
      ta.style.position = 'fixed';
      ta.style.top = '0';
      ta.style.left = '-9999px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.focus({ preventScroll: true });
      ta.setSelectionRange(0, text.length);
      const ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

export function shareInvite(
  gameTitle: string,
  code: string,
  botUsername?: string,
  scope?: string,
): void {
  const uname = (botUsername || '').trim();
  const startArg =
    scope && /^g-?\d+$/.test(scope) ? `${scope}_r_${code}` : `r_${code}`;
  // Inside Telegram (or whenever bot username is known), share the official Mini App
  // deep-link so friends open inside Telegram with full auth & Elo instead of as a guest.
  const shareUrl = uname
    ? `https://t.me/${encodeURIComponent(uname)}?startapp=${encodeURIComponent(startArg)}`
    : `${window.location.origin}/?room=${encodeURIComponent(code)}`;
  const text = `بیا ${gameTitle} بازی کنیم! کد اتاق: ${code}`;
  const tg = getTg();
  const tgShare = `https://t.me/share/url?url=${encodeURIComponent(shareUrl)}&text=${encodeURIComponent(text)}`;
  if (isInTelegram() && tg?.openTelegramLink) {
    tg.openTelegramLink(tgShare);
    return;
  }
  if (navigator.share) {
    navigator.share({ title: gameTitle, text, url: shareUrl }).catch(() => {});
    return;
  }
  window.open(tgShare, '_blank', 'noopener,noreferrer');
}

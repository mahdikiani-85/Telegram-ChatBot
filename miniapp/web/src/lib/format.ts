import type { GameKey } from '../types';

const FA_DIGITS = ['۰', '۱', '۲', '۳', '۴', '۵', '۶', '۷', '۸', '۹'];

export function toFa(value: number | string): string {
  return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
}

/** Normalize Persian (۰-۹) and Arabic-Indic (٠-٩) digits to ASCII 0-9. */
export function normalizeDigits(value: string): string {
  return value
    .replace(/[۰-۹]/g, (ch) => String(ch.charCodeAt(0) - 0x06f0))
    .replace(/[٠-٩]/g, (ch) => String(ch.charCodeAt(0) - 0x0660));
}

export function formatClock(ms: number): string {
  const clamped = Math.max(0, Math.floor(ms));
  const totalSec = Math.floor(clamped / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (clamped < 10_000) {
    const tenths = Math.floor((clamped % 1000) / 100);
    return toFa(`${mins}:${String(secs).padStart(2, '0')}.${tenths}`);
  }
  return toFa(`${mins}:${String(secs).padStart(2, '0')}`);
}

const MAP_TITLES_FA: Record<string, string> = {
  // Billiards
  shinigami: 'تالار شینیگامی',
  kira: 'دفترچه کیرا',
  detective: 'میز کارآگاه ال',
  ryuk: 'محراب ریوک',
  // Ludo
  classic: 'قلعه گوتیک',
  graveyard: 'مسیر گورستان',
  express: 'تخته‌سنگ سریع',
  // Snakes & Ladders
  checker: 'شطرنجی سیب ریوک',
  parchment: 'کاغذ پوستی کهنه',
  tower: 'برج پرریسک ریوک',
};

export function formatOptionsLabel(game: GameKey, options: Record<string, unknown>): string {
  if (game === 'chess') {
    const tc = String(options.tc || '5+0');
    return tc === 'none' ? 'بدون ساعت' : `ساعت ${toFa(tc)}`;
  }
  if (game === 'hokm') {
    const m = Number(options.mode || 4);
    const t = Number(options.target || 7);
    const modeLbl = m === 4 ? '۴ نفره تیمی' : m === 2 ? '۲ نفره درفت' : '۳ نفره';
    return `${modeLbl} · تا ${toFa(t)}`;
  }
  if (game === 'xo') {
    const m = options.mode === 'infinite' ? 'بی‌نهایت' : 'کلاسیک';
    const n = Number(options.need || 2);
    return `${m} · تا ${toFa(n)} برد`;
  }
  if (game === 'connect4') {
    const n = Number(options.need || 2);
    return n === 1 ? 'تک‌دست' : `تا ${toFa(n)} برد`;
  }
  if (game === 'billiards') {
    const mp = String(options.map || 'shinigami');
    return `۸-بال · ${MAP_TITLES_FA[mp] || mp}`;
  }
  if (game === 'ludo') {
    const m = Number(options.mode || 4);
    const mp = String(options.map || 'classic');
    return `${toFa(m)} نفره · ${MAP_TITLES_FA[mp] || mp}`;
  }
  if (game === 'snakes') {
    const m = Number(options.mode || 2);
    const mp = String(options.map || 'checker');
    return `${toFa(m)} نفره · ${MAP_TITLES_FA[mp] || mp}`;
  }
  return '';
}

export const GAME_TITLES: Record<GameKey, string> = {
  chess: 'شطرنج',
  hokm: 'حکم',
  connect4: 'چهار در ردیف',
  xo: 'دوز',
  billiards: 'بیلیارد',
  ludo: 'منچ',
  snakes: 'مار و پله',
};

export const EMOTES: { key: string; label: string }[] = [
  { key: 'gg', label: 'خوب بازی کردی' },
  { key: 'nice', label: 'عالی' },
  { key: 'fire', label: 'آتیشی' },
  { key: 'think', label: 'فکر کنم' },
  { key: 'wow', label: 'عجب حرکتی' },
  { key: 'laugh', label: 'خنده' },
  { key: 'oops', label: 'ای وای' },
];

export function timeAgoFa(epochSec: number): string {
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - epochSec));
  if (diff < 60) return 'همین الان';
  if (diff < 3600) return `${toFa(Math.floor(diff / 60))} دقیقه پیش`;
  if (diff < 86400) return `${toFa(Math.floor(diff / 3600))} ساعت پیش`;
  return `${toFa(Math.floor(diff / 86400))} روز پیش`;
}

import { useEffect, useRef, useState } from 'preact/hooks';
import type { RoomSnapshot, UserInfo } from '../types';
import { EMOTES, GAME_TITLES, formatOptionsLabel, toFa } from '../lib/format';
import { IconBack, IconLMonogram, IconSound } from './Icons';
import { GothicCorners } from './GothicAtmosphere';
import { EmoteIcon, UiIcon } from './GothicUiIcons';

interface GameHeaderProps {
  room: RoomSnapshot;
  soundOn: boolean;
  onToggleSound: () => void;
  onLeave: () => void;
  extraActions?: preact.ComponentChildren;
}

export function GameHeader({
  room,
  soundOn,
  onToggleSound,
  onLeave,
  extraActions,
}: GameHeaderProps) {
  return (
    <header class="stage-header">
      <div class="stage-title">
        <button class="icon-btn" onClick={onLeave} title="بازگشت" aria-label="بازگشت">
          <IconBack />
        </button>
        <div style={{ minWidth: 0 }}>
          <b>{GAME_TITLES[room.game]}</b>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
            <span>{formatOptionsLabel(room.game, room.options)}</span>
            {room.spectator && <span class="badge-pill">تماشاگر</span>}
            {room.spectators > 0 && !room.spectator && (
              <span class="badge-pill"><UiIcon name="eye" size={13} /> {toFa(room.spectators)}</span>
            )}
          </div>
        </div>
      </div>
      <div class="topbar-actions">
        {extraActions}
        <button class="icon-btn" onClick={onToggleSound} title={soundOn ? 'قطع صدا' : 'وصل صدا'} aria-label="صدا">
          <IconSound on={soundOn} />
        </button>
        <span class="l-emblem-btn" aria-hidden="true">
          <IconLMonogram size={24} />
        </span>
      </div>
    </header>
  );
}

export function TurnTimerBar({ room }: { room: RoomSnapshot }) {
  const fillRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = fillRef.current;
    if (!el || room.status !== 'playing' || room.turn_ms == null || !room.turn_total_ms) {
      return;
    }
    const startAt = room._receivedAt || performance.now();
    const initial = room.turn_ms;
    const total = room.turn_total_ms;
    let raf = 0;
    const tick = () => {
      const rem = Math.max(0, initial - (performance.now() - startAt));
      const pct = Math.max(0, Math.min(1, rem / total));
      el.style.transform = `scaleX(${pct})`;
      el.classList.toggle('low', pct < 0.28);
      if (rem > 0) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [room.version, room.turn_ms, room.turn_total_ms, room.status, room._receivedAt]);

  if (room.status !== 'playing' || room.turn_ms == null || !room.turn_total_ms) {
    return null;
  }

  const initPct = Math.max(0, Math.min(1, room.turn_ms / room.turn_total_ms));
  return (
    <div class="turn-bar-track">
      <div
        ref={fillRef}
        class={`turn-bar-fill${initPct < 0.28 ? ' low' : ''}`}
        style={{ transform: `scaleX(${initPct})` }}
      />
    </div>
  );
}

export function EmoteBar({ onEmote, disabled }: { onEmote: (k: string) => void; disabled?: boolean }) {
  return (
    <div class="emote-bar" role="group" aria-label="واکنش‌های سریع">
      {EMOTES.map((e) => (
        <button
          key={e.key}
          class="emote-btn"
          title={e.label}
          aria-label={e.label}
          disabled={disabled}
          onClick={() => onEmote(e.key)}
        >
          <EmoteIcon emote={e.key} size={18} />
        </button>
      ))}
    </div>
  );
}

interface ResultOverlayProps {
  room: RoomSnapshot;
  user: UserInfo;
  onRematch: () => void;
  onLeave: () => void;
}

export function ResultOverlay({ room, user, onRematch, onLeave }: ResultOverlayProps) {
  const [dismissed, setDismissed] = useState(false);
  const primaryRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setDismissed(false);
  }, [room.status, room.version]);

  useEffect(() => {
    if (room.status === 'finished' && room.result && !dismissed) {
      requestAnimationFrame(() => primaryRef.current?.focus());
    }
  }, [room.status, room.result, dismissed]);

  if (room.status !== 'finished' || !room.result || dismissed) return null;

  const res = room.result;
  const mySeat = room.you_seat;
  const iWon = mySeat !== null && !res.draw && res.winners.includes(mySeat);
  const iLost = mySeat !== null && !res.draw && !res.winners.includes(mySeat);
  const delta = room.rating_deltas[String(user.id)];

  const humans = room.seats.filter((s) => s && !s.bot).length;
  const anyOpponentLeft = room.seats.some((s) => s && !s.bot && s.user_id !== user.id && s.left);
  const voted = room.rematch_votes.includes(user.id);
  const votesCount = room.rematch_votes.length;

  return (
    <div class="result-overlay" role="dialog" aria-modal="true" onClick={() => setDismissed(true)}>
      <div class="result-card" onClick={(e) => e.stopPropagation()}>
        <GothicCorners variant={iWon ? 'gold' : 'crimson'} size={24} />
        <div class="result-trophy">
          <UiIcon name={res.draw ? 'scales' : iWon ? 'crown' : iLost ? 'feather' : 'finishFlag'} size={42} />
        </div>
        <h2 style={{ margin: '0 0 6px', fontSize: 21, color: 'var(--parchment)' }}>
          {res.draw ? 'بازی مساوی شد' : iWon ? 'پیروزی قاطع!' : iLost ? 'این نبرد را واگذار کردی' : 'پایان بازی'}
        </h2>
        <p style={{ margin: 0, color: 'var(--text-dim)', fontSize: 13.5 }}>{res.summary}</p>

        {delta && (
          <div>
            <span
              class={`result-delta num ${
                delta.delta > 0 ? 'pos' : delta.delta < 0 ? 'neg' : 'zero'
              }`}
            >
              امتیاز {toFa(delta.after)}{' '}
              {delta.delta !== 0 && (
                <span class="num-ltr">
                  ({delta.delta > 0 ? '+' : '−'}
                  {toFa(Math.abs(delta.delta))})
                </span>
              )}
            </span>
          </div>
        )}

        <div class="play-actions" style={{ marginTop: 18 }}>
          {!room.spectator && (
            <button
              ref={primaryRef}
              class="btn btn-primary btn-block"
              onClick={onRematch}
              disabled={voted || anyOpponentLeft}
            >
              {anyOpponentLeft
                ? 'حریف اتاق را ترک کرد'
                : voted
                  ? `منتظر حریف (${toFa(votesCount)}/${toFa(humans)})...`
                  : humans > 1 && votesCount > 0
                    ? `قبول بازی مجدد (${toFa(votesCount)}/${toFa(humans)})`
                    : <><UiIcon name="refresh" size={15} /> یک دست دیگه</>}
            </button>
          )}
          <div class="play-actions-row">
            <button class="btn btn-ghost" onClick={() => setDismissed(true)}>
              مشاهده صفحه
            </button>
            <button class="btn btn-ghost" onClick={onLeave}>
              بازگشت به سالن
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Inline fallback bar shown when ResultOverlay is dismissed so Rematch is never unreachable. */
export function FinishedActionsBar({
  room,
  user,
  onRematch,
  onLeave,
}: {
  room: RoomSnapshot;
  user: UserInfo;
  onRematch: () => void;
  onLeave: () => void;
}) {
  if (room.status !== 'finished') return null;
  const anyOpponentLeft = room.seats.some((s) => s && !s.bot && s.user_id !== user.id && s.left);
  const voted = room.rematch_votes.includes(user.id);
  const humans = room.seats.filter((s) => s && !s.bot).length;
  const votesCount = room.rematch_votes.length;
  return (
    <div class="controls-row">
      {!room.spectator && (
        <button
          class="btn btn-primary btn-sm"
          onClick={onRematch}
          disabled={voted || anyOpponentLeft}
        >
          {anyOpponentLeft
            ? 'حریف خارج شد'
            : voted
              ? `منتظر حریف (${toFa(votesCount)}/${toFa(humans)})...`
              : <><UiIcon name="refresh" size={14} /> بازی مجدد</>}
        </button>
      )}
      <button class="btn btn-ghost btn-sm" onClick={onLeave}>
        بازگشت به سالن
      </button>
    </div>
  );
}

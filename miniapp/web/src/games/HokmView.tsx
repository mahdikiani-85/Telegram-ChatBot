import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { ChatMessage, EmoteEvent, HokmState, RoomSnapshot, UserInfo } from '../types';
import { toFa } from '../lib/format';
import { EmoteIcon, UiIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar, FinishedActionsBar, GameHeader, ResultOverlay, TurnTimerBar } from '../components/GameHeader';
import { DesktopChatBox, MobileChatButton, MobileChatDrawer } from '../components/ChatPanel';
import { GothicCorners } from '../components/GothicAtmosphere';
import { HokmCompassMedallion } from '../components/GothicTokens';
import { IconFlag } from '../components/Icons';
import { CardBack, PlayingCard, SUIT_INFO, SuitIcon, type SuitCode } from './PlayingCard';

const HOKM_RANKS = '23456789TJQKA';

type Pos = 'bottom' | 'right' | 'top' | 'left';

function seatPosition(seat: number, mySeat: number, mode: 2 | 3 | 4): Pos {
  const rel = (seat - mySeat + mode) % mode;
  if (mode === 2) return rel === 0 ? 'bottom' : 'top';
  if (mode === 3) return rel === 0 ? 'bottom' : rel === 1 ? 'right' : 'left';
  return (['bottom', 'right', 'top', 'left'] as Pos[])[rel];
}

function OpponentMiniFan({ count, pos }: { count: number; pos: Pos }) {
  if (count <= 0 || pos === 'bottom') return null;
  const shown = Math.min(5, count);
  return (
    <div class={`opp-fan pos-${pos}`} aria-hidden="true">
      {Array.from({ length: shown }).map((_, i) => {
        const mid = (shown - 1) / 2;
        const angle = (i - mid) * 7;
        return (
          <div key={i} class="opp-fan-card" style={{ transform: `rotate(${angle}deg)` }}>
            <CardBack size="xs" />
          </div>
        );
      })}
    </div>
  );
}

/** Visual pile of won tricks (each trick = stacked mini 4-card bundle) */
function TeamTrickPile({
  count,
  label,
  slotClass,
}: {
  count: number;
  label?: string;
  slotClass: string;
}) {
  if (count <= 0) return null;
  const visible = Math.min(9, count);
  return (
    <div class={`trick-pile ${slotClass}`} title={label || `${toFa(count)} دست`}>
      <div class="trick-pile-cards">
        {Array.from({ length: visible }).map((_, i) => {
          const rot = i % 2 === 0 ? -7 : 7;
          return (
            <div
              key={i}
              class="trick-pack"
              style={{
                '--pack-rot': `${rot}deg`,
                zIndex: i + 1,
              } as any}
            >
              <span class="trick-pack-edge" />
              <CardBack size="xs" />
            </div>
          );
        })}
      </div>
      <span class="trick-pile-badge num">{toFa(count)} دست</span>
    </div>
  );
}

interface HokmViewProps {
  room: RoomSnapshot;
  user: UserInfo;
  soundOn: boolean;
  onToggleSound: () => void;
  onAct: (action: Record<string, unknown>) => void;
  onForfeit: () => void;
  onRematch: () => void;
  onLeave: () => void;
  onEmote: (e: string) => void;
  lastEmote: EmoteEvent | null;
  chatMessages: ChatMessage[];
  onSendChat: (text: string) => void;
  unreadChat: number;
  chatOpen: boolean;
  onOpenChat: () => void;
  onCloseChat: () => void;
  chatPreview: ChatMessage | null;
}

export function HokmView({
  room,
  user,
  soundOn,
  onToggleSound,
  onAct,
  onForfeit,
  onRematch,
  onLeave,
  onEmote,
  lastEmote,
  chatMessages,
  onSendChat,
  unreadChat,
  chatOpen,
  onOpenChat,
  onCloseChat,
  chatPreview,
}: HokmViewProps) {
  const state = room.state as HokmState;
  const [selectedCard, setSelectedCard] = useState<string | null>(null);
  const [showLastTrick, setShowLastTrick] = useState(false);
  const [draggingCard, setDraggingCard] = useState<{
    code: string;
    initX: number;
    initY: number;
    isTouch: boolean;
  } | null>(null);
  const [vw, setVw] = useState(() => (typeof window !== 'undefined' ? window.innerWidth : 390));
  const [handAvailW, setHandAvailW] = useState<number>(0);

  // Ceremony step-by-step animation state
  const [ceremonyIdx, setCeremonyIdx] = useState(0);
  // Dealing animation state
  const [dealing, setDealing] = useState(false);
  const [dealKey, setDealKey] = useState(0);
  // Trick collection (4 cards stack & fly to winning team)
  const [collecting, setCollecting] = useState(false);

  const feltRef = useRef<HTMLDivElement>(null);
  const handWrapRef = useRef<HTMLDivElement>(null);
  const dropZoneRef = useRef<HTMLDivElement>(null);
  const ghostRef = useRef<HTMLDivElement>(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);
  const dealTimersRef = useRef<number[]>([]);

  const prevTrickLen = useRef(0);
  const prevPhase = useRef(state.phase);
  const prevHandLen = useRef(state.hand.length);

  const anchorSeat = room.you_seat ?? 0;
  const isMyTurn = room.you_seat !== null && state.turn === room.you_seat && room.status === 'playing';
  const legalSet = useMemo(() => new Set(state.legal || []), [state.legal]);

  useEffect(() => {
    const onResize = () => setVw(window.innerWidth);
    const onBlur = () => {
      dragCleanupRef.current?.();
      dragCleanupRef.current = null;
      setDraggingCard(null);
    };
    window.addEventListener('resize', onResize);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('resize', onResize);
      window.removeEventListener('blur', onBlur);
    };
  }, []);

  // Measure actual hand container width via ResizeObserver so 13/17-card fans never clip
  useEffect(() => {
    const el = handWrapRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const update = () => {
      const w = el.clientWidth;
      if (w > 0) setHandAvailW(w);
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [room.spectator]);

  useEffect(() => {
    setSelectedCard(null);
    dragCleanupRef.current?.();
    dragCleanupRef.current = null;
    setDraggingCard(null);
  }, [room.version]);

  // Reset "last trick" modal whenever a new hand or room begins
  useEffect(() => {
    setShowLastTrick(false);
  }, [state.hand_no, room.id]);

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.();
      for (const tid of dealTimersRef.current) clearTimeout(tid);
      dealTimersRef.current = [];
    };
  }, []);

  // Ceremony: animate dealing cards one-by-one in front of each seat until the Ace appears!
  const ceremonySeq = useMemo(() => {
    const all = state.ceremony || [];
    if (all.length <= 12) return all;
    // Keep the final 12 cards leading up to the Ace so the full deal animates briskly
    return all.slice(all.length - 12);
  }, [state.ceremony]);

  useEffect(() => {
    if (state.phase !== 'ceremony' || ceremonySeq.length === 0) {
      setCeremonyIdx(0);
      return;
    }
    setCeremonyIdx(1);
    sound.play('card');
    const stepMs = Math.min(260, Math.max(130, Math.floor(2100 / Math.max(1, ceremonySeq.length))));
    let i = 1;
    const timer = window.setInterval(() => {
      i += 1;
      if (i > ceremonySeq.length) {
        clearInterval(timer);
        return;
      }
      setCeremonyIdx(i);
      if (i === ceremonySeq.length) {
        sound.play('pop');
        haptic('move');
      } else {
        sound.play('card');
      }
    }, stepMs);
    return () => clearInterval(timer);
  }, [state.phase, state.hand_no, ceremonySeq.length]);

  const ceremonyShown = useMemo(() => {
    if (state.phase !== 'ceremony') return {};
    const map: Record<number, { card: string; step: number }> = {};
    const count = Math.min(ceremonyIdx, ceremonySeq.length);
    for (let i = 0; i < count; i++) {
      const item = ceremonySeq[i];
      map[item.seat] = { card: item.card, step: i };
    }
    return map;
  }, [state.phase, ceremonyIdx, ceremonySeq]);

  const ceremonyDone = state.phase === 'ceremony' && ceremonyIdx >= ceremonySeq.length && ceremonySeq.length > 0;

  // Dealing animation when hand grows (0->5 or 5->13/17) — ref-tracked timer so rapid phase/play changes never leave `dealing` stuck true
  useEffect(() => {
    if (state.phase === 'ceremony' || state.phase === 'over') {
      for (const tid of dealTimersRef.current) clearTimeout(tid);
      dealTimersRef.current = [];
      setDealing(false);
      prevHandLen.current = state.hand.length;
      return;
    }
    if (state.hand.length > prevHandLen.current && (state.phase === 'trump' || state.phase === 'play' || state.phase === 'draft')) {
      for (const tid of dealTimersRef.current) clearTimeout(tid);
      dealTimersRef.current = [];
      setDealing(true);
      setDealKey((k) => k + 1);
      sound.play('card');
      const t1 = window.setTimeout(() => sound.play('card'), 120);
      const t2 = window.setTimeout(() => sound.play('card'), 240);
      const done = window.setTimeout(() => {
        setDealing(false);
        dealTimersRef.current = [];
      }, 760);
      dealTimersRef.current = [t1, t2, done];
    }
    prevHandLen.current = state.hand.length;
  }, [state.hand.length, state.phase]);

  // Trick sound + ruff/kot trauma feel + delayed 4-card stack & fly collection animation during trick_end
  useEffect(() => {
    if (state.trick.length > prevTrickLen.current) {
      const latestCard = state.trick[state.trick.length - 1]?.card;
      const isRuffPlay =
        Boolean(state.trump && state.led_suit && state.led_suit !== state.trump && latestCard && latestCard[1] === state.trump);
      if (isRuffPlay) {
        sound.play('ruff');
        haptic('heavy');
        triggerBoardShake(feltRef.current, 'medium');
      } else {
        sound.play('card');
        haptic('tap');
      }
    }
    if (state.phase === 'hand_end' && prevPhase.current !== 'hand_end' && (state.last_hand?.kot || state.last_hand?.hakem_kot)) {
      triggerBoardShake(feltRef.current, 'large');
      sound.play('check');
      haptic('heavy');
    }
    if (state.phase === 'trick_end' && prevPhase.current !== 'trick_end') {
      setCollecting(false);
      if (state.trick_winner === room.you_seat) {
        sound.play('pop');
        haptic('move');
      }
      const t = window.setTimeout(() => {
        setCollecting(true);
        sound.play('card');
      }, 540);
      prevTrickLen.current = state.trick.length;
      prevPhase.current = state.phase;
      return () => clearTimeout(t);
    }
    if (state.phase !== 'trick_end') {
      setCollecting(false);
    }
    if (state.phase === 'trump' && prevPhase.current !== 'trump' && isMyTurn) {
      sound.play('turn');
    }
    prevTrickLen.current = state.trick.length;
    prevPhase.current = state.phase;
  }, [state.trick.length, state.phase, state.trick_winner, room.you_seat, isMyTurn]);

  const playCardNow = (card: string) => {
    setSelectedCard(null);
    setDraggingCard(null);
    sound.play('card');
    haptic('move');
    onAct({ type: 'play', card });
  };

  const isOverDropZone = (clientX: number, clientY: number, startY: number): boolean => {
    if (startY - clientY > 64) return true;
    const felt = feltRef.current;
    if (!felt) return false;
    const r = felt.getBoundingClientRect();
    // Require pointer well inside the felt (not the bottom rim overlapped by a raised selected card)
    return clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom - 14;
  };

  const positionGhost = (clientX: number, clientY: number, vx: number, isTouch: boolean) => {
    const el = ghostRef.current;
    if (!el) return;
    const tilt = Math.max(-16, Math.min(16, vx * 0.55));
    const liftY = isTouch ? 92 : 64;
    el.style.transform = `translate3d(${clientX - 42}px, ${clientY - liftY}px, 0) rotate(${tilt}deg) scale(1.12)`;
  };

  const handleCardPointerDown = (e: PointerEvent, card: string) => {
    if (!isMyTurn || state.phase !== 'play') return;
    // Ignore secondary finger while a drag is already active (prevents orphaned ghost)
    if (dragCleanupRef.current) return;
    if (!legalSet.has(card)) {
      sound.play('error');
      haptic('error');
      return;
    }
    e.preventDefault();

    const pointerId = e.pointerId;
    const pointerType = e.pointerType;
    const startX = e.clientX;
    const startY = e.clientY;
    let lastX = startX;
    let active = false;
    let overTable = false;

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const dist = Math.hypot(ev.clientX - startX, ev.clientY - startY);
      if (!active && dist > 8) {
        active = true;
        setDraggingCard({
          code: card,
          initX: ev.clientX,
          initY: ev.clientY,
          isTouch: pointerType === 'touch',
        });
        haptic('select');
      }
      if (active) {
        const vx = ev.clientX - lastX;
        lastX = ev.clientX;
        positionGhost(ev.clientX, ev.clientY, vx, pointerType === 'touch');
        const over = isOverDropZone(ev.clientX, ev.clientY, startY);
        if (over !== overTable) {
          overTable = over;
          dropZoneRef.current?.classList.toggle('hot', over);
          if (over) haptic('select');
        }
      }
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
      dropZoneRef.current?.classList.remove('hot');
      if (dragCleanupRef.current === cleanup) {
        dragCleanupRef.current = null;
      }
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
      if (active) {
        const drop = isOverDropZone(ev.clientX, ev.clientY, startY);
        setDraggingCard(null);
        if (drop) {
          playCardNow(card);
        }
        return;
      }
      const isTouch = pointerType === 'touch';
      if (isTouch && state.hand.length > 6 && selectedCard !== card) {
        setSelectedCard(card);
        haptic('select');
        return;
      }
      playCardNow(card);
    };

    const onCancel = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
      setDraggingCard(null);
    };

    dragCleanupRef.current = cleanup;
    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
  };

  const overlapPx = useMemo(() => {
    const n = state.hand.length;
    if (n <= 1) return 0;
    // Match CSS @media (min-width: 900px) where .pcard.sz-md is 86px vs 70px on mobile
    const isDesktop = vw >= 900;
    const cardW = isDesktop ? 86 : 70;
    const availW = handAvailW > 120
      ? handAvailW - 14
      : isDesktop
        ? Math.min(vw - 360, 740)
        : Math.min(vw - 24, 740);
    const naturalW = n * cardW;
    if (naturalW <= availW) return -6;
    const needed = Math.ceil((naturalW - availW) / (n - 1));
    // Allow tighter fan overlap (down to 13px visible edge) so 17-card 3P hands fit 360px screens
    return -Math.min(cardW - 13, Math.max(10, needed));
  }, [state.hand.length, vw, handAvailW]);

  const myTeamIdx = useMemo(() => {
    if (room.you_seat === null) return 0;
    const idx = state.teams.findIndex((t) => t.includes(room.you_seat!));
    return idx >= 0 ? idx : 0;
  }, [state.teams, room.you_seat]);

  const oppTeamIdx = state.teams.length === 2 ? 1 - myTeamIdx : -1;

  const scoreText = useMemo(() => {
    if (state.mode === 4) {
      return {
        label: room.spectator ? 'تیم الف · تیم ب' : 'تیم شما · حریف',
        match: `${toFa(state.scores[myTeamIdx] || 0)} - ${toFa(state.scores[oppTeamIdx] || 0)}`,
        tricks: `${toFa(state.team_tricks[myTeamIdx] || 0)} - ${toFa(state.team_tricks[oppTeamIdx] || 0)}`,
      };
    }
    if (state.mode === 2) {
      return {
        label: room.spectator
          ? `${room.seats[0]?.name || 'بازیکن ۱'} · ${room.seats[1]?.name || 'بازیکن ۲'}`
          : 'شما · حریف',
        match: `${toFa(state.scores[myTeamIdx] || 0)} - ${toFa(state.scores[oppTeamIdx] || 0)}`,
        tricks: `${toFa(state.team_tricks[myTeamIdx] || 0)} - ${toFa(state.team_tricks[oppTeamIdx] || 0)}`,
      };
    }
    return {
      label: 'امتیازها',
      match: state.scores.map((s) => toFa(s)).join(' · '),
      tricks: state.tricks.map((t) => toFa(t)).join(' · '),
    };
  }, [state.mode, state.scores, state.team_tricks, state.tricks, myTeamIdx, oppTeamIdx, room.spectator, room.seats]);

  const trumpMeta = state.trump ? SUIT_INFO[state.trump as SuitCode] : null;
  const ledMeta = state.led_suit ? SUIT_INFO[state.led_suit as SuitCode] : null;

  const ruffSeat = useMemo(() => {
    if (!state.trump || !state.led_suit || state.led_suit === state.trump) return null;
    let best: { seat: number; rankIdx: number } | null = null;
    for (const t of state.trick || []) {
      if (t.card[1] === state.trump) {
        const rIdx = HOKM_RANKS.indexOf(t.card[0]);
        if (!best || rIdx > best.rankIdx) {
          best = { seat: t.seat, rankIdx: rIdx };
        }
      }
    }
    return best ? best.seat : null;
  }, [state.trick, state.trump, state.led_suit]);

  // Where should the 4-card stack fly when collected? Toward the winning team's pile!
  const collectTarget = useMemo(() => {
    if (state.phase !== 'trick_end' || state.trick_winner === null) return null;
    if (state.mode === 4) {
      const winnerTeam = state.teams.findIndex((t) => t.includes(state.trick_winner!));
      return winnerTeam === myTeamIdx ? 'pile-us' : 'pile-them';
    }
    if (state.mode === 2) {
      return state.trick_winner === anchorSeat ? 'pile-us' : 'pile-top';
    }
    const pos = seatPosition(state.trick_winner, anchorSeat, 3);
    return pos === 'bottom' ? 'pile-us' : pos === 'right' ? 'pile-them' : 'pile-left';
  }, [state.phase, state.trick_winner, state.mode, state.teams, myTeamIdx, anchorSeat]);

  const winnerTeamName = useMemo(() => {
    if (state.trick_winner === null) return '';
    if (state.mode === 4) {
      const wt = state.teams.findIndex((t) => t.includes(state.trick_winner!));
      if (room.spectator) return wt === 0 ? 'تیم الف' : 'تیم ب';
      return wt === myTeamIdx ? 'تیم شما' : 'تیم حریف';
    }
    return room.seats[state.trick_winner]?.name || '';
  }, [state.trick_winner, state.mode, state.teams, myTeamIdx, room.seats, room.spectator]);

  return (
    <div class="stage">
      <GameHeader
        room={room}
        soundOn={soundOn}
        onToggleSound={onToggleSound}
        onLeave={onLeave}
        extraActions={
          <>
            <MobileChatButton unread={unreadChat} onClick={onOpenChat} />
            {state.last_trick && (
              <button
                class="btn btn-ghost btn-sm hokm-last-btn"
                onClick={() => setShowLastTrick((v) => !v)}
                title="مشاهده دست قبلی"
              >
                🃏 <span class="hokm-btn-lbl">دست قبلی</span>
              </button>
            )}
            {!room.spectator && room.status === 'playing' && (
              <button class="btn btn-danger btn-sm" onClick={onForfeit} title="انصراف از بازی">
                <IconFlag /> <span class="hokm-btn-lbl">انصراف</span>
              </button>
            )}
          </>
        }
      />
      <TurnTimerBar room={room} />

      <div class="hokm-layout">
        <div class="hokm-stage">
          <div class="hokm-hud">
            <div>
              <span style={{ color: 'var(--text-dim)', fontSize: 11 }}>
                {scoreText.label} · هدف {toFa(state.target)}
              </span>
              <div class="num" style={{ fontWeight: 800, fontSize: 13.5, whiteSpace: 'nowrap' }}>
                امتیاز: {scoreText.match}{' '}
                <span style={{ color: 'var(--text-dim)', fontWeight: 600 }}>
                  | دست: {scoreText.tricks}
                </span>
              </div>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              {ledMeta && state.phase === 'play' && (
                <span class="hokm-led-chip" title="خال زمینه">
                  <span>زمینه:</span>
                  <SuitIcon suit={state.led_suit as SuitCode} size={13} />
                </span>
              )}
              {trumpMeta ? (
                <span class="hokm-trump-chip">
                  <span>حکم:</span>
                  <SuitIcon suit={state.trump as SuitCode} size={15} />
                  <span>{trumpMeta.fa}</span>
                </span>
              ) : (
                <span class="badge-pill">دست {toFa(state.hand_no)}</span>
              )}
            </div>
          </div>

          {/* Crimson Velvet Death Note Ruled Table (Reference #7) */}
          <div ref={feltRef} class={`hokm-felt${draggingCard ? ' drag-active' : ''}`}>
            <GothicCorners variant="iron" size={32} />
            <HokmCompassMedallion
              trump={state.trump as SuitCode | null}
              red={trumpMeta?.red}
            />

            <div ref={dropZoneRef} class={`hokm-dropzone${draggingCard ? ' visible' : ''}`}>
              <span>کارت را اینجا رها کن</span>
            </div>

            {isMyTurn && state.phase === 'play' && state.trick.length === 0 && !draggingCard && !dealing && (
              <div class="hokm-lead-hint">نوبت شماست · کارت را به وسط بکشید یا لمس کنید</div>
            )}

            {/* Visual Won-Trick Piles next to each team's player */}
            {state.mode === 4 && (
              <>
                <TeamTrickPile
                  count={state.team_tricks[myTeamIdx] || 0}
                  label={room.spectator ? 'دست‌های تیم الف' : 'دست‌های تیم شما'}
                  slotClass="slot-us"
                />
                <TeamTrickPile
                  count={state.team_tricks[oppTeamIdx] || 0}
                  label={room.spectator ? 'دست‌های تیم ب' : 'دست‌های تیم حریف'}
                  slotClass="slot-them"
                />
              </>
            )}
            {state.mode === 2 && (
              <>
                <TeamTrickPile
                  count={state.team_tricks[myTeamIdx] || 0}
                  label={room.spectator ? `دست‌های ${room.seats[0]?.name || 'بازیکن ۱'}` : 'دست‌های شما'}
                  slotClass="slot-us"
                />
                <TeamTrickPile
                  count={state.team_tricks[oppTeamIdx] || 0}
                  label={room.spectator ? `دست‌های ${room.seats[1]?.name || 'بازیکن ۲'}` : 'دست‌های حریف'}
                  slotClass="slot-top"
                />
              </>
            )}
            {state.mode === 3 &&
              room.seats.map((s, idx) => {
                if (!s) return null;
                const pos = seatPosition(idx, anchorSeat, 3);
                const slot = pos === 'bottom' ? 'slot-us' : pos === 'right' ? 'slot-them' : 'slot-left';
                return (
                  <TeamTrickPile
                    key={`pile-${idx}`}
                    count={state.tricks[idx] || 0}
                    label={`دست‌های ${s.name}`}
                    slotClass={slot}
                  />
                );
              })}

            {/* Dealing burst animation from center deck to all seats */}
            {dealing && (
              <div key={`deal-${dealKey}`} class="deal-burst-layer" aria-hidden="true">
                <div class="center-deck-stack">
                  <CardBack size="xs" />
                  <CardBack size="xs" />
                </div>
                {room.seats.map((s, idx) => {
                  if (!s) return null;
                  const pos = seatPosition(idx, anchorSeat, state.mode);
                  return (
                    <div
                      key={idx}
                      class={`deal-fly to-${pos}`}
                      style={{ animationDelay: `${idx * 65}ms` }}
                    >
                      <CardBack size="xs" />
                    </div>
                  );
                })}
              </div>
            )}

            {/* Live On-Table Ceremony Animation: cards dealt one-by-one in front of each seat */}
            {state.phase === 'ceremony' && (
              <div class="ceremony-layer">
                <div class="ceremony-banner">
                  <UiIcon name="crown" size={16} />{' '}
                  {ceremonyDone && state.hakem !== null
                    ? `${room.seats[state.hakem]?.name} حاکم شد!`
                    : 'تعیین حاکم · اولین آس حاکم است...'}
                </div>

                <div class="center-deck-stack" aria-hidden="true">
                  <CardBack size="xs" />
                  <CardBack size="xs" />
                  <CardBack size="xs" />
                </div>

                {Object.entries(ceremonyShown).map(([seatStr, info]) => {
                  const sIdx = Number(seatStr);
                  const pos = seatPosition(sIdx, anchorSeat, state.mode);
                  const isAceWinner = ceremonyDone && state.hakem === sIdx;
                  return (
                    <div
                      key={`${sIdx}-${info.step}`}
                      class={`ceremony-card to-${pos}${isAceWinner ? ' ace-winner' : ''}`}
                    >
                      <PlayingCard code={info.card} size="sm" />
                      {isAceWinner && <span class="ceremony-crown-tag"><UiIcon name="crown" size={13} /> حاکم</span>}
                    </div>
                  );
                })}
              </div>
            )}

            {/* Seats + Mini Opponent Card Fans (no per-player trick counts in 4p!) */}
            {room.seats.map((seatInfo, idx) => {
              if (!seatInfo) return null;
              const pos = seatPosition(idx, anchorSeat, state.mode);
              const isTurn = state.turn === idx && room.status === 'playing';
              const isHakem =
                state.hakem === idx && (state.phase !== 'ceremony' || ceremonyDone);
              const isPartner = state.mode === 4 && room.you_seat !== null && idx === (room.you_seat + 2) % 4;
              const showEmote = lastEmote && lastEmote.room_id === room.id && lastEmote.seat === idx;
              const isTrickWinner = state.phase === 'trick_end' && state.trick_winner === idx;

              return (
                <div key={idx} class={`hokm-seat pos-${pos}`}>
                  {showEmote && (
                    <div
                      key={lastEmote.id}
                      class={`hokm-emote-anchor${pos === 'top' ? ' below' : ''}`}
                    >
                      <div class="emote-pop"><EmoteIcon emote={lastEmote.emote} size={20} /></div>
                    </div>
                  )}
                  {pos === 'top' && <OpponentMiniFan count={state.hand_counts[idx] || 0} pos={pos} />}
                  <div
                    class={`hokm-seat-pill${isTurn ? ' turn' : ''}${isTrickWinner ? ' won-trick' : ''}`}
                  >
                    <div class="hokm-seat-name">
                      {isHakem && <span title="حاکم"><UiIcon name="crown" size={13} /></span>}
                      <span>{seatInfo.name}</span>
                    </div>
                    <div class="hokm-seat-sub num">
                      {isPartner ? 'هم‌تیمی · ' : ''}
                      {toFa(state.hand_counts[idx] || 0)} کارت
                    </div>
                  </div>
                  {(pos === 'left' || pos === 'right') && (
                    <OpponentMiniFan count={state.hand_counts[idx] || 0} pos={pos} />
                  )}
                </div>
              );
            })}

            {/* Active Trick Cards — stack together & fly to winning team's pile on trick_end */}
            <div class={`hokm-trick${collecting && collectTarget ? ` collecting ${collectTarget}` : ''}`}>
              {(state.trick || []).map((t, i) => {
                const pos = seatPosition(t.seat, anchorSeat, state.mode);
                const isWin = state.phase === 'trick_end' && state.trick_winner === t.seat && !collecting;
                const isRuff = ruffSeat === t.seat && !collecting;
                return (
                  <div
                    key={`${t.seat}-${t.card}`}
                    class={`trick-card from-${pos}${isWin ? ' winner' : ''}${collecting ? ' stacked' : ''}`}
                    style={{ zIndex: 10 + i }}
                  >
                    <PlayingCard code={t.card} trump={state.trump} size="sm" />
                    {isRuff && <span class="ruff-badge"><UiIcon name="bolt" size={12} /> بُرید!</span>}
                  </div>
                );
              })}
            </div>

            {state.phase === 'trick_end' && state.trick_winner !== null && (
              <div class="trick-win-toast"><UiIcon name="trophy" size={15} /> دست برای {winnerTeamName}</div>
            )}

            {/* Trump Selection Overlay */}
            {state.phase === 'trump' && (
              <div class="felt-modal">
                <div class="felt-panel">
                  {isMyTurn ? (
                    <>
                      <div style={{ fontWeight: 800, fontSize: 16 }}><UiIcon name="crown" size={17} /> شما حاکم هستید!</div>
                      <div style={{ fontSize: 12.5, color: 'var(--text-dim)', marginTop: 4 }}>
                        با توجه به ۵ کارت دستتان، خال حکم را انتخاب کنید:
                      </div>
                      <div class="suit-grid">
                        {(['S', 'H', 'D', 'C'] as SuitCode[]).map((s) => {
                          const m = SUIT_INFO[s];
                          return (
                            <button
                              key={s}
                              class={`suit-btn${m.red ? ' red' : ''}`}
                              onClick={() => {
                                sound.play('pop');
                                haptic('move');
                                onAct({ type: 'trump', suit: s });
                              }}
                            >
                              <span class="suit-sym">
                                <SuitIcon suit={s} size={22} />
                              </span>
                              <span>{m.fa}</span>
                            </button>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <>
                      <div class="spinner" style={{ margin: '0 auto 10px' }} />
                      <div style={{ fontWeight: 700, fontSize: 14.5 }}>
                        {room.seats[state.hakem ?? 0]?.name} در حال انتخاب حکم است...
                      </div>
                    </>
                  )}
                </div>
              </div>
            )}

            {/* 2-Player Interactive Draft Overlay */}
            {state.phase === 'draft' && state.draft && (
              <div class="felt-modal">
                <div class="felt-panel">
                  <div style={{ fontSize: 12, color: 'var(--amber)', fontWeight: 700 }}>
                    درفت دو نفره · نوبت {toFa(state.draft.turn_no)} از {toFa(state.draft.of)}
                  </div>
                  {state.draft.drafter === room.you_seat && state.draft.offer ? (
                    <>
                      <div style={{ display: 'flex', justifyContent: 'center', margin: '12px 0' }}>
                        <PlayingCard code={state.draft.offer} trump={state.trump} size="lg" />
                      </div>
                      <div class="play-actions-row">
                        <button
                          class="btn btn-primary"
                          onClick={() => {
                            sound.play('card');
                            onAct({ type: 'draft', keep: true });
                          }}
                        >
                          <UiIcon name="check" size={14} /> نگه دار
                        </button>
                        <button
                          class="btn btn-ghost"
                          onClick={() => {
                            sound.play('card');
                            onAct({ type: 'draft', keep: false });
                          }}
                        >
                          ↻ رد کن و بعدی
                        </button>
                      </div>
                    </>
                  ) : (
                    <div style={{ padding: '14px 0' }}>
                      <div class="spinner" style={{ margin: '0 auto 10px' }} />
                      <div style={{ fontSize: 13.5, fontWeight: 700 }}>
                        {room.seats[state.draft.drafter]?.name} در حال انتخاب کارت است...
                      </div>
                      {state.draft.received && (
                        <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6 }}>
                          <span style={{ fontSize: 12, color: 'var(--emerald)' }}>آخرین کارت دریافتی شما:</span>
                          <PlayingCard code={state.draft.received} trump={state.trump} size="sm" />
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Hand End Summary Overlay */}
            {state.phase === 'hand_end' && state.last_hand && (
              <div class="felt-modal">
                <div class="felt-panel">
                  <div style={{ fontSize: 30, marginBottom: 4, display: 'flex', justifyContent: 'center', gap: 6 }}>
                    {state.last_hand.hakem_kot ? (
                      <>
                        <UiIcon name="crown" size={32} />
                        <UiIcon name="flame" size={32} />
                      </>
                    ) : state.last_hand.kot ? (
                      <UiIcon name="flame" size={34} />
                    ) : (
                      <UiIcon name="sparkle" size={32} />
                    )}
                  </div>
                  <div style={{ fontWeight: 800, fontSize: 17 }}>
                    {state.last_hand.draw
                      ? 'دست مساوی شد'
                      : state.last_hand.hakem_kot
                        ? 'حاکم‌کُت! (+۳ امتیاز)'
                        : state.last_hand.kot
                          ? 'کُت! (+۲ امتیاز)'
                          : `پایان دست (+${toFa(state.last_hand.points)} امتیاز)`}
                  </div>
                  {!state.last_hand.draw && state.last_hand.winners.length > 0 && (
                    <div style={{ fontSize: 12.5, color: 'var(--text-dim)', marginTop: 6 }}>
                      {state.last_hand.winners.map((w) => room.seats[w]?.name).join(' و ')} برنده این دست{' '}
                      {state.last_hand.winners.length > 1 ? 'شدند' : 'شد'}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Last Trick Peek Modal */}
            {showLastTrick && state.last_trick && (
              <div class="felt-modal" onClick={() => setShowLastTrick(false)}>
                <div class="felt-panel" onClick={(e) => e.stopPropagation()}>
                  <div style={{ fontWeight: 800, marginBottom: 10 }}>دست قبلی</div>
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                      gap: 10,
                      justifyItems: 'center',
                    }}
                  >
                    {state.last_trick.cards.map((c) => (
                      <div key={`${c.seat}-${c.card}`} style={{ textAlign: 'center' }}>
                        <div
                          style={{
                            fontSize: 11,
                            marginBottom: 4,
                            color: c.seat === state.last_trick!.winner ? 'var(--amber)' : 'var(--text-dim)',
                          }}
                        >
                          {c.seat === state.last_trick!.winner ? <><UiIcon name="trophy" size={12} /> </> : ''}{room.seats[c.seat]?.name}
                        </div>
                        <div style={{ display: 'inline-block' }}>
                          <PlayingCard code={c.card} trump={state.trump} size="sm" />
                        </div>
                      </div>
                    ))}
                  </div>
                  <button
                    class="btn btn-ghost btn-sm"
                    style={{ marginTop: 12 }}
                    onClick={() => setShowLastTrick(false)}
                  >
                    بستن
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Player's Curved Draggable Card Fan with Staggered Dealing Animation */}
          {!room.spectator && (
            <div ref={handWrapRef} class="hokm-hand-wrap">
              {state.hand.length > 0 ? (
                <div class="hokm-hand">
                  {state.hand.map((code, idx) => {
                    const canPlay = isMyTurn && state.phase === 'play' && legalSet.has(code);
                    const blocked = isMyTurn && state.phase === 'play' && !legalSet.has(code);
                    const isSel = selectedCard === code;
                    const isDragging = draggingCard?.code === code;
                    const mid = (state.hand.length - 1) / 2;
                    const norm = state.hand.length > 1 ? (idx - mid) / Math.max(1, mid) : 0;
                    const fanRot = norm * Math.min(9, state.hand.length * 0.65);
                    const fanDrop = Math.abs(norm) * Math.abs(norm) * 8;

                    return (
                      <div
                        key={code}
                        role="button"
                        tabIndex={canPlay ? 0 : -1}
                        class={`hand-card-btn${canPlay ? ' legal' : ''}${blocked ? ' illegal' : ''}${isSel ? ' selected' : ''}${isDragging ? ' dragging-src' : ''}${dealing ? ' deal-in' : ''}`}
                        style={{
                          '--overlap': `${overlapPx}px`,
                          '--fan-rot': `${fanRot.toFixed(2)}deg`,
                          '--fan-y': `${fanDrop.toFixed(1)}px`,
                          '--deal-i': idx,
                          zIndex: isSel ? 30 : idx + 1,
                        } as any}
                        onPointerDown={(e) => handleCardPointerDown(e, code)}
                        onKeyDown={(e) => {
                          if (canPlay && (e.key === 'Enter' || e.key === ' ')) {
                            e.preventDefault();
                            playCardNow(code);
                          }
                        }}
                        onDragStart={(e) => e.preventDefault()}
                      >
                        <PlayingCard code={code} trump={state.trump} size="md" />
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div style={{ fontSize: 13, color: 'var(--text-dim)' }}>در انتظار پخش کارت‌ها...</div>
              )}
            </div>
          )}

          {room.status === 'finished' && (
            <div style={{ padding: '4px 0' }}>
              <FinishedActionsBar room={room} user={user} onRematch={onRematch} onLeave={onLeave} />
            </div>
          )}

          {/* Mobile Emote Strip */}
          {!room.spectator && room.status === 'playing' && (
            <div class="hokm-mobile-emotes">
              <EmoteBar onEmote={onEmote} />
            </div>
          )}
        </div>

        {/* Desktop Side Panel: Persistent Chat + Emotes */}
        <aside class="hokm-desktop-side">
          {!room.spectator && room.status === 'playing' && (
            <div style={{ marginBottom: 4 }}>
              <EmoteBar onEmote={onEmote} />
            </div>
          )}
          <FinishedActionsBar room={room} user={user} onRematch={onRematch} onLeave={onLeave} />
          <DesktopChatBox
            messages={chatMessages}
            myUserId={user.id}
            onSend={onSendChat}
            alwaysVisible
          />
        </aside>
      </div>

      {/* Zero-lag GPU Dragging Card Ghost */}
      {draggingCard && (
        <div
          ref={ghostRef}
          class="card-drag-ghost"
          style={{
            transform: `translate3d(${draggingCard.initX - 42}px, ${
              draggingCard.initY - (draggingCard.isTouch ? 92 : 64)
            }px, 0) scale(1.12)`,
          }}
        >
          <PlayingCard code={draggingCard.code} trump={state.trump} size="lg" idPrefix="ghost-" />
        </div>
      )}

      {/* Mobile Chat Drawer & Incoming Preview Toast */}
      <MobileChatDrawer
        open={chatOpen}
        onClose={onCloseChat}
        onOpen={onOpenChat}
        messages={chatMessages}
        myUserId={user.id}
        onSend={onSendChat}
        preview={chatPreview}
      />

      <ResultOverlay room={room} user={user} onRematch={onRematch} onLeave={onLeave} />
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { ChatMessage, ChessState, EmoteEvent, RoomSnapshot, UserInfo } from '../types';
import { formatClock, toFa } from '../lib/format';
import { EmoteIcon, UiIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar, FinishedActionsBar, GameHeader, ResultOverlay } from '../components/GameHeader';
import { DesktopChatBox, MobileChatButton, MobileChatDrawer } from '../components/ChatPanel';
import { GothicCorners } from '../components/GothicAtmosphere';
import { IconFlag, IconFlip, IconPalette } from '../components/Icons';
import { ChessPieceSVG, preloadChessAtlas } from './ChessPieces';

const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'];
const RANKS = ['8', '7', '6', '5', '4', '3', '2', '1'];

function parseFenBoard(fen: string): Record<string, string> {
  const map: Record<string, string> = {};
  const rows = (fen.split(' ')[0] || '').split('/');
  for (let r = 0; r < 8; r++) {
    let f = 0;
    for (const ch of rows[r] || '') {
      if (ch >= '1' && ch <= '8') {
        f += Number(ch);
      } else {
        map[`${FILES[f]}${RANKS[r]}`] = ch;
        f++;
      }
    }
  }
  return map;
}

function isPromotion(piece: string | undefined, to: string): boolean {
  if (!piece) return false;
  if (piece === 'P' && to[1] === '8') return true;
  if (piece === 'p' && to[1] === '1') return true;
  return false;
}

interface ChessViewProps {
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

export function ChessView({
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
}: ChessViewProps) {
  const state = room.state as ChessState;
  const [flipped, setFlipped] = useState(room.you_seat === 1);
  const [theme, setTheme] = useState<'deathnote' | 'cathedral'>('deathnote');
  const [selected, setSelected] = useState<string | null>(null);
  const [promo, setPromo] = useState<{ from: string; to: string } | null>(null);
  const [dragVisual, setDragVisual] = useState<{
    from: string;
    piece: string;
    size: number;
    initX: number;
    initY: number;
    isTouch: boolean;
  } | null>(null);
  const [hoverSq, setHoverSq] = useState<string | null>(null);
  const [clocks, setClocks] = useState<[number, number]>(
    state.clock ? [...state.clock.ms] : [0, 0],
  );
  const [firstMoveSec, setFirstMoveSec] = useState<number | null>(
    state.first_move_ms != null ? Math.ceil(state.first_move_ms / 1000) : null,
  );
  const boardRef = useRef<HTMLDivElement>(null);
  const ghostRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{
    from: string;
    piece: string;
    size: number;
    pointerId: number;
    pointerType: string;
    startX: number;
    startY: number;
    moved: boolean;
  } | null>(null);
  const prevMoveCount = useRef(state.san.length);

  const clearDrag = () => {
    dragRef.current = null;
    setDragVisual(null);
    setHoverSq(null);
  };

  // Orient board automatically for player's color on room start/rematch
  useEffect(() => {
    setFlipped(room.you_seat === 1);
    setSelected(null);
    setPromo(null);
    clearDrag();
  }, [room.id, room.you_seat]);

  // Clear drag/selection/promotion whenever board version or status changes (incl. undo, timeout, resign)
  useEffect(() => {
    clearDrag();
    setSelected(null);
    setPromo(null);
  }, [room.version, room.status]);

  useEffect(() => {
    preloadChessAtlas();
    const onBlur = () => clearDrag();
    window.addEventListener('blur', onBlur);
    return () => window.removeEventListener('blur', onBlur);
  }, []);
  // Play sound + tiered game-feel feedback on new moves
  useEffect(() => {
    if (state.san.length > prevMoveCount.current) {
      const latest = state.san[state.san.length - 1] || '';
      if (state.check) {
        sound.play('check');
        haptic('heavy');
        triggerBoardShake(boardRef.current, 'large');
      } else if (latest.includes('x')) {
        sound.play('capture');
        haptic('move');
        triggerBoardShake(boardRef.current, 'medium');
      } else {
        sound.play('move');
        haptic('tap');
      }
    }
    prevMoveCount.current = state.san.length;
  }, [state.san.length, state.check]);

  // Live clock countdown (throttled to 100ms — avoids 60fps full-board Preact re-renders)
  useEffect(() => {
    if (!state.clock) return;
    const baseMs: [number, number] = [...state.clock.ms];
    const running = state.clock.running;
    const receivedAt = room._receivedAt || performance.now();
    setClocks(baseMs);
    if (running === null || room.status !== 'playing') return;

    let lastFmt = formatClock(baseMs[running]);
    const id = window.setInterval(() => {
      const elapsed = performance.now() - receivedAt;
      const rem = Math.max(0, baseMs[running] - elapsed);
      const fmt = formatClock(rem);
      if (fmt !== lastFmt || rem === 0) {
        lastFmt = fmt;
        const next: [number, number] = [...baseMs];
        next[running] = rem;
        setClocks(next);
        if (rem === 0) clearInterval(id);
      }
    }, 100);
    return () => clearInterval(id);
  }, [room.version, room.status, room._receivedAt]);

  // First-move 30s abort/abandon countdown banner
  useEffect(() => {
    if (room.status !== 'playing' || state.first_move_ms == null) {
      setFirstMoveSec(null);
      return;
    }
    const receivedAt = room._receivedAt || performance.now();
    const base = state.first_move_ms;
    const update = () => {
      const rem = Math.max(0, base - (performance.now() - receivedAt));
      setFirstMoveSec(Math.ceil(rem / 1000));
    };
    update();
    const id = window.setInterval(update, 250);
    return () => clearInterval(id);
  }, [room.version, room.status, state.first_move_ms, room._receivedAt]);

  const pieces = useMemo(() => parseFenBoard(state.fen), [state.fen]);
  const myTurn = room.status === 'playing' && room.you_seat !== null && state.turn === room.you_seat;
  const targets = useMemo(() => {
    if (!selected) return new Set<string>();
    return new Set(state.legal[selected] || []);
  }, [selected, state.legal]);

  const submitMove = (from: string, to: string, promotion?: string) => {
    const piece = pieces[from];
    if (!promotion && isPromotion(piece, to)) {
      setPromo({ from, to });
      return;
    }
    setSelected(null);
    setPromo(null);
    onAct({ type: 'move', uci: `${from}${to}${promotion || ''}` });
  };

  const squareFromPoint = (clientX: number, clientY: number): string | null => {
    const el = boardRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    if (clientX < rect.left || clientX > rect.right || clientY < rect.top || clientY > rect.bottom) {
      return null;
    }
    const col = Math.floor(((clientX - rect.left) / rect.width) * 8);
    const row = Math.floor(((clientY - rect.top) / rect.height) * 8);
    if (col < 0 || col > 7 || row < 0 || row > 7) return null;
    const file = flipped ? FILES[7 - col] : FILES[col];
    const rank = flipped ? RANKS[7 - row] : RANKS[row];
    return `${file}${rank}`;
  };

  const positionChessGhost = (x: number, y: number, size: number, isTouch: boolean) => {
    const el = ghostRef.current;
    if (!el) return;
    const gSize = size * 1.18;
    const liftY = isTouch ? gSize * 0.88 : gSize * 0.52;
    el.style.transform = `translate3d(${x - gSize * 0.5}px, ${y - liftY}px, 0)`;
  };

  const handlePointerDown = (e: PointerEvent) => {
    if (!myTurn || promo || dragRef.current) return;
    const sq = squareFromPoint(e.clientX, e.clientY);
    if (!sq) return;

    if (selected && targets.has(sq)) {
      e.preventDefault();
      submitMove(selected, sq);
      return;
    }

    const piece = pieces[sq];
    const legalMoves = state.legal[sq];
    if (piece && legalMoves && legalMoves.length > 0) {
      e.preventDefault();
      haptic('select');
      setSelected(sq);
      const rect = boardRef.current!.getBoundingClientRect();
      const size = rect.width / 8;
      try {
        (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      } catch {}
      dragRef.current = {
        from: sq,
        piece,
        size,
        pointerId: e.pointerId,
        pointerType: e.pointerType,
        startX: e.clientX,
        startY: e.clientY,
        moved: false,
      };
    } else {
      setSelected(null);
    }
  };

  const handlePointerMove = (e: PointerEvent) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const dist = Math.hypot(e.clientX - d.startX, e.clientY - d.startY);
    if (!d.moved && dist > 3) {
      d.moved = true;
      setDragVisual({
        from: d.from,
        piece: d.piece,
        size: d.size,
        initX: e.clientX,
        initY: e.clientY,
        isTouch: d.pointerType === 'touch',
      });
    }
    if (d.moved) {
      positionChessGhost(e.clientX, e.clientY, d.size, d.pointerType === 'touch');
      const over = squareFromPoint(e.clientX, e.clientY);
      setHoverSq((prev) => (prev === over ? prev : over));
    }
  };

  const endDrag = (e: PointerEvent, cancelled = false) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    dragRef.current = null;
    setDragVisual(null);
    setHoverSq(null);
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {}
    if (cancelled || !d.moved) return;
    const dropSq = squareFromPoint(e.clientX, e.clientY);
    if (dropSq && dropSq !== d.from && (state.legal[d.from] || []).includes(dropSq)) {
      submitMove(d.from, dropSq);
    }
  };

  const topSeatIdx = flipped ? 0 : 1;
  const botSeatIdx = flipped ? 1 : 0;
  const topSeat = room.seats[topSeatIdx];
  const botSeat = room.seats[botSeatIdx];

  const movePairs = useMemo(() => {
    const out: { n: number; w: string; b?: string }[] = [];
    for (let i = 0; i < state.san.length; i += 2) {
      out.push({ n: i / 2 + 1, w: state.san[i], b: state.san[i + 1] });
    }
    return out;
  }, [state.san]);

  const squares = useMemo(() => {
    const arr: { sq: string; light: boolean; showRank: string; showFile: string }[] = [];
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const fi = flipped ? 7 - c : c;
        const ri = flipped ? 7 - r : r;
        const sq = `${FILES[fi]}${RANKS[ri]}`;
        arr.push({
          sq,
          light: (fi + ri) % 2 === 0,
          showRank: c === 0 ? RANKS[ri] : '',
          showFile: r === 7 ? FILES[fi] : '',
        });
      }
    }
    return arr;
  }, [flipped]);

  const renderStrip = (seatIdx: 0 | 1, seat: typeof topSeat) => {
    const active = room.status === 'playing' && state.turn === seatIdx;
    const ms = clocks[seatIdx];
    const running = state.clock?.running === seatIdx && room.status === 'playing';
    const low = state.clock !== null && ms < 20_000;
    const showEmote = lastEmote && lastEmote.room_id === room.id && lastEmote.seat === seatIdx;
    return (
      <div class={`player-strip${active ? ' active-turn' : ''}`}>
        <GothicCorners variant={active ? 'crimson' : 'iron'} size={14} />
        {showEmote && (
          <div key={lastEmote.id} class="emote-pop">
            <EmoteIcon emote={lastEmote.emote} size={20} />
          </div>
        )}
        <div class="player-meta">
          <span
            class="player-dot"
            style={{
              background: seatIdx === 0 ? '#f5efe0' : '#262b36',
              color: seatIdx === 0 ? '#e2e8f0' : '#ef4444',
              border: '1.5px solid rgba(255,255,255,0.45)',
            }}
          />
          <div style={{ minWidth: 0 }}>
            <div class="player-name">
              {seat?.name || 'بازیکن'} {seat?.user_id === user.id ? '(شما)' : ''}
            </div>
            <div class="player-sub">
              {seatIdx === 0 ? 'سفید' : 'سیاه'} · امتیاز {toFa(seat?.rating || 1200)}
              {seat && !seat.connected && ' · در حال اتصال...'}
            </div>
          </div>
        </div>
        {state.clock && (
          <div class={`clock-box num${running ? ' running' : ''}${low ? ' low' : ''}`}>
            {formatClock(ms)}
          </div>
        )}
      </div>
    );
  };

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
            <button
              class="icon-btn"
              onClick={() => {
                sound.play('ui');
                setTheme((t) => (t === 'deathnote' ? 'cathedral' : 'deathnote'));
              }}
              title="تغییر تم صفحه"
              aria-label="تغییر تم صفحه"
            >
              <IconPalette />
            </button>
            <button
              class="icon-btn"
              onClick={() => {
                sound.play('ui');
                setFlipped((f) => !f);
              }}
              title="چرخش صفحه"
              aria-label="چرخش صفحه"
            >
              <IconFlip />
            </button>
          </>
        }
      />

      <div class="stage-body">
        <div class="stage-main">
          {renderStrip(topSeatIdx as 0 | 1, topSeat)}

          {firstMoveSec !== null && room.status === 'playing' && (
            <div class="draw-banner" style={{ justifyContent: 'center', fontSize: 12 }}>
              <span class="num" style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <UiIcon name="clock" size={14} /> مهلت اولین حرکت ({state.turn === 0 ? 'سفید' : 'سیاه'}): {toFa(firstMoveSec)} ثانیه
              </span>
            </div>
          )}

          {state.draw_offer !== null && state.draw_offer !== room.you_seat && !room.spectator && (
            <div class="draw-banner">
              <span><UiIcon name="handshake" size={15} /> حریف پیشنهاد تساوی داده است</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <button class="btn btn-primary btn-sm" onClick={() => onAct({ type: 'draw_accept' })}>
                  قبول
                </button>
                <button class="btn btn-ghost btn-sm" onClick={() => onAct({ type: 'draw_decline' })}>
                  رد
                </button>
              </div>
            </div>
          )}

          <div class="chess-board-frame">
            <GothicCorners variant="iron" size={24} />
            <div
              ref={boardRef}
              class={`chess-board-wrap theme-${theme}${dragVisual ? ' is-dragging' : ''}`}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={(e) => endDrag(e, false)}
              onPointerCancel={(e) => endDrag(e, true)}
              onLostPointerCapture={() => clearDrag()}
              onDragStart={(e) => e.preventDefault()}
            >
              <div class="chess-grid">
                {squares.map(({ sq, light, showRank, showFile }) => {
                  const piece = pieces[sq];
                  const isLast = state.last && (state.last[0] === sq || state.last[1] === sq);
                  const isSel = selected === sq;
                  const isTarget = targets.has(sq);
                  const isHoverTarget = Boolean(dragVisual && hoverSq === sq && isTarget);
                  const isCheck = state.check === sq;
                  const isDragSrc = dragVisual?.from === sq;
                  const canGrab = Boolean(myTurn && piece && (state.legal[sq]?.length || 0) > 0);

                  return (
                    <div
                      key={sq}
                      class={`sq ${light ? 'light' : 'dark'}${isLast ? ' last' : ''}${isSel ? ' selected' : ''}${isHoverTarget ? ' drop-hover' : ''}${isCheck ? ' in-check' : ''}${canGrab ? ' grabbable' : ''}`}
                    >
                      {showRank && <span class="sq-coord rank">{showRank}</span>}
                      {showFile && <span class="sq-coord file">{showFile}</span>}
                      {piece && (
                        <ChessPieceSVG
                          piece={piece}
                          className={`chess-piece${isDragSrc ? ' dragging-src' : ''}`}
                        />
                      )}
                      {isTarget && <span class={piece ? 'legal-ring' : 'legal-dot'} />}
                    </div>
                  );
                })}
              </div>

              {promo && (
                <div class="promo-overlay" onClick={() => setPromo(null)}>
                  <div class="promo-box" onClick={(e) => e.stopPropagation()}>
                    <div style={{ fontWeight: 800, fontSize: 14, color: 'var(--parchment)' }}>
                      ترفیع پیاده را انتخاب کن
                    </div>
                    <div class="promo-choices">
                      {['q', 'r', 'b', 'n'].map((p) => (
                        <button
                          key={p}
                          onClick={() => submitMove(promo.from, promo.to, p)}
                        >
                          <ChessPieceSVG piece={room.you_seat === 0 ? p.toUpperCase() : p} />
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>

          {renderStrip(botSeatIdx as 0 | 1, botSeat)}
        </div>

        <aside class="stage-side">
          {movePairs.length > 0 && (
            <div class="move-list">
              {movePairs.map((mp) => (
                <span key={mp.n} class="move-pair">
                  <span>{mp.n}.</span>
                  <b>{mp.w}</b>
                  {mp.b && <b>{mp.b}</b>}
                </span>
              ))}
            </div>
          )}

          {!room.spectator && room.status === 'playing' && (
            <>
              <div class="controls-row">
                {state.can_undo && (
                  <button class="btn btn-ghost btn-sm" onClick={() => onAct({ type: 'undo' })}>
                    ↩ برگشت حرکت
                  </button>
                )}
                {state.san.length >= 2 && state.draw_offer === null && (
                  <button class="btn btn-ghost btn-sm" onClick={() => onAct({ type: 'draw' })}>
                    <UiIcon name="handshake" size={14} /> پیشنهاد مساوی
                  </button>
                )}
                {state.draw_offer === room.you_seat && (
                  <span class="badge-pill">پیشنهاد مساوی ارسال شد</span>
                )}
                <button class="btn btn-danger btn-sm" onClick={onForfeit}>
                  <IconFlag /> انصراف
                </button>
              </div>
              <EmoteBar onEmote={onEmote} />
            </>
          )}

          <FinishedActionsBar room={room} user={user} onRematch={onRematch} onLeave={onLeave} />

          <DesktopChatBox messages={chatMessages} myUserId={user.id} onSend={onSendChat} />
        </aside>
      </div>

      {dragVisual && (
        <div
          ref={ghostRef}
          class="drag-ghost"
          style={{
            width: `${dragVisual.size * 1.18}px`,
            height: `${dragVisual.size * 1.18}px`,
            transform: `translate3d(${dragVisual.initX - dragVisual.size * 0.59}px, ${
              dragVisual.initY - dragVisual.size * 1.18 * (dragVisual.isTouch ? 0.88 : 0.52)
            }px, 0)`,
          }}
        >
          <ChessPieceSVG piece={dragVisual.piece} />
        </div>
      )}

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

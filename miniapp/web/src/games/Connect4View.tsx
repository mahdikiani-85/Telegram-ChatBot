import { useEffect, useRef, useState } from 'preact/hooks';
import type { ChatMessage, Connect4State, EmoteEvent, RoomSnapshot, UserInfo } from '../types';
import { toFa } from '../lib/format';
import { EmoteIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar, FinishedActionsBar, GameHeader, ResultOverlay, TurnTimerBar } from '../components/GameHeader';
import { DesktopChatBox, MobileChatButton, MobileChatDrawer } from '../components/ChatPanel';
import { GothicCorners } from '../components/GothicAtmosphere';
import { Connect4Coin } from '../components/GothicTokens';
import { IconFlag } from '../components/Icons';

interface Connect4ViewProps {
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

export function Connect4View({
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
}: Connect4ViewProps) {
  const state = room.state as Connect4State;
  const [hoverCol, setHoverCol] = useState<number>(3);
  const prevLast = useRef<number | null>(null);
  const prevLine = useRef<string>('');
  const shellRef = useRef<HTMLDivElement>(null);

  const myTurn =
    room.status === 'playing' &&
    state.phase === 'play' &&
    room.you_seat !== null &&
    state.turn === room.you_seat;

  useEffect(() => {
    if (state.last !== null && state.last !== prevLast.current) {
      sound.play('drop');
      haptic('move');
      triggerBoardShake(shellRef.current, 'small');
    }
    prevLast.current = state.last;
  }, [state.last]);

  useEffect(() => {
    const lineKey = (state.line || []).join(',');
    if (lineKey && lineKey !== prevLine.current) {
      triggerBoardShake(shellRef.current, 'large');
      sound.play('check');
      haptic('heavy');
    }
    prevLine.current = lineKey;
  }, [state.line]);

  const drop = (col: number) => {
    if (!myTurn || col < 0 || col > 6 || (state.heights[col] || 0) >= 6) return;
    onAct({ type: 'drop', col });
  };

  // PC keyboard controls (1-7, ArrowLeft/Right, Enter/Space)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!myTurn) return;
      const tag = (document.activeElement as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      if (e.key >= '1' && e.key <= '7') {
        drop(Number(e.key) - 1);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setHoverCol((c) => Math.max(0, c - 1));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setHoverCol((c) => Math.min(6, c + 1));
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        drop(hoverCol);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [myTurn, hoverCol, state.heights]);

  const winSet = new Set(state.line || []);
  const mySeat = room.you_seat ?? 0;
  const oppSeat = 1 - mySeat;
  const canHoverDrop = myTurn && (state.heights[hoverCol] || 0) < 6;

  const renderStrip = (seatIdx: number) => {
    const s = room.seats[seatIdx];
    const active = room.status === 'playing' && state.phase === 'play' && state.turn === seatIdx;
    const showEmote = lastEmote && lastEmote.room_id === room.id && lastEmote.seat === seatIdx;
    const isCrimson = seatIdx === 0;
    return (
      <div
        class={`player-strip ${isCrimson ? 'tone-crimson' : 'tone-gold'}${active ? ' active-turn' : ''}`}
      >
        <GothicCorners variant={isCrimson ? 'crimson' : 'gold'} size={14} />
        {showEmote && (
          <div key={lastEmote.id} class="emote-pop">
            <EmoteIcon emote={lastEmote.emote} size={20} />
          </div>
        )}
        <div class="player-meta">
          <span
            class="player-dot"
            style={{
              background: isCrimson ? '#dc2626' : '#d4ad5a',
              color: isCrimson ? '#ef4444' : '#ecd08b',
            }}
          />
          <div style={{ minWidth: 0 }}>
            <div class="player-name">
              {s?.name || 'بازیکن'} {s?.user_id === user.id ? '(شما)' : ''}
            </div>
            <div class="player-sub">{isCrimson ? 'مهره قرمز (پر)' : 'مهره طلایی (تاج)'}</div>
          </div>
        </div>
        <div class="parchment-score dark-score num">
          {toFa(state.wins[seatIdx] || 0)}
        </div>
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
        extraActions={<MobileChatButton unread={unreadChat} onClick={onOpenChat} />}
      />
      <TurnTimerBar room={room} />

      <div class="stage-body">
        <div class="stage-main">
          {renderStrip(oppSeat)}

          <div ref={shellRef} class="c4-board-shell">
            {/* Floating Gothic Coin Preview above Active Column */}
            <div class="c4-col-hints">
              {[0, 1, 2, 3, 4, 5, 6].map((c) => (
                <div
                  key={c}
                  class={`c4-hint${myTurn && hoverCol === c && (state.heights[c] || 0) < 6 ? ' show' : ''}`}
                >
                  <div class="c4-hint-coin">
                    <Connect4Coin player={(room.you_seat ?? 0) as 0 | 1} />
                  </div>
                </div>
              ))}
            </div>

            {/* Forged Gothic Iron 7x6 Rack */}
            <div class="c4-grid-frame">
              <GothicCorners variant="iron" size={24} />
              {canHoverDrop && (
                <div
                  class="c4-col-beam"
                  style={{ left: `calc(12px + ${hoverCol} * ((100% - 24px) / 7))` }}
                />
              )}
              <div class="c4-grid" role="grid" aria-label="صفحه چهار در ردیف">
                {[5, 4, 3, 2, 1, 0].map((r) =>
                  [0, 1, 2, 3, 4, 5, 6].map((c) => {
                    const idx = r * 7 + c;
                    const val = state.cells[idx];
                    const isWin = winSet.has(idx);
                    const isLast = state.last === idx;
                    const canDrop = myTurn && (state.heights[c] || 0) < 6;
                    return (
                      <div
                        key={idx}
                        class={`c4-cell${canDrop && hoverCol === c ? ' col-hover' : ''}`}
                        onMouseEnter={() => setHoverCol(c)}
                        onClick={() => drop(c)}
                      >
                        {val !== null && (
                          <div class={`c4-disc p${val}${isLast ? ' last' : ''}${isWin ? ' win' : ''}`}>
                            <Connect4Coin player={val} />
                          </div>
                        )}
                      </div>
                    );
                  }),
                )}
              </div>
            </div>
          </div>

          {renderStrip(mySeat)}
        </div>

        <aside class="stage-side">
          <div style={{ textAlign: 'center', fontSize: 12.5, color: 'var(--text-dim)' }}>
            راند {toFa(state.round)} · اولین نفر با {toFa(state.need)} برد پیروز است
            {state.phase === 'round_end' && (
              <div style={{ color: 'var(--gold-hi)', fontWeight: 800, marginTop: 4 }}>
                {state.round_winner === null
                  ? 'این راند مساوی شد!'
                  : `${room.seats[state.round_winner]?.name} این راند را برد!`}
              </div>
            )}
          </div>

          {!room.spectator && room.status === 'playing' && (
            <>
              <EmoteBar onEmote={onEmote} />
              <div class="controls-row">
                <button class="btn btn-danger btn-sm" onClick={onForfeit}>
                  <IconFlag /> انصراف
                </button>
              </div>
            </>
          )}

          <FinishedActionsBar room={room} user={user} onRematch={onRematch} onLeave={onLeave} />

          <DesktopChatBox messages={chatMessages} myUserId={user.id} onSend={onSendChat} />
        </aside>
      </div>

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

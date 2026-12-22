import { useEffect, useRef } from 'preact/hooks';
import type { ChatMessage, EmoteEvent, RoomSnapshot, UserInfo, XOState } from '../types';
import { toFa } from '../lib/format';
import { EmoteIcon, UiIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar, FinishedActionsBar, GameHeader, ResultOverlay, TurnTimerBar } from '../components/GameHeader';
import { DesktopChatBox, MobileChatButton, MobileChatDrawer } from '../components/ChatPanel';
import { GothicCorners } from '../components/GothicAtmosphere';
import { GothicOMark, GothicXMark } from '../components/GothicTokens';
import { IconFlag } from '../components/Icons';

interface XOViewProps {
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

export function XOView({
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
}: XOViewProps) {
  const state = room.state as XOState;
  const prevLast = useRef<number | null>(null);
  const prevLine = useRef<string>('');
  const boardFrameRef = useRef<HTMLDivElement>(null);

  const myTurn =
    room.status === 'playing' &&
    state.phase === 'play' &&
    room.you_seat !== null &&
    state.turn === room.you_seat;

  useEffect(() => {
    if (state.last !== null && state.last !== prevLast.current) {
      sound.play('move');
      haptic('tap');
      triggerBoardShake(boardFrameRef.current, 'small');
    }
    prevLast.current = state.last;
  }, [state.last, state.round]);

  useEffect(() => {
    const lineKey = (state.line || []).join(',');
    if (lineKey && lineKey !== prevLine.current) {
      triggerBoardShake(boardFrameRef.current, 'large');
      sound.play('check');
      haptic('heavy');
    }
    prevLine.current = lineKey;
  }, [state.line]);

  const place = (cell: number) => {
    if (!myTurn || state.board[cell] !== null) return;
    onAct({ type: 'place', cell });
  };

  // PC keyboard 1-9 support (disabled while typing in chat)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!myTurn) return;
      const tag = (document.activeElement as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      if (e.key >= '1' && e.key <= '9') {
        place(Number(e.key) - 1);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [myTurn, state.board]);

  const winSet = new Set(state.line || []);
  const mySeat = room.you_seat ?? 0;
  const oppSeat = 1 - mySeat;

  const renderStrip = (seatIdx: number) => {
    const s = room.seats[seatIdx];
    const active = room.status === 'playing' && state.phase === 'play' && state.turn === seatIdx;
    const showEmote = lastEmote && lastEmote.room_id === room.id && lastEmote.seat === seatIdx;
    const isX = seatIdx === 0;
    return (
      <div class={`player-strip${isX ? ' tone-crimson' : ''}${active ? ' active-turn' : ''}`}>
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
              background: isX ? '#ef4444' : '#7dd3fc',
              color: isX ? '#ef4444' : '#7dd3fc',
            }}
          />
          <div style={{ minWidth: 0 }}>
            <div class="player-name">
              {s?.name || 'بازیکن'} {s?.user_id === user.id ? '(شما)' : ''}
            </div>
            <div class="player-sub">{isX ? 'مهره X' : 'مهره O'}</div>
          </div>
        </div>
        <div class="parchment-score num">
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

          {state.mode === 'infinite' && (
            <span class="gothic-mode-ribbon">
              <UiIcon name="infinity" size={15} /> حالت بی‌نهایت: هر بازیکن حداکثر ۳ مهره هم‌زمان دارد
            </span>
          )}

          <div ref={boardFrameRef} class="xo-board-frame">
            <GothicCorners variant="iron" size={28} />
            <div class="xo-board" role="grid" aria-label="صفحه دوز">
              {state.board.map((val, idx) => {
                const isWin = winSet.has(idx);
                const isFading = state.fading === idx && state.phase === 'play';
                const playable = myTurn && val === null;
                const occupied = val !== null;
                return (
                  <button
                    key={idx}
                    class={`xo-cell${occupied ? ' occupied' : ''}${playable ? ' playable' : ''}${isWin ? ' win' : ''}${isFading ? ' fading' : ''}`}
                    onClick={() => place(idx)}
                    disabled={!playable}
                    aria-label={`خانه ${idx + 1}${val === 0 ? ' مهره X' : val === 1 ? ' مهره O' : ' خالی'}`}
                  >
                    {val === 0 && <GothicXMark />}
                    {val === 1 && <GothicOMark />}
                    {isFading && <span class="xo-fading-tag">محو بعدی</span>}
                  </button>
                );
              })}
            </div>
          </div>

          {renderStrip(mySeat)}
        </div>

        <aside class="stage-side">
          <div style={{ textAlign: 'center' }}>
            <div class="parchment-ribbon">
              راند {toFa(state.round)} · اولین نفر با {toFa(state.need)} برد پیروز است
            </div>
            {state.phase === 'round_end' && (
              <div style={{ color: 'var(--gold-hi)', fontWeight: 800, marginTop: 6, fontSize: 13 }}>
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

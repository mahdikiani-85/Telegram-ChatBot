import { useState } from 'preact/hooks';
import type { ChatMessage, RoomSnapshot, UserInfo } from '../types';
import { GAME_TITLES, formatOptionsLabel, toFa } from '../lib/format';
import { copyText, shareInvite } from '../lib/telegram';
import { DesktopChatBox } from './ChatPanel';
import { IconBack } from './Icons';
import { GothicCorners } from './GothicAtmosphere';
import { UiIcon } from './GothicUiIcons';

interface WaitingRoomProps {
  room: RoomSnapshot;
  user: UserInfo;
  botUsername?: string;
  onSwapSeat: (seat: number) => void;
  onStartWithBots: (level: number) => void;
  onSendGroupInvite?: () => void;
  onLeave: () => void;
  onToast: (msg: string, tone?: 'info' | 'ok' | 'error') => void;
  chatMessages: ChatMessage[];
  onSendChat: (text: string) => void;
}

export function WaitingRoom({
  room,
  user,
  botUsername,
  onSwapSeat,
  onStartWithBots,
  onSendGroupInvite,
  onLeave,
  onToast,
  chatMessages,
  onSendChat,
}: WaitingRoomProps) {
  const [botLevel, setBotLevel] = useState(2);
  const [startingBots, setStartingBots] = useState(false);
  const [sendingInvite, setSendingInvite] = useState(false);
  const isHost = room.host_id === user.id;
  const inGroup = Boolean(user.scope && user.scope.startsWith('g'));
  const inviteSent = Boolean(room.invite_sent);
  const filled = room.seats.filter(Boolean).length;
  const is4pHokm = room.game === 'hokm' && room.seats_count === 4;

  const handleCopy = async () => {
    const ok = await copyText(room.code);
    onToast(ok ? `کد ${room.code} کپی شد` : `کد اتاق: ${room.code}`, ok ? 'ok' : 'info');
  };

  const seatLabel = (idx: number): string => {
    if (room.game === 'chess') return idx === 0 ? 'مهره سفید' : 'مهره سیاه';
    if (is4pHokm) return idx === 0 || idx === 2 ? `تیم الف · صندلی ${toFa(idx + 1)}` : `تیم ب · صندلی ${toFa(idx + 1)}`;
    return `صندلی ${toFa(idx + 1)}`;
  };

  return (
    <div class="waiting-wrap">
      <div class="waiting-card">
        <GothicCorners variant="gold" size={22} />
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button class="icon-btn" onClick={onLeave} title="خروج">
              <IconBack />
            </button>
            <div>
              <h2 style={{ margin: 0, fontSize: 18, color: 'var(--parchment)' }}>{GAME_TITLES[room.game]}</h2>
              <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>
                {formatOptionsLabel(room.game, room.options)} · {room.public ? 'عمومی' : 'خصوصی'}
              </div>
            </div>
          </div>
          <span class="badge-pill live num">
            {toFa(filled)} / {toFa(room.seats_count)} بازیکن
          </span>
        </div>

        <div class="room-code-box">
          <div>
            <div style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>کد دعوت اتاق</div>
            <div class="room-code-val">{room.code}</div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button class="btn btn-ghost btn-sm" onClick={handleCopy}>
              <UiIcon name="copy" size={14} /> کپی
            </button>
            <button
              class="btn btn-primary btn-sm"
              onClick={() => shareInvite(GAME_TITLES[room.game], room.code, botUsername, user.scope)}
            >
              <UiIcon name="share" size={14} /> دعوت
            </button>
          </div>
        </div>

        {isHost && inGroup && onSendGroupInvite && filled < room.seats_count && (
          <button
            class={`btn ${inviteSent ? 'btn-ghost' : 'btn-primary'} btn-block`}
            style={{ marginBottom: 12 }}
            disabled={inviteSent || sendingInvite}
            onClick={() => {
              setSendingInvite(true);
              onSendGroupInvite();
              window.setTimeout(() => setSendingInvite(false), 1800);
            }}
          >
            {inviteSent
              ? <><UiIcon name="checkCircle" size={15} /> دعوت‌نامه در گروه ارسال شد (اعضا با کلیک جوین می‌شوند)</>
              : <><UiIcon name="megaphone" size={15} /> ارسال دعوت‌نامه بازی به گروه</>}
          </button>
        )}

        {is4pHokm && (
          <div style={{ fontSize: 12, color: 'var(--text-dim)', marginBottom: 8, display: 'flex', alignItems: 'flex-start', gap: 6 }}>
            <UiIcon name="lightbulb" size={15} />
            <span>صندلی‌های ۱ و ۳ هم‌تیمی (تیم الف) و صندلی‌های ۲ و ۴ هم‌تیمی (تیم ب) هستند. روی هر صندلی خالی بزن تا جایت عوض شود.</span>
          </div>
        )}

        <div class="seats-grid">
          {room.seats.map((seat, idx) => {
            const mine = seat?.user_id === user.id;
            if (!seat) {
              if (room.spectator) {
                return (
                  <div key={idx} class="seat-slot empty" style={{ cursor: 'default', opacity: 0.7 }}>
                    <span style={{ fontSize: 11.5 }}>{seatLabel(idx)}</span>
                    <strong style={{ fontSize: 13.5 }}>صندلی خالی</strong>
                  </div>
                );
              }
              return (
                <button
                  key={idx}
                  class="seat-slot empty"
                  onClick={() => onSwapSeat(idx)}
                  title="انتقال به این صندلی"
                >
                  <span style={{ fontSize: 11.5 }}>{seatLabel(idx)}</span>
                  <strong style={{ fontSize: 13.5 }}>+ صندلی خالی</strong>
                </button>
              );
            }
            return (
              <div key={idx} class={`seat-slot${mine ? ' mine' : ''}`}>
                <span style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>{seatLabel(idx)}</span>
                <strong style={{ fontSize: 14, color: 'var(--parchment)' }}>
                  {seat.name} {mine ? '(شما)' : ''}
                </strong>
                <span style={{ fontSize: 11.5, color: seat.connected ? 'var(--gold-hi)' : 'var(--crimson-hi)' }}>
                  {seat.connected ? `● آنلاین · امتیاز ${toFa(seat.rating)}` : '● در حال اتصال...'}
                </span>
              </div>
            );
          })}
        </div>

        {isHost && filled < room.seats_count && (
          <div style={{ marginTop: 14, paddingTop: 14, borderTop: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
              <span style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>شروع با ربات برای صندلی‌های خالی:</span>
              <div style={{ display: 'flex', gap: 6 }}>
                {[1, 2, 3].map((l) => (
                  <button
                    key={l}
                    class={`chip${botLevel === l ? ' active' : ''}`}
                    style={{ padding: '4px 9px', fontSize: 11.5 }}
                    onClick={() => setBotLevel(l)}
                  >
                    {l === 1 ? 'آسان' : l === 2 ? 'متوسط' : 'استاد'}
                  </button>
                ))}
              </div>
            </div>
            <button
              class="btn btn-amber btn-block"
              disabled={startingBots}
              onClick={() => {
                setStartingBots(true);
                onStartWithBots(botLevel);
                window.setTimeout(() => setStartingBots(false), 1800);
              }}
            >
              <UiIcon name="bot" size={16} /> تکمیل با ربات و شروع فوری
            </button>
          </div>
        )}

        <button class="btn btn-ghost btn-block" style={{ marginTop: 10 }} onClick={onLeave}>
          ترک اتاق
        </button>

        <div style={{ marginTop: 14 }}>
          <DesktopChatBox
            messages={chatMessages}
            myUserId={user.id}
            onSend={onSendChat}
            title="چت اتاق انتظار"
            alwaysVisible
          />
        </div>
      </div>
    </div>
  );
}

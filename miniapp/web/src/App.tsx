import { useCallback, useEffect, useRef, useState } from 'preact/hooks';
import type {
  CatalogGame,
  ChatMessage,
  EmoteEvent,
  GameKey,
  LiveStats,
  OpenRoomItem,
  QueueState,
  RoomSnapshot,
  UserInfo,
} from './types';
import { ArenaClient } from './lib/client';
import { GAME_TITLES, toFa } from './lib/format';
import { sound } from './lib/sound';
import { syncReducedMotionClass } from './lib/feel';
import { getInitialRoomCode, getInitialTab, haptic, initTelegram, setBackButton } from './lib/telegram';
import {
  IconGamepad,
  IconHome,
  IconLMonogram,
  IconRooms,
  IconShield,
  IconSound,
  IconTrophy,
  IconUser,
} from './components/Icons';
import { GothicAtmosphere, GothicCorners, GothicNavCrest } from './components/GothicAtmosphere';
import { UiIcon } from './components/GothicUiIcons';
import { PlayModal } from './components/PlayModal';
import { WaitingRoom } from './components/WaitingRoom';
import { HomeView } from './views/HomeView';
import { RoomsView } from './views/RoomsView';
import { LeaderboardView } from './views/LeaderboardView';
import { ProfileView } from './views/ProfileView';
import { AdminView } from './views/AdminView';
import { ChessView } from './games/ChessView';
import { HokmView } from './games/HokmView';
import { Connect4View } from './games/Connect4View';
import { XOView } from './games/XOView';
import { BilliardsView } from './games/BilliardsView';
import { LudoView } from './games/LudoView';
import { SnakesView } from './games/SnakesView';
import { GameStageShell } from './components/GameStageShell';

type Tab = 'home' | 'rooms' | 'board' | 'profile' | 'admin';

export function App() {
  const [bootState, setBootState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [bootError, setBootError] = useState('');
  const [connStatus, setConnStatus] = useState<'connecting' | 'online' | 'reconnecting'>('connecting');
  const [user, setUser] = useState<UserInfo | null>(null);
  const [stats, setStats] = useState<LiveStats | null>(null);
  const [tab, setTab] = useState<Tab>(() => getInitialTab());
  const [selectedGame, setSelectedGame] = useState<CatalogGame | null>(null);
  const [room, setRoom] = useState<RoomSnapshot | null>(null);
  const [queue, setQueue] = useState<QueueState>({ status: 'idle' });
  const [openRooms, setOpenRooms] = useState<OpenRoomItem[]>([]);
  const [lastEmote, setLastEmote] = useState<EmoteEvent | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatOpen, setChatOpen] = useState(false);
  const [unreadChat, setUnreadChat] = useState(0);
  const [chatPreview, setChatPreview] = useState<ChatMessage | null>(null);
  const [soundOn, setSoundOn] = useState(sound.enabled);
  const [toast, setToast] = useState<{ msg: string; tone: 'info' | 'ok' | 'error' } | null>(null);
  const [confirmAction, setConfirmAction] = useState<'leave' | 'forfeit' | null>(null);

  const clientRef = useRef<ArenaClient | null>(null);
  const toastTimer = useRef<number | null>(null);
  const previewTimer = useRef<number | null>(null);
  const prevRoomStatus = useRef<string | null>(null);
  const prevRoomId = useRef<string | null>(null);
  const roomRef = useRef<RoomSnapshot | null>(null);
  const tabRef = useRef<Tab>(tab);
  const chatOpenRef = useRef(false);
  const myUserIdRef = useRef<number | null>(null);
  const pendingInviteRef = useRef<string | null>(getInitialRoomCode());
  const roomsFilterRef = useRef<GameKey | null>(null);
  const confirmCancelBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    roomRef.current = room;
  }, [room]);

  useEffect(() => {
    tabRef.current = tab;
  }, [tab]);

  useEffect(() => {
    chatOpenRef.current = chatOpen;
    if (chatOpen) {
      setUnreadChat(0);
      setChatPreview(null);
    }
  }, [chatOpen]);

  useEffect(() => {
    myUserIdRef.current = user?.id ?? null;
  }, [user?.id]);

  // Focus safety when confirm modal opens (game-ui-ux)
  useEffect(() => {
    if (confirmAction) {
      requestAnimationFrame(() => confirmCancelBtnRef.current?.focus());
    }
  }, [confirmAction]);

  const showToast = useCallback((msg: string, tone: 'info' | 'ok' | 'error' = 'info') => {
    setToast({ msg, tone });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 2800);
  }, []);

  // Boot: Telegram init + reduced-motion sync + session + WebSocket
  useEffect(() => {
    initTelegram();
    syncReducedMotionClass();
    const client = new ArenaClient({
      onStatus: setConnStatus,
      onOnlineCount: (n) =>
        setStats((prev) => (prev ? { ...prev, online: n } : prev)),
      onWelcome: (activeRoomId) => {
        const invite = pendingInviteRef.current;
        if (invite) {
          pendingInviteRef.current = null;
          if (!activeRoomId) {
            client.joinRoom(invite);
          }
        }
      },
      onRoom: (nextRoom) => {
        setRoom(nextRoom);
        if (!nextRoom) {
          prevRoomId.current = null;
          setLastEmote(null);
          setConfirmAction(null);
          setChatMessages([]);
          setChatOpen(false);
          setUnreadChat(0);
          setChatPreview(null);
        } else if (nextRoom.id !== prevRoomId.current) {
          prevRoomId.current = nextRoom.id;
          setSelectedGame(null);
          setLastEmote(null);
          setConfirmAction(null);
          setChatMessages(nextRoom.chat || []);
          setChatOpen(false);
          setUnreadChat(0);
          setChatPreview(null);
        } else {
          setSelectedGame(null);
          // Reset phantom unread count when transitioning from WaitingRoom (inline chat) into active play
          if (prevRoomStatus.current === 'waiting' && nextRoom.status === 'playing') {
            setUnreadChat(0);
            setChatPreview(null);
          }
          if (nextRoom.status !== 'playing') {
            setConfirmAction(null);
          }
          // Sync missed chat messages even when capped at 50 by comparing latest message id
          if (nextRoom.chat && nextRoom.chat.length > 0) {
            setChatMessages((cur) => {
              const curLast = cur.length > 0 ? cur[cur.length - 1].id : 0;
              const nextLast = nextRoom.chat![nextRoom.chat!.length - 1].id;
              return nextLast > curLast || cur.length === 0 ? nextRoom.chat! : cur;
            });
          }
        }
      },
      onQueue: setQueue,
      onRoomsList: (rooms, gameFilter) => {
        const expected = roomsFilterRef.current;
        if (gameFilter !== undefined && (gameFilter || null) !== expected) {
          return;
        }
        setOpenRooms(rooms);
      },
      onEmote: (ev) => {
        if (roomRef.current && ev.room_id === roomRef.current.id) {
          setLastEmote(ev);
          sound.play('pop');
        }
      },
      onChat: (msg) => {
        setChatMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev.slice(-49), msg]));
        const curRoom = roomRef.current;
        // WaitingRoom renders inline chat on all viewports, so don't accumulate unread badges there
        if (msg.user_id !== myUserIdRef.current && curRoom?.status !== 'waiting') {
          sound.play('pop');
          const isMobile = typeof window !== 'undefined' && window.innerWidth < 900;
          if (isMobile && !chatOpenRef.current) {
            setUnreadChat((n) => n + 1);
            setChatPreview(msg);
            if (previewTimer.current) clearTimeout(previewTimer.current);
            previewTimer.current = window.setTimeout(() => setChatPreview(null), 3600);
          }
        }
      },
      onToast: showToast,
    });
    clientRef.current = client;

    client
      .authenticate()
      .then((res) => {
        setUser(res.user);
        setStats(res.stats);
        setBootState('ready');
        client.connectWS();
      })
      .catch((err) => {
        setBootError(err?.message || 'خطا در اتصال به سرور');
        setBootState('error');
      });

    // Refresh catalog counts only while actively viewing Home tab outside a room
    const catTimer = window.setInterval(() => {
      if (!roomRef.current && tabRef.current === 'home' && client.token) {
        client.fetchCatalog().then((s) => {
          if (s) setStats(s);
        });
      }
    }, 15_000);

    return () => {
      clearInterval(catTimer);
      if (toastTimer.current) clearTimeout(toastTimer.current);
      if (previewTimer.current) clearTimeout(previewTimer.current);
      client.dispose();
    };
  }, [showToast]);

  // Victory / defeat sound cues when a match ends (only for seated players, never spectators)
  useEffect(() => {
    const cur = room?.status || null;
    if (cur === 'finished' && prevRoomStatus.current === 'playing' && room?.result) {
      if (room.you_seat !== null && !room.result.draw) {
        const won = room.result.winners.includes(room.you_seat);
        if (won) {
          sound.play('win');
          haptic('success');
        } else {
          sound.play('lose');
          haptic('heavy');
        }
      }
    }
    prevRoomStatus.current = cur;
  }, [room?.status, room?.result, room?.you_seat]);

  const requestLeaveRoom = useCallback(() => {
    const cur = roomRef.current;
    if (cur && cur.status === 'playing' && !cur.spectator) {
      setConfirmAction('leave');
      return;
    }
    clientRef.current?.leaveRoom();
  }, []);

  const requestForfeit = useCallback(() => {
    const cur = roomRef.current;
    if (cur && cur.status === 'playing' && !cur.spectator) {
      setConfirmAction('forfeit');
    }
  }, []);

  const executeConfirmedAction = useCallback(() => {
    const act = confirmAction;
    setConfirmAction(null);
    if (act === 'leave') {
      clientRef.current?.leaveRoom();
    } else if (act === 'forfeit') {
      clientRef.current?.forfeit();
    }
  }, [confirmAction]);

  const handleRefreshRooms = useCallback((g?: GameKey) => {
    roomsFilterRef.current = g || null;
    clientRef.current?.requestOpenRooms(g);
  }, []);

  // Unified Screen-Stack Back Handler (Telegram BackButton + Keyboard Escape — game-ui-ux)
  const hasRoom = Boolean(room);
  const hasSelectedGame = Boolean(selectedGame);
  const hasConfirm = Boolean(confirmAction);
  const popTopScreen = useCallback(() => {
    if (confirmAction) {
      setConfirmAction(null);
      return true;
    }
    if (chatOpen) {
      setChatOpen(false);
      return true;
    }
    if (selectedGame) {
      setSelectedGame(null);
      return true;
    }
    if (roomRef.current) {
      requestLeaveRoom();
      return true;
    }
    if (tabRef.current !== 'home') {
      setTab('home');
      return true;
    }
    return false;
  }, [confirmAction, chatOpen, selectedGame, requestLeaveRoom]);

  useEffect(() => {
    if (hasConfirm) return setBackButton(true, () => setConfirmAction(null));
    if (chatOpen) return setBackButton(true, () => setChatOpen(false));
    if (hasRoom) return setBackButton(true, requestLeaveRoom);
    if (hasSelectedGame) return setBackButton(true, () => setSelectedGame(null));
    if (tab !== 'home') return setBackButton(true, () => setTab('home'));
    return setBackButton(false);
  }, [hasConfirm, chatOpen, hasRoom, hasSelectedGame, tab, requestLeaveRoom]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (confirmAction || chatOpen || selectedGame) {
          e.preventDefault();
          popTopScreen();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmAction, chatOpen, selectedGame, popTopScreen]);

  const toggleSound = () => {
    const next = !soundOn;
    sound.setEnabled(next);
    setSoundOn(next);
    if (next) sound.play('ui');
  };

  const switchTab = (next: Tab) => {
    if (next !== tab) {
      sound.play('ui');
      haptic('select');
      setTab(next);
    }
  };

  if (bootState === 'loading') {
    return (
      <div class="shell" style={{ alignItems: 'center', justifyContent: 'center', gap: 14 }}>
        <GothicAtmosphere />
        <IconLMonogram size={44} />
        <div class="spinner" style={{ width: 32, height: 32 }} />
        <div style={{ color: 'var(--text-dim)', fontWeight: 700, fontSize: 13.5 }}>
          در حال ورود به سالن بازی‌ها...
        </div>
      </div>
    );
  }

  if (bootState === 'error' || !user || !stats || !clientRef.current) {
    return (
      <div class="shell" style={{ alignItems: 'center', justifyContent: 'center', padding: 24, textAlign: 'center' }}>
        <GothicAtmosphere />
        <IconLMonogram size={48} />
        <h2 style={{ margin: '12px 0 8px', color: 'var(--parchment)' }}>اتصال برقرار نشد</h2>
        <p style={{ color: 'var(--text-dim)', margin: '0 0 18px' }}>{bootError}</p>
        <button class="btn btn-primary" onClick={() => window.location.reload()}>
          تلاش مجدد
        </button>
      </div>
    );
  }

  const client = clientRef.current;
  const inActiveGame = Boolean(room && room.status !== 'waiting' && room.state);

  const chatProps = {
    chatMessages,
    onSendChat: (text: string) => client.chat(text),
    unreadChat,
    chatOpen,
    onOpenChat: () => setChatOpen(true),
    onCloseChat: () => setChatOpen(false),
    chatPreview,
  };

  const confirmLeaveSub =
    room?.game === 'hokm' && room.seats_count >= 3
      ? 'در صورت خروج وسط بازی، ربات جای شما می‌نشیند و این دست برای شما باخت امتیازی ثبت می‌شود.'
      : 'در صورت خروج وسط بازی، به عنوان انصراف ثبت شده و حریف برنده می‌شود.';

  return (
    <div class={`shell${inActiveGame ? ' in-game' : ''}`}>
      <GothicAtmosphere chains={inActiveGame && room?.game === 'chess'} ruled={!inActiveGame || room?.game !== 'connect4'} />

      {/* Persistent Gothic Topbar when NOT inside an active board */}
      {!inActiveGame && (
        <header class="topbar">
          <div class="topbar-inner">
            <div class="brand">
              <div class="brand-mark">
                <IconGamepad size={20} />
              </div>
              <div>
                <div class="brand-title-row">
                  <div class="brand-title">سالن بازی‌ها</div>
                </div>
                <div class="brand-sub">
                  <span class={`dot-online${connStatus !== 'online' ? ' warn' : ''}`} />
                  <span>
                    {connStatus === 'online'
                      ? `${toFa(stats.online)} آنلاین`
                      : 'در حال اتصال مجدد...'}
                  </span>
                </div>
              </div>
            </div>

            {!room && (
              <nav class="desktop-nav" aria-label="منو">
                <button class={tab === 'home' ? 'active' : ''} onClick={() => switchTab('home')}>
                  <IconHome /> سالن
                </button>
                <button class={tab === 'rooms' ? 'active' : ''} onClick={() => switchTab('rooms')}>
                  <IconRooms /> اتاق‌ها
                </button>
                <button class={tab === 'board' ? 'active' : ''} onClick={() => switchTab('board')}>
                  <IconTrophy /> رتبه‌بندی
                </button>
                <button class={tab === 'profile' ? 'active' : ''} onClick={() => switchTab('profile')}>
                  <IconUser /> پروفایل
                </button>
                {user.is_owner && (
                  <button class={tab === 'admin' ? 'active' : ''} onClick={() => switchTab('admin')}>
                    <IconShield /> مدیریت
                  </button>
                )}
              </nav>
            )}

            <div class="topbar-actions">
              <button class="icon-btn" onClick={toggleSound} title={soundOn ? 'قطع صدا' : 'وصل صدا'} aria-label="تنظیم صدا">
                <IconSound on={soundOn} />
              </button>
              <button class="pill-user" onClick={() => !room && switchTab('profile')}>
                <span class="avatar-sm">{(user.name || 'L')[0]}</span>
                <span>{user.name}</span>
              </button>
              <span class="l-emblem-btn" aria-hidden="true">
                <IconLMonogram size={26} />
              </span>
            </div>
          </div>
        </header>
      )}

      {/* Main Content */}
      <main class="main">
        {room && room.status === 'waiting' && (
          <WaitingRoom
            room={room}
            user={user}
            botUsername={client.botUsername}
            onSwapSeat={(s) => client.swapSeat(s)}
            onStartWithBots={(lvl) => client.startWithBots(lvl)}
            onSendGroupInvite={() => client.sendGroupInvite()}
            onLeave={requestLeaveRoom}
            onToast={showToast}
            chatMessages={chatMessages}
            onSendChat={(text) => client.chat(text)}
          />
        )}

        {inActiveGame && room && room.game === 'chess' && (
          <ChessView
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onAct={(a) => client.act(a)}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            onEmote={(e) => client.emote(e)}
            lastEmote={lastEmote}
            {...chatProps}
          />
        )}

        {inActiveGame && room && room.game === 'hokm' && (
          <HokmView
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onAct={(a) => client.act(a)}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            onEmote={(e) => client.emote(e)}
            lastEmote={lastEmote}
            {...chatProps}
          />
        )}

        {inActiveGame && room && room.game === 'connect4' && (
          <Connect4View
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onAct={(a) => client.act(a)}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            onEmote={(e) => client.emote(e)}
            lastEmote={lastEmote}
            {...chatProps}
          />
        )}

        {inActiveGame && room && room.game === 'xo' && (
          <XOView
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onAct={(a) => client.act(a)}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            onEmote={(e) => client.emote(e)}
            lastEmote={lastEmote}
            {...chatProps}
          />
        )}

        {inActiveGame && room && room.game === 'billiards' && (
          <GameStageShell
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            {...chatProps}
          >
            <BilliardsView
              room={room}
              onAction={(a) => client.act(a)}
              onEmote={(e) => client.emote(e)}
              lastEmote={lastEmote}
            />
          </GameStageShell>
        )}

        {inActiveGame && room && room.game === 'ludo' && (
          <GameStageShell
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            {...chatProps}
          >
            <LudoView
              room={room}
              onAction={(a) => client.act(a)}
              onEmote={(e) => client.emote(e)}
              lastEmote={lastEmote}
            />
          </GameStageShell>
        )}

        {inActiveGame && room && room.game === 'snakes' && (
          <GameStageShell
            room={room}
            user={user}
            soundOn={soundOn}
            onToggleSound={toggleSound}
            onForfeit={requestForfeit}
            onRematch={() => client.rematch()}
            onLeave={requestLeaveRoom}
            {...chatProps}
          >
            <SnakesView
              room={room}
              onAction={(a) => client.act(a)}
              onEmote={(e) => client.emote(e)}
              lastEmote={lastEmote}
            />
          </GameStageShell>
        )}

        {!room && tab === 'home' && (
          <HomeView
            user={user}
            stats={stats}
            onSelectGame={(g) => {
              sound.play('ui');
              haptic('select');
              setSelectedGame(g);
            }}
            onJoinCode={(code) => client.joinRoom(code)}
          />
        )}

        {!room && tab === 'rooms' && (
          <RoomsView
            rooms={openRooms}
            onRefresh={handleRefreshRooms}
            onJoin={(code) => client.joinRoom(code)}
          />
        )}

        {!room && tab === 'board' && <LeaderboardView client={client} user={user} />}

        {!room && tab === 'profile' && <ProfileView client={client} user={user} onToast={showToast} />}

        {!room && tab === 'admin' && user.is_owner && <AdminView client={client} onToast={showToast} />}
      </main>

      {/* Mobile Gothic Bottom Nav with Center Spire Crest */}
      {!room && (
        <nav class="bottom-nav" aria-label="ناوبری">
          <GothicNavCrest />
          <button class={tab === 'home' ? 'active' : ''} onClick={() => switchTab('home')}>
            <IconHome />
            <span>سالن</span>
          </button>
          <button class={tab === 'rooms' ? 'active' : ''} onClick={() => switchTab('rooms')}>
            <IconRooms />
            <span>اتاق‌ها</span>
          </button>
          <button class={tab === 'board' ? 'active' : ''} onClick={() => switchTab('board')}>
            <IconTrophy />
            <span>رتبه‌بندی</span>
          </button>
          <button class={tab === 'profile' ? 'active' : ''} onClick={() => switchTab('profile')}>
            <IconUser />
            <span>پروفایل</span>
          </button>
          {user.is_owner && (
            <button class={tab === 'admin' ? 'active' : ''} onClick={() => switchTab('admin')}>
              <IconShield />
              <span>مدیریت</span>
            </button>
          )}
        </nav>
      )}

      {/* Game Launcher Modal */}
      {selectedGame && !room && (
        <PlayModal
          game={selectedGame}
          inGroup={Boolean(user.scope && user.scope.startsWith('g'))}
          groupTitle={user.scope_title || ''}
          onClose={() => setSelectedGame(null)}
          onQuickMatch={(options) => client.joinQueue(selectedGame.key, options)}
          onCreateBot={(options, level, side) =>
            client.createRoom({
              game: selectedGame.key,
              options,
              vs_bot: true,
              bot_level: level,
              side,
            })
          }
          onCreateRoom={(options, isPublic, announceGroup) =>
            client.createRoom({
              game: selectedGame.key,
              options,
              vs_bot: false,
              public: isPublic,
              announce_group: announceGroup,
            })
          }
        />
      )}

      {/* Quick-Match Searching Banner */}
      {queue.status === 'searching' && !room && (
        <div class="queue-banner">
          <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
            <div class="spinner" />
            <div>
              <div style={{ fontWeight: 800, fontSize: 13.5, color: 'var(--parchment)' }}>
                در حال جستجوی حریف ({queue.game ? GAME_TITLES[queue.game] : ''})
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-dim)' }} class="num">
                بازیکنان آماده: {toFa(queue.have || 1)} از {toFa(queue.need || 2)}
              </div>
            </div>
          </div>
          <button class="btn btn-danger btn-sm" onClick={() => client.cancelQueue()}>
            لغو
          </button>
        </div>
      )}

      {/* Mid-game Leave / Resign Confirmation Dialog */}
      {confirmAction && room && room.status === 'playing' && (
        <div class="modal-backdrop" role="dialog" aria-modal="true" onClick={() => setConfirmAction(null)}>
          <div class="modal-card" style={{ maxWidth: 340 }} onClick={(e) => e.stopPropagation()}>
            <GothicCorners variant="crimson" size={20} />
            <h3 style={{ margin: '0 0 8px', fontSize: 16, color: 'var(--parchment)', display: 'flex', alignItems: 'center', gap: 7 }}>
              <UiIcon name={confirmAction === 'forfeit' ? 'flag' : 'exit'} size={17} />
              <span>{confirmAction === 'forfeit' ? 'انصراف از بازی؟' : 'خروج از بازی فعال؟'}</span>
            </h3>
            <p style={{ margin: '0 0 16px', fontSize: 13, color: 'var(--text-dim)', lineHeight: 1.7 }}>
              {confirmAction === 'forfeit'
                ? 'با انصراف، این مسابقه فوراً به نفع حریف ثبت می‌شود. مطمئن هستید؟'
                : confirmLeaveSub}
            </p>
            <div class="play-actions-row">
              <button
                ref={confirmCancelBtnRef}
                class="btn btn-ghost"
                onClick={() => setConfirmAction(null)}
              >
                ادامه بازی
              </button>
              <button class="btn btn-danger" onClick={executeConfirmedAction}>
                {confirmAction === 'forfeit' ? 'تأیید انصراف' : 'خروج از بازی'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Toast */}
      {toast && <div class={`toast ${toast.tone}`}>{toast.msg}</div>}
    </div>
  );
}

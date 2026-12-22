/** REST + auto-reconnecting multiplexed WebSocket client for Games Arena. */
import type {
  AdminOverviewData,
  ChatMessage,
  EmoteEvent,
  GameKey,
  LeaderboardRow,
  LiveStats,
  OpenRoomItem,
  ProfileData,
  QueueState,
  RoomSnapshot,
  UserHubData,
  UserInfo,
} from '../types';
import { getInitData } from './telegram';

const GUEST_TOKEN_KEY = 'arena_guest_token_v1';

export interface ArenaEvents {
  onStatus: (status: 'connecting' | 'online' | 'reconnecting') => void;
  onOnlineCount: (n: number) => void;
  onRoom: (room: RoomSnapshot | null) => void;
  onQueue: (q: QueueState) => void;
  onRoomsList: (rooms: OpenRoomItem[], gameFilter?: string | null) => void;
  onEmote: (e: EmoteEvent) => void;
  onChat: (msg: ChatMessage) => void;
  onToast: (msg: string, tone?: 'info' | 'error' | 'ok') => void;
  onWelcome?: (activeRoomId: string | null) => void;
}

export class ArenaClient {
  public token = '';
  public botUsername = '';
  public user: UserInfo | null = null;
  public stats: LiveStats | null = null;

  private ws: WebSocket | null = null;
  private events: ArenaEvents;
  private retryMs = 800;
  private retryTimer: number | null = null;
  private pingTimer: number | null = null;
  private pongTimer: number | null = null;
  private disposed = false;
  private replaced = false;
  private reauthing = false;
  private lastOfflineToast = 0;
  private emoteSeq = 0;
  private onVisibilityBound: (() => void) | null = null;
  private onOnlineBound: (() => void) | null = null;

  constructor(events: ArenaEvents) {
    this.events = events;
    if (typeof document !== 'undefined') {
      this.onVisibilityBound = () => {
        if (document.visibilityState === 'visible') this.checkHealthOnWake();
      };
      document.addEventListener('visibilitychange', this.onVisibilityBound);
    }
    if (typeof window !== 'undefined') {
      this.onOnlineBound = () => this.checkHealthOnWake();
      window.addEventListener('online', this.onOnlineBound);
    }
  }

  private checkHealthOnWake(): void {
    if (this.disposed || this.replaced || !this.token) return;
    if (!this.ws || this.ws.readyState === WebSocket.CLOSED || this.ws.readyState === WebSocket.CLOSING) {
      this.retryMs = 800;
      this.connectWS();
      return;
    }
    if (this.ws.readyState === WebSocket.OPEN) {
      this.sendPingWithWatchdog();
    }
  }

  async authenticate(guestName?: string): Promise<{
    user: UserInfo;
    stats: LiveStats;
    active_room_id: string | null;
  }> {
    const initData = getInitData();
    const payload: Record<string, unknown> = initData
      ? { initData }
      : {
          guest: true,
          name: guestName || undefined,
          token: this.savedGuestToken() || undefined,
        };

    const res = await fetch('/api/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || data.error || 'خطا در احراز هویت');
    }
    this.token = data.token;
    this.botUsername = data.bot_username || '';
    this.user = data.user;
    this.stats = data.stats;
    this.replaced = false;
    if (data.user?.guest) {
      this.saveGuestToken(data.token);
    }
    return {
      user: data.user,
      stats: data.stats,
      active_room_id: data.active_room_id || null,
    };
  }

  private savedGuestToken(): string | null {
    try {
      return localStorage.getItem(GUEST_TOKEN_KEY);
    } catch {
      return null;
    }
  }

  private saveGuestToken(tok: string): void {
    try {
      localStorage.setItem(GUEST_TOKEN_KEY, tok);
    } catch {}
  }

  private sendPingWithWatchdog(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    if (this.pongTimer) clearTimeout(this.pongTimer);
    const activeWs = this.ws;
    try {
      activeWs.send(JSON.stringify({ type: 'ping', t: Date.now() }));
    } catch {
      return;
    }
    this.pongTimer = window.setTimeout(() => {
      if (this.ws === activeWs && activeWs.readyState === WebSocket.OPEN) {
        try {
          activeWs.close();
        } catch {}
      }
    }, 8_000);
  }

  connectWS(): void {
    if (this.disposed || this.replaced || !this.token) return;
    this.clearTimers();
    const prevWs = this.ws;
    if (prevWs && prevWs.readyState !== WebSocket.CLOSED) {
      this.ws = null;
      try {
        prevWs.close();
      } catch {}
    }

    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    // Authenticate via first-frame JSON so bearer tokens never appear in URLs or server logs.
    const url = `${proto}//${window.location.host}/ws`;
    this.events.onStatus(prevWs ? 'reconnecting' : 'connecting');

    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      if (this.ws !== ws) {
        try {
          ws.close();
        } catch {}
        return;
      }
      ws.send(JSON.stringify({ type: 'auth', token: this.token }));
      this.retryMs = 800;
      this.events.onStatus('online');
      this.pingTimer = window.setInterval(() => {
        this.sendPingWithWatchdog();
      }, 22_000);
    };

    ws.onmessage = (ev) => {
      if (this.ws !== ws) return;
      try {
        const msg = JSON.parse(ev.data);
        this.dispatch(msg);
      } catch {
        // ignore malformed frame
      }
    };

    ws.onclose = (ev) => {
      if (this.ws !== ws) return;
      this.clearTimers();
      this.ws = null;
      if (this.disposed || this.replaced || ev.code === 4409) {
        this.replaced = true;
        this.events.onStatus('reconnecting');
        return;
      }
      if (ev.code === 4403) {
        this.events.onStatus('reconnecting');
        this.events.onToast('دسترسی شما به سالن بازی‌ها موقتاً محدود شده است', 'error');
        return;
      }
      if (ev.code === 4401) {
        if (this.reauthing) {
          this.events.onToast('نشست منقضی شد؛ لطفاً صفحه را دوباره باز کنید', 'error');
          return;
        }
        this.reauthing = true;
        this.events.onStatus('reconnecting');
        this.authenticate()
          .then(() => {
            this.reauthing = false;
            this.connectWS();
          })
          .catch((err) => {
            this.reauthing = false;
            this.events.onToast(err?.message || 'نشست منقضی شد؛ دوباره وارد شوید', 'error');
          });
        return;
      }
      this.events.onStatus('reconnecting');
      const delay = this.retryMs;
      this.retryMs = Math.min(8000, Math.round(this.retryMs * 1.6));
      this.retryTimer = window.setTimeout(() => this.connectWS(), delay);
    };
  }

  private dispatch(msg: any): void {
    if (!msg || typeof msg !== 'object') return;
    switch (msg.type) {
      case 'welcome':
        if (typeof msg.online === 'number') this.events.onOnlineCount(msg.online);
        if (msg.queue) this.events.onQueue(msg.queue);
        else this.events.onQueue({ status: 'idle' });
        if (!msg.active_room_id) {
          // Clear any stale room left from before disconnect/server restart
          this.events.onRoom(null);
        }
        this.events.onWelcome?.(msg.active_room_id || null);
        break;
      case 'pong':
        if (this.pongTimer) {
          clearTimeout(this.pongTimer);
          this.pongTimer = null;
        }
        if (typeof msg.online === 'number') this.events.onOnlineCount(msg.online);
        break;
      case 'room':
        if (msg.room) {
          msg.room._receivedAt = performance.now();
          this.events.onRoom(msg.room);
          this.events.onQueue({ status: 'idle' });
        }
        break;
      case 'room_left':
        this.events.onRoom(null);
        break;
      case 'queue':
        this.events.onQueue(msg);
        break;
      case 'rooms':
        this.events.onRoomsList(msg.rooms || [], msg.game ?? null);
        break;
      case 'emote':
        this.events.onEmote({
          id: ++this.emoteSeq,
          room_id: msg.room_id,
          seat: msg.seat,
          name: msg.name,
          emote: msg.emote,
        });
        break;
      case 'chat':
        if (msg.message) this.events.onChat(msg.message);
        break;
      case 'replaced':
        this.replaced = true;
        this.clearTimers();
        this.events.onStatus('reconnecting');
        this.events.onToast('نشست شما روی دستگاه دیگری باز شد', 'info');
        try {
          this.ws?.close();
        } catch {}
        break;
      case 'info':
        if (msg.message) this.events.onToast(msg.message, msg.tone || 'ok');
        break;
      case 'error':
        this.events.onToast(msg.message || 'خطا در عملیات', 'error');
        break;
    }
  }

  send(payload: Record<string, unknown>): boolean {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
      return true;
    }
    if (payload.type !== 'ping' && payload.type !== 'rooms_list') {
      const now = Date.now();
      if (now - this.lastOfflineToast > 2500) {
        this.lastOfflineToast = now;
        this.events.onToast(
          this.replaced
            ? 'نشست شما روی دستگاه دیگری فعال است؛ صفحه را رفرش کنید'
            : 'در حال اتصال مجدد به سرور... لطفاً لحظه‌ای صبر کنید',
          'error',
        );
      }
    }
    return false;
  }

  // ----- High-level actions -----
  createRoom(opts: {
    game: GameKey;
    options: Record<string, unknown>;
    vs_bot?: boolean;
    bot_level?: number;
    public?: boolean;
    side?: 'auto' | 'white' | 'black' | 'random';
    announce_group?: boolean;
  }): void {
    this.send({ type: 'create', ...opts });
  }

  sendGroupInvite(): void {
    this.send({ type: 'send_group_invite' });
  }

  joinRoom(codeOrId: string, spectate = false): void {
    const trimmed = codeOrId.trim();
    const isCode = /^[A-Za-z0-9]{4,8}$/.test(trimmed);
    this.send({ type: 'join', code: isCode ? trimmed.toUpperCase() : trimmed, spectate });
  }

  leaveRoom(): void {
    this.send({ type: 'leave' });
  }

  swapSeat(seat: number): void {
    this.send({ type: 'swap_seat', seat });
  }

  startWithBots(botLevel = 2): void {
    this.send({ type: 'start_with_bots', bot_level: botLevel });
  }

  joinQueue(game: GameKey, options: Record<string, unknown>): void {
    this.send({ type: 'queue_join', game, options });
  }

  cancelQueue(): void {
    this.send({ type: 'queue_cancel' });
  }

  act(action: Record<string, unknown>): void {
    this.send({ type: 'act', action });
  }

  forfeit(): void {
    this.send({ type: 'forfeit' });
  }

  rematch(): void {
    this.send({ type: 'rematch' });
  }

  emote(emote: string): void {
    this.send({ type: 'emote', emote });
  }

  chat(text: string): void {
    const clean = text.trim();
    if (!clean) return;
    this.send({ type: 'chat', text: clean });
  }

  requestOpenRooms(game?: GameKey): void {
    this.send({ type: 'rooms_list', game: game || undefined });
  }

  // ----- REST reads -----
  async fetchCatalog(): Promise<LiveStats | null> {
    try {
      const r = await fetch('/api/catalog');
      const d = await r.json();
      if (d.ok) {
        this.stats = d;
        return d;
      }
    } catch {}
    return null;
  }

  async fetchProfile(): Promise<ProfileData | null> {
    try {
      const r = await fetch('/api/profile', {
        headers: { Authorization: `Bearer ${this.token}` },
      });
      const d = await r.json();
      return d.ok ? d.profile : null;
    } catch {
      return null;
    }
  }

  async fetchLeaderboard(
    game: string,
    scope: 'global' | 'group',
  ): Promise<{ title: string; rows: LeaderboardRow[]; you: LeaderboardRow | null } | null> {
    try {
      const r = await fetch(
        `/api/leaderboard?game=${encodeURIComponent(game)}&scope=${encodeURIComponent(scope)}`,
        { headers: { Authorization: `Bearer ${this.token}` } },
      );
      const d = await r.json();
      return d.ok ? { title: d.title, rows: d.rows || [], you: d.you || null } : null;
    } catch {
      return null;
    }
  }

  // ----- User Account Hub -----
  async fetchMyHub(): Promise<UserHubData | null> {
    try {
      const r = await fetch('/api/me/hub', {
        headers: { Authorization: `Bearer ${this.token}` },
      });
      const d = await r.json();
      return d.ok ? (d as UserHubData) : null;
    } catch {
      return null;
    }
  }

  async setMyPersona(key: string): Promise<boolean> {
    try {
      const r = await fetch('/api/me/persona', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` },
        body: JSON.stringify({ key }),
      });
      const d = await r.json();
      return Boolean(d.ok);
    } catch {
      return false;
    }
  }

  async setMyModel(profileId: string): Promise<{ ok: boolean; error?: string }> {
    try {
      const r = await fetch('/api/me/model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` },
        body: JSON.stringify({ profile_id: profileId }),
      });
      return await r.json();
    } catch {
      return { ok: false, error: 'network' };
    }
  }

  async redeemMyCode(code: string): Promise<{ ok: boolean; message?: string }> {
    try {
      const r = await fetch('/api/me/redeem', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` },
        body: JSON.stringify({ code }),
      });
      return await r.json();
    } catch {
      return { ok: false, message: 'خطا در اتصال به سرور' };
    }
  }

  async completeMyTodo(todoId: number): Promise<boolean> {
    try {
      const r = await fetch(`/api/me/todo/${todoId}/done`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${this.token}` },
      });
      const d = await r.json();
      return Boolean(d.ok);
    } catch {
      return false;
    }
  }

  async deleteMyFact(idx: number): Promise<boolean> {
    try {
      const r = await fetch(`/api/me/fact/${idx}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${this.token}` },
      });
      const d = await r.json();
      return Boolean(d.ok);
    } catch {
      return false;
    }
  }

  // ----- Owner Web Admin Dashboard -----
  async fetchAdminOverview(): Promise<AdminOverviewData | null> {
    try {
      const r = await fetch('/api/admin/overview', {
        headers: { Authorization: `Bearer ${this.token}` },
      });
      const d = await r.json();
      return d.ok ? (d as AdminOverviewData) : null;
    } catch {
      return null;
    }
  }

  async adminPost(path: string, body: Record<string, unknown> = {}): Promise<any> {
    try {
      const r = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` },
        body: JSON.stringify(body),
      });
      return await r.json();
    } catch {
      return { ok: false, error: 'network' };
    }
  }

  private clearTimers(): void {
    if (this.retryTimer) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.pongTimer) {
      clearTimeout(this.pongTimer);
      this.pongTimer = null;
    }
  }

  dispose(): void {
    this.disposed = true;
    this.clearTimers();
    if (this.onVisibilityBound && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.onVisibilityBound);
      this.onVisibilityBound = null;
    }
    if (this.onOnlineBound && typeof window !== 'undefined') {
      window.removeEventListener('online', this.onOnlineBound);
      this.onOnlineBound = null;
    }
    this.ws?.close();
    this.ws = null;
  }
}

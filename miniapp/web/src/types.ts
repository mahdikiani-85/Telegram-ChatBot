export type GameKey = 'chess' | 'hokm' | 'connect4' | 'xo' | 'billiards' | 'ludo' | 'snakes';

export interface UserInfo {
  id: number;
  name: string;
  scope: string;
  scope_title: string;
  guest: boolean;
  is_owner?: boolean;
}

export interface UserHubData {
  vip: {
    active: boolean;
    permanent: boolean;
    remaining_seconds: number;
    status_label: string;
  };
  quota: {
    chat_used: number;
    chat_limit: number;
    chat_bonus: number;
  };
  referrals: {
    total: number;
    into_cycle: number;
    needed: number;
    every_n: number;
    vip_days: number;
    link: string;
  };
  persona: {
    active: string;
    options: { key: string; emoji: string; title: string; short_desc: string }[];
  };
  models: {
    active_id: string;
    global_model: string;
    items: { id: string; name: string; model: string; access: string; locked: boolean }[];
  };
  todos: { id: number; text: string; priority: string; category: string; deadline: string }[];
  reminders: { id: number; text: string; trigger: string; recurrence: string }[];
  facts: string[];
}

export interface AdminOverviewData {
  uptime_s: number;
  maintenance: boolean;
  stars_enabled: boolean;
  kpis: {
    arena_online: number;
    arena_rooms: number;
    vip_count: number;
    stars_total: number;
    stars_orders: number;
    referrals_total: number;
    handled: number;
    llm_errors: number;
    llm_failovers: number;
  };
  activity: Record<string, { users: number; groups: number }>;
  daily_msgs: { day: string; count: number }[];
  usage: {
    today: { requests: number; prompt_tokens: number; completion_tokens: number };
    window: { requests: number; prompt_tokens: number; completion_tokens: number };
    est_usd_today?: number;
    est_usd_window?: number;
    by_model: { model: string; requests: number; tokens: number }[];
    by_feature: { feature: string; requests: number; tokens: number }[];
  };
  fsub?: {
    enabled: boolean;
    scope: 'private' | 'all' | string;
    channels: { chat_id: string; title: string; url: string }[];
  };
  llm: {
    chat_model: string;
    vision_model: string;
    fallback: { chat_base: string; chat_model: string } | null;
    active_ids: { chat: string; vision: string; fallback: string };
    profiles: { id: string; name: string; model: string; host: string; masked_key: string; access: string }[];
  };
  features: { key: string; label: string; enabled: boolean }[];
  codes: { code: string; vip_days: number; max_uses: number; used_count: number }[];
  audit: { id: number; admin_id: number; action: string; target: string; result: string; created_at: string }[];
}

export interface CatalogMode {
  id: string;
  label: string;
  options: Record<string, unknown>;
}

export interface CatalogMapOption {
  id: string;
  title: string;
  subtitle?: string;
}

export interface CatalogGame {
  key: GameKey;
  title: string;
  subtitle: string;
  players: string;
  accent: 'emerald' | 'amber' | 'rose' | 'sky';
  modes: CatalogMode[];
  maps?: CatalogMapOption[];
}

export interface LiveStats {
  online: number;
  open_rooms: number;
  playing_by_game: Record<string, number>;
  catalog: CatalogGame[];
}

export interface SeatInfo {
  seat: number;
  user_id: number | null;
  name: string;
  bot: boolean;
  level: number | null;
  connected: boolean;
  left?: boolean;
  rating: number;
}

export interface GameResult {
  winners: number[];
  draw: boolean;
  reason: string;
  summary: string;
  extra?: Record<string, unknown>;
}

export interface RatingDelta {
  before: number;
  after: number;
  delta: number;
}

export interface ChatMessage {
  id: number;
  room_id: string;
  user_id: number;
  seat: number | null;
  name: string;
  text: string;
  ts: number;
}

export interface RoomSnapshot {
  id: string;
  code: string;
  game: GameKey;
  seats_count: number;
  options: Record<string, unknown>;
  host_id: number;
  public: boolean;
  invite_sent?: boolean;
  status: 'waiting' | 'playing' | 'finished';
  vs_bot: boolean;
  you_seat: number | null;
  spectator: boolean;
  spectators: number;
  seats: (SeatInfo | null)[];
  turn_ms: number | null;
  turn_total_ms: number | null;
  version: number;
  state: any;
  result: GameResult | null;
  rematch_votes: number[];
  rating_deltas: Record<string, RatingDelta>;
  chat?: ChatMessage[];
  /** Local timestamp (performance.now()) when this snapshot arrived */
  _receivedAt?: number;
}

export interface OpenRoomItem {
  id: string;
  code: string;
  game: GameKey;
  options: Record<string, unknown>;
  have: number;
  need: number;
  host: string;
}

export interface QueueState {
  status: 'idle' | 'searching';
  game?: GameKey;
  options?: Record<string, unknown>;
  have?: number;
  need?: number;
}

export interface EmoteEvent {
  id: number;
  room_id: string;
  seat: number;
  name: string;
  emote: string;
}

// ----- Game-specific state shapes -----

export interface ChessState {
  fen: string;
  turn: 0 | 1;
  color: 0 | 1 | null;
  last: [string, string] | null;
  check: string | null;
  legal: Record<string, string[]>;
  san: string[];
  clock: {
    ms: [number, number];
    running: 0 | 1 | null;
    base: number;
    inc: number;
  } | null;
  first_move_ms: number | null;
  draw_offer: 0 | 1 | null;
  can_undo: boolean;
  phase: 'play' | 'over';
}

export interface HokmState {
  mode: 2 | 3 | 4;
  phase: 'ceremony' | 'trump' | 'draft' | 'play' | 'trick_end' | 'hand_end' | 'over';
  hand_no: number;
  hakem: number | null;
  trump: 'S' | 'H' | 'D' | 'C' | null;
  ceremony: { seat: number; card: string }[];
  hand: string[];
  hand_counts: number[];
  legal: string[];
  turn: number | null;
  leader: number | null;
  led_suit: 'S' | 'H' | 'D' | 'C' | null;
  trick: { seat: number; card: string }[];
  trick_winner: number | null;
  last_trick: { cards: { seat: number; card: string }[]; winner: number } | null;
  tricks: number[];
  team_tricks: number[];
  scores: number[];
  target: number;
  teams: number[][];
  draft: {
    drafter: number;
    turn_no: number;
    of: number;
    stock: number;
    offer: string | null;
    received: string | null;
  } | null;
  last_hand: {
    winners: number[];
    team: number | null;
    points: number;
    kot: boolean;
    hakem_kot: boolean;
    draw: boolean;
    tricks: number[];
  } | null;
  played: string[];
}

export interface Connect4State {
  phase: 'play' | 'round_end' | 'over';
  turn: 0 | 1 | null;
  round: number;
  wins: [number, number];
  draws: number;
  need: number;
  starter: 0 | 1;
  round_winner: 0 | 1 | null;
  cells: (0 | 1 | null)[];
  heights: number[];
  last: number | null;
  line: number[] | null;
}

export interface XOState {
  phase: 'play' | 'round_end' | 'over';
  mode: 'classic' | 'infinite';
  turn: 0 | 1 | null;
  round: number;
  wins: [number, number];
  draws: number;
  need: number;
  starter: 0 | 1;
  round_winner: 0 | 1 | null;
  board: (0 | 1 | null)[];
  order: [number[], number[]];
  line: [number, number, number] | null;
  last: number | null;
  fading: number | null;
}

export interface SnakesMoveEvent {
  kind: 'ladder' | 'snake' | 'shield_block' | 'special';
  from?: number;
  to?: number;
  at?: number;
  snake_to?: number;
  tile?: 'shield' | 'shield_boost' | 'extra_roll' | 'apple' | 'curse' | 'curse_self_boost';
  target_seat?: number;
  steps?: number[];
}

export interface SnakesState {
  map: string;
  map_title: string;
  theme: 'checker' | 'parchment' | 'tower';
  phase: 'roll' | 'animating' | 'over';
  turn: number | null;
  positions: number[];
  shields: boolean[];
  ladders: [number, number][];
  snakes: [number, number][];
  specials: Record<string, 'shield' | 'extra_roll' | 'curse' | 'apple'>;
  last_move: {
    seq: number;
    seat: number;
    dice: number;
    from: number;
    steps: number[];
    events: SnakesMoveEvent[];
    to: number;
    bounced: boolean;
    bonus_reason: 'six' | 'extra_roll' | null;
  } | null;
  move_seq: number;
  can_roll: boolean;
}

export interface LudoTileCoord {
  x: number;
  y: number;
  kind?: 'normal' | 'safe' | 'start' | 'portal' | 'boost' | 'trap' | 'home';
  color?: number;
  portal_to?: number;
}

export interface LudoState {
  map: string;
  map_title: string;
  layout: 'classic' | 'graveyard' | 'express';
  phase: 'roll' | 'choose' | 'animating' | 'over';
  turn: number | null;
  dice: number | null;
  pawns_per_player: number;
  track_len: number;
  home_entry_prog: number;
  home_len: number;
  finish_prog: number;
  pawns: number[][];
  safe_indices: number[];
  special_tiles: Record<string, { kind: 'portal' | 'boost' | 'trap'; delta?: number }>;
  start_offsets: number[];
  slot_colors: number[];
  legal_pawns: number[];
  can_roll: boolean;
  consecutive_sixes: number;
  move_seq: number;
  last_event: {
    seq: number;
    type: 'roll' | 'move' | 'no_move' | 'three_sixes';
    seat: number;
    dice: number;
    pawn?: number;
    from_prog?: number;
    to_prog?: number;
    steps?: number[];
    captured?: { seat: number; pawn: number; track_idx: number }[];
    special?: { kind: 'portal' | 'boost' | 'trap'; from_prog: number; to_prog: number } | null;
    bonus_reason?: 'six' | 'capture' | 'home' | null;
  } | null;
  finished_counts: number[];
}

export interface BilliardBall {
  id: number; // 0 = cue, 1..7 = solids, 8 = black, 9..15 = stripes
  x: number;
  y: number;
  potted: boolean;
}

export interface BilliardReplayEvent {
  t: number;
  kind: 'ball' | 'rail' | 'pocket';
  a: number;
  b?: number;
  speed?: number;
  pocket?: number;
}

export interface BilliardShotReplay {
  seq: number;
  seat: number;
  angle: number;
  power: number;
  spin_x: number;
  spin_y: number;
  duration: number;
  /** Compact sampled frames: [t, ...flat(id, x, y)] */
  frames: number[][];
  events: BilliardReplayEvent[];
  potted: number[];
  foul: string | null;
  assigned_groups: (null | 'solid' | 'stripe')[];
}

export interface BilliardsState {
  map: string;
  map_title: string;
  theme: 'shinigami' | 'kira' | 'detective' | 'ryuk';
  table_w: number;
  table_h: number;
  ball_r: number;
  pocket_r: number;
  pockets: [number, number][];
  phase: 'break' | 'aim' | 'ball_in_hand' | 'animating' | 'over';
  turn: 0 | 1 | null;
  is_break: boolean;
  groups: (null | 'solid' | 'stripe')[];
  balls: BilliardBall[];
  potted_order: number[];
  shot_seq: number;
  last_shot: BilliardShotReplay | null;
  foul_reason: string | null;
  notice: string;
  can_act: boolean;
  cue_choices: string[];
}

export interface LeaderboardRow {
  rank: number;
  user_id: number;
  name: string;
  rating: number;
  tier: string;
  tier_label: string;
  played: number;
  wins: number;
}

export interface ProfileData {
  user_id: number;
  name: string;
  badges?: { id: string; emoji: string; label: string }[];
  totals: {
    played: number;
    wins: number;
    losses: number;
    draws: number;
    best_streak: number;
  };
  games: Record<
    string,
    {
      rating: number;
      peak: number;
      tier: string;
      tier_label: string;
      played: number;
      wins: number;
      losses: number;
      draws: number;
      streak: number;
      best_streak: number;
    }
  >;
  recent: {
    id: number;
    game: GameKey;
    outcome: 'win' | 'loss' | 'draw';
    reason: string;
    summary: string;
    players: { seat: number; user_id: number | null; name: string; bot: boolean }[];
    duration_s: number;
    finished_at: number;
  }[];
}

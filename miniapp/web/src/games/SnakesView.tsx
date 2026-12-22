/**
 * Death Note Gothic Snakes & Ladders View — Hand-Sculpted Overhaul (Zero Emojis).
 * Modeled directly after Reference Images #6 & #7:
 * - Variable-width tapered Horned Shinigami Dragon-Serpents with dorsal spine fins & ventral scales
 * - Riveted dark-oak & barbed-iron gothic ladders with cast shadows
 * - Weathered antique parchment & obsidian tiles with faint notebook script & Nano Banana Ryuk Apple crest
 * - Organic dripping melted Wax-Seal player counters & pure forged-vector Death Note special sigils
 */
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { EmoteEvent, RoomSnapshot, SnakesMoveEvent, SnakesState } from '../types';
import { toFa } from '../lib/format';
import { EmoteIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { isReducedMotion, triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar } from '../components/GameHeader';
import { GothicCorners } from '../components/GothicAtmosphere';
import { GothicDice } from '../components/GothicDice';
import {
  MiniSigil,
  SigilAppleG,
  SigilFeatherG,
  SigilGrimoireG,
  SigilShieldG,
} from '../components/GothicGameSigils';
import ryukAppleUrl from '../assets/snakes/ryuk_apple.webp';
import bgParchmentUrl from '../assets/snakes/bg_parchment.webp';
import bgTowerUrl from '../assets/snakes/bg_tower.webp';

interface SnakesViewProps {
  room: RoomSnapshot;
  onAction: (action: Record<string, unknown>) => void;
  onEmote: (emote: string) => void;
  lastEmote: EmoteEvent | null;
}

const SEAT_STYLES = [
  { name: 'زرشکی', waxHi: '#f87171', waxMid: '#b91c1c', waxLo: '#450a0a', stamp: '#fecaca', glyph: 'I' },
  { name: 'مهتابی', waxHi: '#93c5fd', waxMid: '#1d4ed8', waxLo: '#172554', stamp: '#dbeafe', glyph: 'II' },
  { name: 'طلایی', waxHi: '#fde68a', waxMid: '#b48224', waxLo: '#422c07', stamp: '#fef3c7', glyph: 'III' },
  { name: 'شینیگامی', waxHi: '#d8b4fe', waxMid: '#7e22ce', waxLo: '#2e1065', stamp: '#f3e8ff', glyph: 'IV' },
];

// Rich muted antique stained parchment palette (Reference #6)
const PARCHMENT_PALETTE = [
  '#632c30',
  '#2c4657',
  '#354d3c',
  '#665232',
  '#4a3456',
];

const SPECIAL_COLORS: Record<string, string> = {
  shield: '#60a5fa',
  extra_roll: '#fbbf24',
  curse: '#f87171',
  apple: '#ef4444',
};

// Organic melted wax-seal drip perimeter path (r ~ 26)
const WAX_DRIP_PATH =
  'M 0 -27 C 8 -28 14 -23 20 -20 C 26 -17 28 -8 26 0 C 25 7 28 14 22 20 C 16 26 9 25 1 28 C -7 29 -14 24 -20 20 C -27 15 -28 6 -26 -2 C -25 -10 -27 -17 -20 -22 C -14 -27 -7 -26 0 -27 Z';

const CELL_SIZE = 100;

function cellCenter(cell: number): { x: number; y: number } {
  const c = Math.max(1, Math.min(100, cell));
  const idx = c - 1;
  const rowFromBottom = Math.floor(idx / 10);
  const offset = idx % 10;
  const col = rowFromBottom % 2 === 0 ? offset : 9 - offset;
  const row = 9 - rowFromBottom;
  return {
    x: col * CELL_SIZE + CELL_SIZE / 2,
    y: row * CELL_SIZE + CELL_SIZE / 2,
  };
}

interface SerpentGeometry {
  from: number;
  to: number;
  idx: number;
  bodyPolygon: string;
  bellyPath: string;
  spinesPath: string;
  head: { x: number; y: number };
  headAngleDeg: number;
}

/**
 * Sample a multi-bend S-curve cubic Bezier from `fromCell` (head) to `toCell` (tail)
 * and construct a tapered dragon-serpent polygon ribbon + dorsal spine fins!
 */
function buildDragonSerpent(fromCell: number, toCell: number, idx: number): SerpentGeometry {
  const p0 = cellCenter(fromCell);
  const p3 = cellCenter(toCell);
  const dx = p3.x - p0.x;
  const dy = p3.y - p0.y;
  const len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len;
  const ny = dx / len;
  const sign = idx % 2 === 0 ? 1 : -1;
  const amp = Math.min(96, Math.max(46, len * 0.25)) * sign;

  const p1 = { x: p0.x + dx * 0.26 + nx * amp, y: p0.y + dy * 0.26 + ny * amp };
  const p2 = { x: p0.x + dx * 0.74 - nx * amp, y: p0.y + dy * 0.74 - ny * amp };

  const evalPt = (t: number) => {
    const u = 1 - t;
    const tt = t * t;
    const uu = u * u;
    const uuu = uu * u;
    const ttt = tt * t;
    return {
      x: uuu * p0.x + 3 * uu * t * p1.x + 3 * u * tt * p2.x + ttt * p3.x,
      y: uuu * p0.y + 3 * uu * t * p1.y + 3 * u * tt * p2.y + ttt * p3.y,
    };
  };

  const N = 40;
  const pts: { x: number; y: number; nx: number; ny: number; w: number }[] = [];
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    const cur = evalPt(t);
    const nxt = evalPt(Math.min(1, t + 0.015));
    const prv = evalPt(Math.max(0, t - 0.015));
    const tx = nxt.x - prv.x;
    const ty = nxt.y - prv.y;
    const tl = Math.hypot(tx, ty) || 1;
    // Taper profile: muscular neck (10px) -> thick dragon belly (14.5px at t=0.25) -> razor whip tail (1.4px)
    const w =
      t < 0.22
        ? 10.5 + (t / 0.22) * 4.2
        : 14.7 * Math.pow(1 - (t - 0.22) / 0.78, 1.28) + 1.3;
    pts.push({ x: cur.x, y: cur.y, nx: -ty / tl, ny: tx / tl, w });
  }

  const leftPts: string[] = [];
  const rightPts: string[] = [];
  const bellyPts: string[] = [];
  const spines: string[] = [];

  for (let i = 0; i <= N; i++) {
    const p = pts[i];
    leftPts.push(`${(p.x + p.nx * p.w).toFixed(1)},${(p.y + p.ny * p.w).toFixed(1)}`);
    rightPts.unshift(`${(p.x - p.nx * p.w).toFixed(1)},${(p.y - p.ny * p.w).toFixed(1)}`);
    bellyPts.push(`${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`);

    // Dorsal dragon spine fins along outer ridge every 2 samples
    if (i >= 3 && i <= N - 6 && i % 2 === 1) {
      const finSide = sign;
      const bx1 = p.x + p.nx * (p.w * 0.85) * finSide;
      const by1 = p.y + p.ny * (p.w * 0.85) * finSide;
      const prev = pts[i - 1];
      const next = pts[i + 1];
      const spikeLen = p.w * 0.78;
      // Swept backward toward tail
      const sx = p.x + p.nx * (p.w + spikeLen) * finSide + (next.x - prev.x) * 0.32;
      const sy = p.y + p.ny * (p.w + spikeLen) * finSide + (next.y - prev.y) * 0.32;
      const bx2 = next.x + next.nx * (next.w * 0.85) * finSide;
      const by2 = next.y + next.ny * (next.w * 0.85) * finSide;
      spines.push(`M ${bx1.toFixed(1)} ${by1.toFixed(1)} L ${sx.toFixed(1)} ${sy.toFixed(1)} L ${bx2.toFixed(1)} ${by2.toFixed(1)} Z`);
    }
  }

  // Head angle points opposite the body tangent at t=0 (facing outward from neck)
  const neckDirX = pts[0].x - pts[2].x;
  const neckDirY = pts[0].y - pts[2].y;
  const headAngleDeg = (Math.atan2(neckDirY, neckDirX) * 180) / Math.PI;

  return {
    from: fromCell,
    to: toCell,
    idx,
    bodyPolygon: [...leftPts, ...rightPts].join(' '),
    bellyPath: bellyPts.join(' '),
    spinesPath: spines.join(' '),
    head: p0,
    headAngleDeg,
  };
}

function formatEventHeadline(
  ev: SnakesMoveEvent,
  moverName: string,
  seats: RoomSnapshot['seats'],
): string {
  if (ev.kind === 'ladder') {
    return `${moverName} از نردبان ${toFa(ev.from || 0)} تا ${toFa(ev.to || 0)} صعود کرد`;
  }
  if (ev.kind === 'snake') {
    return `اژدهامار خانه ${toFa(ev.from || 0)}، ${moverName} را به ${toFa(ev.to || 0)} فرو کشید`;
  }
  if (ev.kind === 'shield_block') {
    return `سپر شینیگامی نیش مار خانه ${toFa(ev.at || 0)} را دفع کرد`;
  }
  if (ev.kind === 'special') {
    if (ev.tile === 'shield') return `${moverName} سپر شینیگامی ضد مار به دست آورد`;
    if (ev.tile === 'shield_boost') return `سپر تکراری تبدیل به ۲ خانه پیشروی شد`;
    if (ev.tile === 'extra_roll') return `پر شینیگامی: یک نوبت تاس اضافه برای ${moverName}`;
    if (ev.tile === 'apple') return `سیب ریوک: ${moverName} ۳ خانه به جلو جهید`;
    if (ev.tile === 'curse') {
      const targetName = ev.target_seat != null ? seats[ev.target_seat]?.name || 'حریف' : 'حریف';
      return `نفرین دفترچه: ${targetName} به خانه ${toFa(ev.to || 1)} عقب رانده شد`;
    }
    if (ev.tile === 'curse_self_boost') return `نفرین دفترچه به سود ${moverName} عمل کرد (+۲ خانه)`;
  }
  return '';
}

export function SnakesView({ room, onAction, onEmote, lastEmote }: SnakesViewProps) {
  const st = room.state as SnakesState;
  const mySeat = room.you_seat;
  const boardWrapRef = useRef<HTMLDivElement>(null);

  const [displayPos, setDisplayPos] = useState<number[]>(() => [...st.positions]);
  const [rolling, setRolling] = useState(false);
  const [banner, setBanner] = useState<string>('');
  const [activeJump, setActiveJump] = useState<{ kind: 'snake' | 'ladder'; from: number; to: number } | null>(null);
  const lastSeqRef = useRef<number>(st.move_seq || 0);
  const timersRef = useRef<number[]>([]);

  const clearTimers = () => {
    for (const id of timersRef.current) clearTimeout(id);
    timersRef.current = [];
  };

  useEffect(() => {
    clearTimers();
    setDisplayPos([...st.positions]);
    setRolling(false);
    setActiveJump(null);
    lastSeqRef.current = st.move_seq || 0;
  }, [room.id]);

  useEffect(() => {
    const mv = st.last_move;
    if (!mv || mv.seq === lastSeqRef.current) {
      if (!rolling) setDisplayPos([...st.positions]);
      return;
    }
    lastSeqRef.current = mv.seq;
    clearTimers();

    const moverName = room.seats[mv.seat]?.name || `بازیکن ${toFa(mv.seat + 1)}`;
    const reduced = isReducedMotion();

    sound.play('dice');
    haptic('tap');

    if (reduced) {
      setDisplayPos([...st.positions]);
      const evMsg =
        mv.events.length > 0
          ? formatEventHeadline(mv.events[mv.events.length - 1], moverName, room.seats)
          : `${moverName} تاس ${toFa(mv.dice)} آورد و به خانه ${toFa(mv.to)} رفت`;
      setBanner(evMsg);
      return;
    }

    setRolling(true);
    setActiveJump(null);
    setBanner(`${moverName} در حال پرتاب تاس...`);

    const schedule = (fn: () => void, ms: number) => {
      const id = window.setTimeout(fn, ms);
      timersRef.current.push(id);
    };

    let t = 400;
    schedule(() => {
      setRolling(false);
      setBanner(`${moverName} عدد ${toFa(mv.dice)} آورد`);
    }, t);

    for (let i = 0; i < mv.steps.length; i++) {
      const stepCell = mv.steps[i];
      t += 120;
      schedule(() => {
        sound.play('hop');
        setDisplayPos((prev) => {
          const next = [...prev];
          next[mv.seat] = stepCell;
          return next;
        });
      }, t);
    }

    for (const ev of mv.events) {
      t += 210;
      schedule(() => {
        const msg = formatEventHeadline(ev, moverName, room.seats);
        if (msg) setBanner(msg);

        if (ev.kind === 'ladder' && ev.from && ev.to) {
          sound.play('ladder');
          haptic('move');
          setActiveJump({ kind: 'ladder', from: ev.from, to: ev.to });
          setDisplayPos((prev) => {
            const next = [...prev];
            next[mv.seat] = ev.to!;
            return next;
          });
        } else if (ev.kind === 'snake' && ev.from && ev.to) {
          sound.play('snake');
          haptic('heavy');
          triggerBoardShake(boardWrapRef.current, 'medium');
          setActiveJump({ kind: 'snake', from: ev.from, to: ev.to });
          setDisplayPos((prev) => {
            const next = [...prev];
            next[mv.seat] = ev.to!;
            return next;
          });
        } else if (ev.kind === 'shield_block') {
          sound.play('shield');
          haptic('move');
          triggerBoardShake(boardWrapRef.current, 'small');
        } else if (ev.kind === 'special') {
          if (ev.tile === 'shield' || ev.tile === 'shield_boost') sound.play('shield');
          else if (ev.tile === 'curse' || ev.tile === 'curse_self_boost') {
            sound.play('curse');
            haptic('move');
            triggerBoardShake(boardWrapRef.current, 'small');
          } else sound.play('pop');

          if (ev.tile === 'curse' && ev.target_seat != null && ev.to != null) {
            setDisplayPos((prev) => {
              const next = [...prev];
              next[ev.target_seat!] = ev.to!;
              return next;
            });
          } else if (ev.to != null) {
            setDisplayPos((prev) => {
              const next = [...prev];
              next[mv.seat] = ev.to!;
              return next;
            });
          }
        }
      }, t);
      t += 310;
    }

    t += 250;
    schedule(() => {
      setActiveJump(null);
      setDisplayPos([...st.positions]);
      if (mv.bonus_reason === 'six') setBanner(`تاس ۶ — نوبت جایزه برای ${moverName}`);
      else if (mv.bonus_reason === 'extra_roll') setBanner(`پر شینیگامی — نوبت اضافه برای ${moverName}`);
    }, t);

    return () => clearTimers();
  }, [st.move_seq]);

  const serpentGeoms = useMemo(
    () => st.snakes.map(([h, t], idx) => buildDragonSerpent(h, t, idx)),
    [st.snakes],
  );

  const ladderGeoms = useMemo(
    () =>
      st.ladders.map(([b, top], idx) => {
        const p1 = cellCenter(b);
        const p2 = cellCenter(top);
        const dx = p2.x - p1.x;
        const dy = p2.y - p1.y;
        const len = Math.hypot(dx, dy) || 1;
        const nx = (-dy / len) * 15;
        const ny = (dx / len) * 15;
        const rungs = Math.max(4, Math.floor(len / 40));
        const rungLines: { x1: number; y1: number; x2: number; y2: number }[] = [];
        for (let r = 1; r < rungs; r++) {
          const frac = r / rungs;
          const rx = p1.x + dx * frac;
          const ry = p1.y + dy * frac;
          rungLines.push({ x1: rx - nx, y1: ry - ny, x2: rx + nx, y2: ry + ny });
        }
        return { from: b, to: top, p1, p2, nx, ny, rungLines, idx };
      }),
    [st.ladders],
  );

  const tokenCoords = useMemo(() => {
    const buckets: Record<number, number[]> = {};
    displayPos.forEach((cell, seat) => {
      if (cell > 0) (buckets[cell] ||= []).push(seat);
    });
    const out: { seat: number; x: number; y: number }[] = [];
    displayPos.forEach((cell, seat) => {
      if (cell <= 0) return;
      const center = cellCenter(cell);
      const group = buckets[cell] || [seat];
      const posIdx = group.indexOf(seat);
      let ox = 0;
      let oy = 0;
      if (group.length === 2) {
        ox = posIdx === 0 ? -18 : 18;
      } else if (group.length >= 3) {
        const offsets = [[-18, -16], [18, -16], [-18, 16], [18, 16]];
        [ox, oy] = offsets[posIdx % 4];
      }
      out.push({ seat, x: center.x + ox, y: center.y + oy });
    });
    return out;
  }, [displayPos]);

  const turnSeat = st.turn;
  const isMyTurn = mySeat !== null && st.can_roll && !rolling;
  const activeSeatName = turnSeat != null ? room.seats[turnSeat]?.name || '' : '';
  const themeBgUrl = st.theme === 'parchment' ? bgParchmentUrl : st.theme === 'tower' ? bgTowerUrl : '';

  // Rich gothic serpent palettes per theme (Ref #6 & #7)
  const serpentPalettes =
    st.theme === 'parchment'
      ? [
          { body: '#58336e', spine: '#a855f7', scale: '#d8b4fe' },
          { body: '#7f1d1d', spine: '#dc2626', scale: '#fca5a5' },
          { body: '#714e22', spine: '#ca8a04', scale: '#fde047' },
          { body: '#164e52', spine: '#0d9488', scale: '#99f6e4' },
        ]
      : st.theme === 'tower'
        ? [
            { body: '#69141b', spine: '#dc2626', scale: '#fca5a5' },
            { body: '#3b1c4a', spine: '#9333ea', scale: '#e9d5ff' },
            { body: '#451a14', spine: '#ea580c', scale: '#fdba74' },
          ]
        : [
            // Ref #7 Dark Shinigami Dragon-Serpent green-slate
            { body: '#273832', spine: '#4a635a', scale: '#94aba2' },
            { body: '#232e3a', spine: '#47596e', scale: '#94a8bd' },
            { body: '#2e2938', spine: '#594e6b', scale: '#a79bbd' },
          ];

  const handleRoll = () => {
    sound.unlock();
    if (!isMyTurn) return;
    onAction({ type: 'roll' });
  };

  const cells = useMemo(() => {
    const arr: { num: number; row: number; col: number; x: number; y: number }[] = [];
    for (let num = 1; num <= 100; num++) {
      const idx = num - 1;
      const rowFromBottom = Math.floor(idx / 10);
      const offset = idx % 10;
      const col = rowFromBottom % 2 === 0 ? offset : 9 - offset;
      const row = 9 - rowFromBottom;
      arr.push({ num, row, col, x: col * CELL_SIZE, y: row * CELL_SIZE });
    }
    return arr;
  }, []);

  return (
    <div class="board-game-layout">
      <div class="board-game-main">
        {/* Gothic Seat Roster */}
        <div class="snakes-roster">
          {room.seats.map((s, idx) => {
            if (!s) return null;
            const style = SEAT_STYLES[idx % SEAT_STYLES.length];
            const active = turnSeat === idx && st.phase !== 'over';
            const pos = displayPos[idx] || 0;
            const hasShield = st.shields[idx];
            const showEmote = lastEmote && lastEmote.seat === idx;
            return (
              <div
                key={idx}
                class={`snakes-seat-chip${active ? ' active' : ''}${idx === mySeat ? ' mine' : ''}`}
              >
                <span
                  class="snakes-seat-wax"
                  style={{
                    background: `radial-gradient(circle at 32% 28%, ${style.waxHi}, ${style.waxMid} 58%, ${style.waxLo})`,
                  }}
                >
                  {style.glyph}
                </span>
                <div class="snakes-seat-info">
                  <div class="snakes-seat-name">
                    <span>{s.name}</span>
                    {hasShield && (
                      <span class="shield-badge" title="سپر شینیگامی فعال">
                        <MiniSigil kind="shield" size={14} />
                      </span>
                    )}
                  </div>
                  <div class="snakes-seat-pos num">
                    {pos === 0 ? 'خارج صفحه' : `خانه ${toFa(pos)}`}
                  </div>
                </div>
                {showEmote && <span class="seat-emote-pop"><EmoteIcon emote={lastEmote.emote} size={18} /></span>}
              </div>
            );
          })}
        </div>

        <div class={`snakes-banner${isMyTurn ? ' my-turn' : ''}`}>
          {banner ||
            (st.phase === 'over'
              ? 'مسابقه به پایان رسید'
              : isMyTurn
                ? 'نوبت شماست — تاس استخوانی را پرتاب کنید'
                : `نوبت ${activeSeatName}...`)}
        </div>

        {/* Main 10x10 Gothic Board with Carved Frame */}
        <div
          ref={boardWrapRef}
          class={`snakes-board-wrap theme-${st.theme}`}
          style={themeBgUrl ? { backgroundImage: `url(${themeBgUrl})` } : undefined}
        >
          <GothicCorners variant="gold" size={24} />
          <svg
            viewBox="-18 -18 1036 1036"
            class="snakes-svg"
            direction="ltr"
            role="img"
            aria-label={`صفحه مار و پله - ${st.map_title}`}
          >
            <defs>
              <filter id="sn-shadow" x="-20%" y="-20%" width="145%" height="145%">
                <feDropShadow dx="0" dy="6" stdDeviation="4.5" flood-color="#000000" flood-opacity="0.72" />
              </filter>
              <radialGradient id="sn-parch-cell" cx="45%" cy="40%" r="72%">
                <stop offset="0%" stop-color="#ebe0ca" />
                <stop offset="68%" stop-color="#d6c6a7" />
                <stop offset="100%" stop-color="#b5a17e" />
              </radialGradient>
              <radialGradient id="sn-dark-cell" cx="50%" cy="50%" r="75%">
                <stop offset="0%" stop-color="#1d222c" />
                <stop offset="100%" stop-color="#0f1218" />
              </radialGradient>
              <linearGradient id="sn-oak-rail" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#9e7b4b" />
                <stop offset="50%" stop-color="#614626" />
                <stop offset="100%" stop-color="#2e1f0f" />
              </linearGradient>
              <linearGradient id="sn-iron-rail" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#cbd5e1" />
                <stop offset="50%" stop-color="#475569" />
                <stop offset="100%" stop-color="#1e293b" />
              </linearGradient>
            </defs>

            {/* Outer Forged Gothic Border */}
            <rect
              x="-14"
              y="-14"
              width="1028"
              height="1028"
              rx="10"
              fill="#141110"
              stroke="#8c734b"
              stroke-width="4"
            />

            {/* 1. 10x10 Weathered Tiles */}
            {cells.map((c) => {
              const isDark = (c.row + c.col) % 2 === 1;
              let fill = 'url(#sn-dark-cell)';
              let numFill = '#e8dcc4';
              if (st.theme === 'checker') {
                fill = isDark ? 'url(#sn-dark-cell)' : 'url(#sn-parch-cell)';
                numFill = isDark ? '#dfd2ba' : '#6e1419';
              } else if (st.theme === 'parchment') {
                fill = PARCHMENT_PALETTE[(c.row * 3 + c.col * 2) % PARCHMENT_PALETTE.length];
                numFill = '#f3ead8';
              } else {
                fill = isDark ? '#130e16' : '#261720';
                numFill = isDark ? '#d4b483' : '#fca5a5';
              }
              const specKey = st.specials[String(c.num)];

              return (
                <g key={c.num}>
                  <rect
                    x={c.x}
                    y={c.y}
                    width={CELL_SIZE}
                    height={CELL_SIZE}
                    fill={fill}
                    fill-opacity={st.theme === 'checker' ? 0.98 : 0.84}
                    stroke={st.theme === 'checker' ? '#090b0f' : '#221915'}
                    stroke-width="2.2"
                  />
                  {/* Faint Death Note notebook rule lines on select parchment squares (Ref #7) */}
                  {st.theme === 'checker' && !isDark && c.num % 7 === 0 && (
                    <g stroke="#5c4a32" stroke-opacity="0.24" stroke-width="1">
                      <line x1={c.x + 8} y1={c.y + 52} x2={c.x + 92} y2={c.y + 52} />
                      <line x1={c.x + 8} y1={c.y + 66} x2={c.x + 76} y2={c.y + 66} />
                      <line x1={c.x + 8} y1={c.y + 80} x2={c.x + 86} y2={c.y + 80} />
                    </g>
                  )}

                  {c.num !== 100 && (
                    <text
                      x={c.x + 11}
                      y={c.y + 29}
                      text-anchor="start"
                      direction="ltr"
                      fill={numFill}
                      fill-opacity="0.94"
                      font-size="23"
                      font-weight="800"
                      font-family="Vazirmatn, Georgia, serif"
                    >
                      {toFa(c.num)}
                    </text>
                  )}

                  {/* Forged Vector Death Note Special Tile Emblem (Zero Emojis!) */}
                  {specKey && (
                    <g transform={`translate(${c.x + 68}, ${c.y + 68})`}>
                      <circle
                        cx="0"
                        cy="0"
                        r="23"
                        fill="#0c0e14"
                        fill-opacity="0.86"
                        stroke={SPECIAL_COLORS[specKey] || '#eab308'}
                        stroke-width="2"
                      />
                      {specKey === 'shield' && <SigilShieldG />}
                      {specKey === 'extra_roll' && <SigilFeatherG />}
                      {specKey === 'curse' && <SigilGrimoireG />}
                      {specKey === 'apple' && <SigilAppleG />}
                    </g>
                  )}

                  {/* Square 100 Nano Banana Ryuk Apple Crest */}
                  {c.num === 100 && (
                    <g>
                      <rect
                        x={c.x + 2}
                        y={c.y + 2}
                        width={CELL_SIZE - 4}
                        height={CELL_SIZE - 4}
                        fill="#1c080c"
                        stroke="#dc2626"
                        stroke-width="3"
                      />
                      <image
                        href={ryukAppleUrl}
                        x={c.x + 5}
                        y={c.y + 3}
                        width={CELL_SIZE - 10}
                        height={CELL_SIZE - 10}
                      />
                      <text
                        x={c.x + 50}
                        y={c.y + 92}
                        text-anchor="middle"
                        direction="ltr"
                        fill="#fef08a"
                        font-size="18"
                        font-weight="900"
                        stroke="#000"
                        stroke-width="3.2"
                        paint-order="stroke"
                      >
                        ۱۰۰
                      </text>
                    </g>
                  )}
                </g>
              );
            })}

            {/* 2. Riveted Forged-Iron & Dark-Oak Ladders */}
            {ladderGeoms.map((l) => {
              const hi = activeJump?.kind === 'ladder' && activeJump.from === l.from;
              const railFill = st.theme === 'parchment' ? 'url(#sn-iron-rail)' : 'url(#sn-oak-rail)';
              return (
                <g key={`l-${l.from}`} filter="url(#sn-shadow)">
                  {/* Rungs + Iron Bindings */}
                  {l.rungLines.map((rg, ri) => (
                    <g key={ri}>
                      <line
                        x1={rg.x1}
                        y1={rg.y1}
                        x2={rg.x2}
                        y2={rg.y2}
                        stroke="#080a0e"
                        stroke-width="9.5"
                        stroke-linecap="round"
                      />
                      <line
                        x1={rg.x1}
                        y1={rg.y1}
                        x2={rg.x2}
                        y2={rg.y2}
                        stroke={hi ? '#fef08a' : '#b89762'}
                        stroke-width="6"
                        stroke-linecap="round"
                      />
                    </g>
                  ))}
                  {/* Left & Right Side Rails */}
                  {[-1, 1].map((side) => (
                    <g key={side}>
                      <line
                        x1={l.p1.x + side * l.nx}
                        y1={l.p1.y + side * l.ny}
                        x2={l.p2.x + side * l.nx}
                        y2={l.p2.y + side * l.ny}
                        stroke="#07090d"
                        stroke-width="12.5"
                        stroke-linecap="round"
                      />
                      <line
                        x1={l.p1.x + side * l.nx}
                        y1={l.p1.y + side * l.ny}
                        x2={l.p2.x + side * l.nx}
                        y2={l.p2.y + side * l.ny}
                        stroke={hi ? '#fde047' : railFill}
                        stroke-width="8.5"
                        stroke-linecap="round"
                      />
                    </g>
                  ))}
                  {/* Iron Rivets at Rung Joints */}
                  {l.rungLines.map((rg, ri) => (
                    <g key={`rv-${ri}`} fill="#e2e8f0">
                      <circle cx={rg.x1} cy={rg.y1} r="2.2" />
                      <circle cx={rg.x2} cy={rg.y2} r="2.2" />
                    </g>
                  ))}
                </g>
              );
            })}

            {/* 3. Sculpted Tapered Horned Shinigami Dragon-Serpents (Ref #7) */}
            {serpentGeoms.map((s) => {
              const hi = activeJump?.kind === 'snake' && activeJump.from === s.from;
              const pal = serpentPalettes[s.idx % serpentPalettes.length];
              return (
                <g key={`s-${s.from}`} filter="url(#sn-shadow)">
                  {/* Dorsal Dragon Spines */}
                  <path
                    d={s.spinesPath}
                    fill={hi ? '#f87171' : pal.spine}
                    stroke="#07090c"
                    stroke-width="1.4"
                    stroke-linejoin="round"
                  />
                  {/* Tapered Muscular Body Polygon */}
                  <polygon
                    points={s.bodyPolygon}
                    fill={hi ? '#b91c1c' : pal.body}
                    stroke="#06080b"
                    stroke-width="3.2"
                    stroke-linejoin="round"
                  />
                  {/* Overlapping Ventral Scales Ridge */}
                  <path
                    d={s.bellyPath}
                    fill="none"
                    stroke={pal.scale}
                    stroke-opacity="0.58"
                    stroke-width="5"
                    stroke-dasharray="5 7"
                    stroke-linecap="round"
                  />
                  {/* Sculpted Horned Shinigami Dragon Head */}
                  <g transform={`translate(${s.head.x}, ${s.head.y}) rotate(${s.headAngleDeg})`}>
                    {/* Forked Crimson Tongue */}
                    <path
                      d="M 18 0 L 31 0 L 37 -5 M 31 0 L 37 5"
                      stroke="#ef4444"
                      stroke-width="2.4"
                      fill="none"
                      stroke-linecap="round"
                    />
                    {/* Swept Backward Dragon Horns */}
                    <path
                      d="M -4 -9 C -14 -16 -22 -19 -28 -17 C -21 -12 -14 -9 -8 -5 Z"
                      fill={pal.scale}
                      stroke="#07090c"
                      stroke-width="1.6"
                    />
                    <path
                      d="M -4 9 C -14 16 -22 19 -28 17 C -21 12 -14 9 -8 5 Z"
                      fill={pal.scale}
                      stroke="#07090c"
                      stroke-width="1.6"
                    />
                    {/* Angular Dragon Skull Silhouette */}
                    <path
                      d="M -13 -11 L 4 -13 L 20 -5 L 22 0 L 20 5 L 4 13 L -13 11 L -8 0 Z"
                      fill={hi ? '#dc2626' : pal.body}
                      stroke="#06080b"
                      stroke-width="2.6"
                      stroke-linejoin="round"
                    />
                    {/* Armored Brow Ridges */}
                    <path d="M -3 -8 L 11 -5 M -3 8 L 11 5" stroke={pal.scale} stroke-width="1.6" stroke-linecap="round" />
                    {/* Glowing Red Shinigami Eyes */}
                    <ellipse cx="6" cy="-5.5" rx="3.4" ry="2.2" fill="#ef4444" />
                    <ellipse cx="6" cy="5.5" rx="3.4" ry="2.2" fill="#ef4444" />
                    <circle cx="7" cy="-5.5" r="1.1" fill="#fef08a" />
                    <circle cx="7" cy="5.5" r="1.1" fill="#fef08a" />
                  </g>
                </g>
              );
            })}

            {/* 4. Organic Melted Wax-Seal Player Counters (Ref #6) */}
            {tokenCoords.map((tk) => {
              const style = SEAT_STYLES[tk.seat % SEAT_STYLES.length];
              const isActive = turnSeat === tk.seat && st.phase !== 'over';
              return (
                <g
                  key={`tk-${tk.seat}`}
                  class="snakes-token-g"
                  style={{ transform: `translate(${tk.x}px, ${tk.y}px)` }}
                >
                  {isActive && (
                    <circle
                      cx="0"
                      cy="0"
                      r="34"
                      fill="none"
                      stroke={style.waxHi}
                      stroke-width="3.2"
                      stroke-dasharray="7 5"
                    />
                  )}
                  <path d={WAX_DRIP_PATH} transform="translate(0, 3.5)" fill="#000000" fill-opacity="0.6" />
                  <path
                    d={WAX_DRIP_PATH}
                    fill={style.waxMid}
                    stroke={style.waxLo}
                    stroke-width="2.6"
                  />
                  {/* Recessed Inner Wax Stamp Ring */}
                  <circle
                    cx="0"
                    cy="0"
                    r="17.5"
                    fill={style.waxLo}
                    fill-opacity="0.45"
                    stroke={style.waxHi}
                    stroke-width="2"
                  />
                  <text
                    x="0"
                    y="6.5"
                    text-anchor="middle"
                    direction="ltr"
                    fill={style.stamp}
                    font-size="17"
                    font-weight="900"
                    font-family="Georgia, serif"
                  >
                    {style.glyph}
                  </text>
                  {st.shields[tk.seat] && (
                    <g transform="translate(19, -18) scale(0.68)">
                      <SigilShieldG />
                    </g>
                  )}
                </g>
              );
            })}
          </svg>
        </div>

        {/* Bottom Action Dock: Bone Dice + Vector Sigil Legend */}
        <div class="board-action-dock">
          <GothicDice
            value={st.last_move?.dice ?? null}
            rolling={rolling}
            canRoll={isMyTurn}
            label="پرتاب تاس"
            size={60}
            onRoll={handleRoll}
          />
          <div class="snakes-legend">
            <span class="sigil-legend-item"><MiniSigil kind="shield" size={16} /> سپر ضد مار</span>
            <span class="sigil-legend-item"><MiniSigil kind="feather" size={16} /> تاس اضافه</span>
            <span class="sigil-legend-item"><MiniSigil kind="grimoire" size={16} /> نفرین حریف</span>
            <span class="sigil-legend-item"><MiniSigil kind="apple" size={16} /> سیب (+۳)</span>
          </div>
        </div>
      </div>

      <aside class="board-game-side">
        <div class="side-card">
          <GothicCorners variant="iron" size={16} />
          <div class="side-card-title">نقشه: {st.map_title}</div>
          <p class="side-card-desc">
            نردبان‌های آهنین شما را بالا می‌برند و اژدهامارهای شینیگامی به پایین می‌کشند. با گرفتن سپر از نیش مار مصون بمانید و زودتر به سیب خانه ۱۰۰ برسید.
          </p>
        </div>
        <EmoteBar onEmote={onEmote} disabled={room.spectator} />
      </aside>
    </div>
  );
}

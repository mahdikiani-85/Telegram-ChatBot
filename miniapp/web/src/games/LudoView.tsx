/**
 * Death Note Gothic Ludo View — Handcrafted Gothic Board Overhaul (Zero Emojis).
 * Modeled directly after Reference Images #4 & #5:
 * 1. Classic Gothic Cathedral (Ref #5): Aged parchment inner sanctuaries on crimson/emerald/sapphire/gold
 *    velvet quadrants, weathered parchment track slabs, forged 8-point safe stars, stained-glass crown shrine.
 * 2. Graveyard Winding Path (Ref #4): Cracked stone path slabs around a swirling multi-ring crimson abyss,
 *    wrought-iron cemetery fence & bare branches, raven feathers, and forged portal/gale/blood-trap runes.
 * 3. Kira's Express Board: Compact obsidian & parchment gothic cross with winged gale speed runes.
 */
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { EmoteEvent, LudoState, RoomSnapshot } from '../types';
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
  SigilCrownG,
  SigilGaleG,
  SigilPortalG,
  SigilSafeStarG,
  SigilTrapG,
} from '../components/GothicGameSigils';
import bgCathedralUrl from '../assets/ludo/bg_cathedral.webp';
import bgGraveyardUrl from '../assets/ludo/bg_graveyard.webp';

interface LudoViewProps {
  room: RoomSnapshot;
  onAction: (action: Record<string, unknown>) => void;
  onEmote: (emote: string) => void;
  lastEmote: EmoteEvent | null;
}

const COLOR_THEMES = [
  { key: 'red', label: 'زرشکی', main: '#991b1b', bright: '#ef4444', deep: '#2e0609', quad: '#5e141a', rim: '#fca5a5', gem: '#fecaca' },
  { key: 'green', label: 'زمردی', main: '#166534', bright: '#22c55e', deep: '#052312', quad: '#173d2a', rim: '#86efac', gem: '#dcfce7' },
  { key: 'gold', label: 'طلایی', main: '#a1711b', bright: '#eab308', deep: '#2e1e05', quad: '#61491d', rim: '#fde68a', gem: '#fef9c3' },
  { key: 'blue', label: 'کبالت', main: '#1e40af', bright: '#3b82f6', deep: '#0c193d', quad: '#193254', rim: '#93c5fd', gem: '#dbeafe' },
];

interface Point {
  x: number;
  y: number;
}

interface BoardGeometry {
  viewSize: number;
  tileSize: number;
  track: Point[];
  homeLanes: Point[][];
  bases: Point[][];
  finishTargets: Point[];
  quadrants?: { colorIdx: number; x: number; y: number; w: number; h: number }[];
  centerBox: { x: number; y: number; size: number };
}

function buildClassicGeometry(): BoardGeometry {
  const S = 1000;
  const U = S / 15;
  const pt = (c: number, r: number): Point => ({ x: (c + 0.5) * U, y: (r + 0.5) * U });
  // Direct grid-line coordinates (no +0.5 shift) so bases are mathematically centered inside 6x6 quadrants!
  const raw = (c: number, r: number): Point => ({ x: c * U, y: r * U });

  const trackCoords: [number, number][] = [
    [1, 6], [2, 6], [3, 6], [4, 6], [5, 6],
    [6, 5], [6, 4], [6, 3], [6, 2], [6, 1], [6, 0],
    [7, 0], [8, 0],
    [8, 1], [8, 2], [8, 3], [8, 4], [8, 5],
    [9, 6], [10, 6], [11, 6], [12, 6], [13, 6], [14, 6],
    [14, 7], [14, 8],
    [13, 8], [12, 8], [11, 8], [10, 8], [9, 8],
    [8, 9], [8, 10], [8, 11], [8, 12], [8, 13], [8, 14],
    [7, 14], [6, 14],
    [6, 13], [6, 12], [6, 11], [6, 10], [6, 9],
    [5, 8], [4, 8], [3, 8], [2, 8], [1, 8], [0, 8],
    [0, 7], [0, 6],
  ];

  const homeLanes: Point[][] = [
    [1, 2, 3, 4, 5].map((c) => pt(c, 7)),
    [1, 2, 3, 4, 5].map((r) => pt(7, r)),
    [13, 12, 11, 10, 9].map((c) => pt(c, 7)),
    [13, 12, 11, 10, 9].map((r) => pt(7, r)),
  ];

  // Quadrant 0..6 center = (3.0, 3.0); Quadrant 9..15 center = (12.0, 12.0) -> ±1.15 symmetric!
  const bases: Point[][] = [
    [raw(1.85, 1.85), raw(4.15, 1.85), raw(1.85, 4.15), raw(4.15, 4.15)],
    [raw(10.85, 1.85), raw(13.15, 1.85), raw(10.85, 4.15), raw(13.15, 4.15)],
    [raw(10.85, 10.85), raw(13.15, 10.85), raw(10.85, 13.15), raw(13.15, 13.15)],
    [raw(1.85, 10.85), raw(4.15, 10.85), raw(1.85, 13.15), raw(4.15, 13.15)],
  ];

  return {
    viewSize: S,
    tileSize: U,
    track: trackCoords.map(([c, r]) => pt(c, r)),
    homeLanes,
    bases,
    finishTargets: [raw(6.65, 7.5), raw(7.5, 6.65), raw(8.35, 7.5), raw(7.5, 8.35)],
    quadrants: [
      { colorIdx: 0, x: 0, y: 0, w: 6 * U, h: 6 * U },
      { colorIdx: 1, x: 9 * U, y: 0, w: 6 * U, h: 6 * U },
      { colorIdx: 2, x: 9 * U, y: 9 * U, w: 6 * U, h: 6 * U },
      { colorIdx: 3, x: 0, y: 9 * U, w: 6 * U, h: 6 * U },
    ],
    centerBox: { x: 6 * U, y: 6 * U, size: 3 * U },
  };
}

function buildExpressGeometry(): BoardGeometry {
  const S = 1000;
  const U = S / 11;
  const pt = (c: number, r: number): Point => ({ x: (c + 0.5) * U, y: (r + 0.5) * U });
  const raw = (c: number, r: number): Point => ({ x: c * U, y: r * U });

  const trackCoords: [number, number][] = [
    [1, 4], [2, 4], [3, 4],
    [4, 3], [4, 2], [4, 1], [4, 0],
    [5, 0], [6, 0],
    [6, 1], [6, 2], [6, 3],
    [7, 4], [8, 4], [9, 4], [10, 4],
    [10, 5], [10, 6],
    [9, 6], [8, 6], [7, 6],
    [6, 7], [6, 8], [6, 9], [6, 10],
    [5, 10], [4, 10],
    [4, 9], [4, 8], [4, 7],
    [3, 6], [2, 6], [1, 6], [0, 6],
    [0, 5], [0, 4],
  ];

  const homeLanes: Point[][] = [
    [1, 2, 3, 4].map((c) => pt(c, 5)),
    [1, 2, 3, 4].map((r) => pt(5, r)),
    [9, 8, 7, 6].map((c) => pt(c, 5)),
    [9, 8, 7, 6].map((r) => pt(5, r)),
  ];

  // Quadrant 0..4 center = (2.0, 2.0); Quadrant 7..11 center = (9.0, 9.0) -> exact symmetric triangle!
  const bases: Point[][] = [
    [raw(1.3, 1.48), raw(2.7, 1.48), raw(2.0, 2.66)],
    [raw(8.3, 1.48), raw(9.7, 1.48), raw(9.0, 2.66)],
    [raw(8.3, 8.48), raw(9.7, 8.48), raw(9.0, 9.66)],
    [raw(1.3, 8.48), raw(2.7, 8.48), raw(2.0, 9.66)],
  ];

  return {
    viewSize: S,
    tileSize: U,
    track: trackCoords.map(([c, r]) => pt(c, r)),
    homeLanes,
    bases,
    finishTargets: [raw(4.75, 5.5), raw(5.5, 4.75), raw(6.25, 5.5), raw(5.5, 6.25)],
    quadrants: [
      { colorIdx: 0, x: 0, y: 0, w: 4 * U, h: 4 * U },
      { colorIdx: 1, x: 7 * U, y: 0, w: 4 * U, h: 4 * U },
      { colorIdx: 2, x: 7 * U, y: 7 * U, w: 4 * U, h: 4 * U },
      { colorIdx: 3, x: 0, y: 7 * U, w: 4 * U, h: 4 * U },
    ],
    centerBox: { x: 4 * U, y: 4 * U, size: 3 * U },
  };
}

function buildGraveyardGeometry(): BoardGeometry {
  const S = 1000;
  const U = S / 12;
  const pt = (c: number, r: number): Point => ({ x: c * U, y: r * U });

  const q0: [number, number][] = [
    [1.45, 3.0],
    [2.35, 3.0],
    [3.0, 2.35],
    [3.0, 1.45],
    [3.95, 1.15],
    [4.95, 1.15],
    [6.0, 1.15],
    [7.05, 1.15],
    [8.05, 1.15],
    [9.0, 1.45],
  ];
  const rot90 = ([c, r]: [number, number]): [number, number] => [12 - r, c];
  const symTrack: [number, number][] = [];
  let cur = q0;
  for (let side = 0; side < 4; side++) {
    for (const pair of cur) symTrack.push(pair);
    cur = cur.map(rot90);
  }

  const homeLanes: Point[][] = [
    [pt(2.35, 6.0), pt(3.25, 6.0), pt(4.15, 6.0), pt(5.05, 6.0)],
    [pt(6.0, 2.35), pt(6.0, 3.25), pt(6.0, 4.15), pt(6.0, 5.05)],
    [pt(9.65, 6.0), pt(8.75, 6.0), pt(7.85, 6.0), pt(6.95, 6.0)],
    [pt(6.0, 9.65), pt(6.0, 8.75), pt(6.0, 7.85), pt(6.0, 6.95)],
  ];

  const bases: Point[][] = [
    [pt(1.05, 1.05), pt(2.0, 1.05), pt(1.05, 2.0)],
    [pt(10.95, 1.05), pt(10.0, 1.05), pt(10.95, 2.0)],
    [pt(10.95, 10.95), pt(10.0, 10.95), pt(10.95, 10.0)],
    [pt(1.05, 10.95), pt(2.0, 10.95), pt(1.05, 10.0)],
  ];

  return {
    viewSize: S,
    tileSize: U * 0.82,
    track: symTrack.map(([c, r]) => pt(c, r)),
    homeLanes,
    bases,
    finishTargets: [pt(5.6, 6.0), pt(6.0, 5.6), pt(6.4, 6.0), pt(6.0, 6.4)],
    centerBox: { x: 4.5 * U, y: 4.5 * U, size: 3.0 * U },
  };
}

function getPawnCoord(
  geom: BoardGeometry,
  st: LudoState,
  seat: number,
  pawnIdx: number,
  prog: number,
): Point {
  const colorIdx = st.slot_colors[seat] ?? seat;
  if (prog < 0) return geom.bases[colorIdx][pawnIdx % geom.bases[colorIdx].length];
  if (prog >= st.finish_prog) return geom.finishTargets[colorIdx];
  if (prog >= st.home_entry_prog) {
    const laneIdx = Math.min(geom.homeLanes[colorIdx].length - 1, prog - st.home_entry_prog);
    return geom.homeLanes[colorIdx][laneIdx];
  }
  const tIdx = (st.start_offsets[seat] + prog) % st.track_len;
  return geom.track[tIdx % geom.track.length];
}

export function LudoView({ room, onAction, onEmote, lastEmote }: LudoViewProps) {
  const st = room.state as LudoState;
  const mySeat = room.you_seat;
  const boardWrapRef = useRef<HTMLDivElement>(null);

  const [displayPawns, setDisplayPawns] = useState<number[][]>(() => st.pawns.map((a) => [...a]));
  const [rolling, setRolling] = useState(false);
  const [banner, setBanner] = useState('');
  const lastSeqRef = useRef<number>(st.move_seq || 0);
  const timersRef = useRef<number[]>([]);

  const geom = useMemo(() => {
    if (st.layout === 'graveyard') return buildGraveyardGeometry();
    if (st.layout === 'express') return buildExpressGeometry();
    return buildClassicGeometry();
  }, [st.layout]);

  const clearTimers = () => {
    for (const id of timersRef.current) clearTimeout(id);
    timersRef.current = [];
  };

  useEffect(() => {
    clearTimers();
    setDisplayPawns(st.pawns.map((a) => [...a]));
    setRolling(false);
    lastSeqRef.current = st.move_seq || 0;
  }, [room.id]);

  useEffect(() => {
    const ev = st.last_event;
    if (!ev || ev.seq === lastSeqRef.current) {
      if (!rolling) setDisplayPawns(st.pawns.map((a) => [...a]));
      return;
    }
    lastSeqRef.current = ev.seq;
    clearTimers();

    const moverName = room.seats[ev.seat]?.name || `بازیکن ${toFa(ev.seat + 1)}`;
    const reduced = isReducedMotion();

    const schedule = (fn: () => void, ms: number) => {
      const id = window.setTimeout(fn, ms);
      timersRef.current.push(id);
    };

    if (ev.type === 'roll' || ev.type === 'no_move' || ev.type === 'three_sixes') {
      sound.play('dice');
      haptic('tap');
      if (!reduced) {
        setRolling(true);
        setBanner(`${moverName} در حال پرتاب تاس...`);
        schedule(() => {
          setRolling(false);
          if (ev.type === 'three_sixes') {
            sound.play('error');
            triggerBoardShake(boardWrapRef.current, 'small');
            setBanner(`سه ۶ پیاپی — نوبت ${moverName} سوخت`);
          } else if (ev.type === 'no_move') {
            setBanner(`${moverName} عدد ${toFa(ev.dice)} آورد · حرکت مجازی وجود ندارد`);
          } else {
            setBanner(`${moverName} عدد ${toFa(ev.dice)} آورد`);
          }
        }, 350);
      } else {
        setBanner(
          ev.type === 'three_sixes'
            ? `سه ۶ پیاپی — نوبت ${moverName} سوخت`
            : `${moverName} عدد ${toFa(ev.dice)} آورد`,
        );
      }
      setDisplayPawns(st.pawns.map((a) => [...a]));
      return;
    }

    if (ev.type === 'move' && ev.pawn != null && ev.steps) {
      if (reduced) {
        setDisplayPawns(st.pawns.map((a) => [...a]));
        if (ev.captured && ev.captured.length > 0) {
          sound.play('capture');
          setBanner(`${moverName} مهره حریف را زد — نوبت جایزه`);
        } else if (ev.special) {
          sound.play(ev.special.kind === 'portal' ? 'portal' : ev.special.kind === 'trap' ? 'curse' : 'pop');
        }
        return;
      }

      let t = 0;
      for (const stepProg of ev.steps) {
        t += 105;
        schedule(() => {
          sound.play('hop');
          setDisplayPawns((prev) => {
            const next = prev.map((row) => [...row]);
            next[ev.seat][ev.pawn!] = stepProg;
            return next;
          });
        }, t);
      }

      if (ev.special) {
        t += 170;
        schedule(() => {
          if (ev.special!.kind === 'portal') {
            sound.play('portal');
            setBanner(`پورتال ارواح — ${moverName} ۶ خانه جلو جهید`);
          } else if (ev.special!.kind === 'boost') {
            sound.play('ladder');
            setBanner(`جهش باد — ${moverName} ۳ خانه پیشروی کرد`);
          } else {
            sound.play('curse');
            triggerBoardShake(boardWrapRef.current, 'small');
            setBanner(`تله نفرین — ${moverName} ۳ خانه عقب رفت`);
          }
          setDisplayPawns((prev) => {
            const next = prev.map((row) => [...row]);
            next[ev.seat][ev.pawn!] = ev.special!.to_prog;
            return next;
          });
        }, t);
      }

      t += 170;
      schedule(() => {
        setDisplayPawns(st.pawns.map((a) => [...a]));
        if (ev.captured && ev.captured.length > 0) {
          sound.play('capture');
          haptic('heavy');
          triggerBoardShake(boardWrapRef.current, 'medium');
          setBanner(`${moverName} مهره حریف را شکار کرد — نوبت جایزه`);
        } else if (ev.bonus_reason === 'home') {
          sound.play('ruff');
          haptic('success');
          setBanner(`مهره ${moverName} وارد تالار تاج شد — نوبت جایزه`);
        } else if (ev.bonus_reason === 'six') {
          setBanner(`تاس ۶ — نوبت جایزه برای ${moverName}`);
        }
      }, t);
    }

    return () => clearTimers();
  }, [st.move_seq]);

  useEffect(() => {
    if (
      mySeat === null ||
      st.phase !== 'choose' ||
      st.turn !== mySeat ||
      rolling ||
      st.legal_pawns.length === 0
    ) {
      return;
    }
    const distinctProgs = new Set(st.legal_pawns.map((idx) => st.pawns[mySeat][idx]));
    if (st.legal_pawns.length === 1 || distinctProgs.size === 1) {
      const onlyPawn = st.legal_pawns[0];
      const id = window.setTimeout(() => {
        onAction({ type: 'move', pawn: onlyPawn });
      }, 420);
      return () => clearTimeout(id);
    }
  }, [mySeat, st.phase, st.turn, st.move_seq, rolling]);

  const isMyRoll = mySeat !== null && st.can_roll && !rolling;
  const isMyChoose = mySeat !== null && st.phase === 'choose' && st.turn === mySeat && !rolling;
  const legalSet = useMemo(() => new Set(st.legal_pawns), [st.legal_pawns]);

  const handleRoll = () => {
    sound.unlock();
    if (!isMyRoll) return;
    onAction({ type: 'roll' });
  };

  const handleMovePawn = (pawnIdx: number) => {
    sound.unlock();
    if (!isMyChoose || !legalSet.has(pawnIdx)) return;
    sound.play('ui');
    onAction({ type: 'move', pawn: pawnIdx });
  };

  const renderedPawns = useMemo(() => {
    const raw: { seat: number; pawnIdx: number; prog: number; x: number; y: number; key: string }[] = [];
    displayPawns.forEach((plist, seat) => {
      plist.forEach((prog, pawnIdx) => {
        const pt = getPawnCoord(geom, st, seat, pawnIdx, prog);
        const key = `${Math.round(pt.x)}_${Math.round(pt.y)}`;
        raw.push({ seat, pawnIdx, prog, x: pt.x, y: pt.y, key });
      });
    });
    const buckets: Record<string, typeof raw> = {};
    for (const item of raw) (buckets[item.key] ||= []).push(item);
    return raw.map((item) => {
      const grp = buckets[item.key];
      const idx = grp.indexOf(item);
      let ox = 0;
      let oy = 0;
      if (grp.length === 2) ox = idx === 0 ? -12 : 12;
      else if (grp.length === 3) {
        const off = [[-12, -8], [12, -8], [0, 12]];
        [ox, oy] = off[idx % 3];
      } else if (grp.length >= 4) {
        const off = [[-12, -10], [12, -10], [-12, 10], [12, 10]];
        [ox, oy] = off[idx % 4];
      }
      return { ...item, x: item.x + ox, y: item.y + oy };
    });
  }, [displayPawns, geom, st.start_offsets, st.slot_colors]);

  const safeSet = useMemo(() => new Set(st.safe_indices), [st.safe_indices]);
  const startSet = useMemo(() => {
    const m: Record<number, number> = {};
    st.start_offsets.forEach((off, seat) => {
      m[off] = st.slot_colors[seat] ?? seat;
    });
    return m;
  }, [st.start_offsets, st.slot_colors]);

  const bgUrl = st.layout === 'graveyard' ? bgGraveyardUrl : bgCathedralUrl;
  const activeSeatName = st.turn != null ? room.seats[st.turn]?.name || '' : '';

  return (
    <div class="board-game-layout">
      <div class="board-game-main">
        {/* Roster Strip (Zero Emojis — Vector Pawn Badge) */}
        <div class="snakes-roster">
          {room.seats.map((s, idx) => {
            if (!s) return null;
            const col = COLOR_THEMES[st.slot_colors[idx] ?? idx];
            const active = st.turn === idx && st.phase !== 'over';
            const done = st.finished_counts[idx] || 0;
            const showEmote = lastEmote && lastEmote.seat === idx;
            return (
              <div
                key={idx}
                class={`snakes-seat-chip${active ? ' active' : ''}${idx === mySeat ? ' mine' : ''}`}
              >
                <span
                  class="snakes-seat-wax"
                  style={{
                    background: `radial-gradient(circle at 32% 28%, ${col.rim}, ${col.main} 58%, ${col.deep})`,
                  }}
                >
                  <svg viewBox="0 0 24 24" width="15" height="15" fill="none" aria-hidden="true">
                    <circle cx="12" cy="7" r="3.5" fill="#fdf6e9" />
                    <path d="M7.5 19C8.2 14.5 9.8 12 10.5 10.5H13.5C14.2 12 15.8 14.5 16.5 19H7.5Z" fill="#fdf6e9" />
                  </svg>
                </span>
                <div class="snakes-seat-info">
                  <div class="snakes-seat-name">{s.name}</div>
                  <div class="snakes-seat-pos num">
                    {toFa(done)}/{toFa(st.pawns_per_player)} در تالار تاج
                  </div>
                </div>
                {showEmote && <span class="seat-emote-pop"><EmoteIcon emote={lastEmote.emote} size={18} /></span>}
              </div>
            );
          })}
        </div>

        <div class={`snakes-banner${isMyRoll || isMyChoose ? ' my-turn' : ''}`}>
          {isMyChoose
            ? `تاس ${toFa(st.dice || 0)} — مهره درخشان را انتخاب کنید`
            : banner ||
              (st.phase === 'over'
                ? 'مسابقه به پایان رسید'
                : isMyRoll
                  ? 'نوبت شماست — تاس استخوانی را پرتاب کنید'
                  : `نوبت ${activeSeatName}...`)}
        </div>

        {/* Main Gothic Ludo Board */}
        <div
          ref={boardWrapRef}
          class={`ludo-board-wrap layout-${st.layout}`}
          style={{ backgroundImage: `url(${bgUrl})` }}
        >
          <GothicCorners variant="gold" size={24} />
          <svg
            viewBox={`-16 -16 ${geom.viewSize + 32} ${geom.viewSize + 32}`}
            class="ludo-svg"
            direction="ltr"
            role="img"
            aria-label={`صفحه منچ - ${st.map_title}`}
          >
            <defs>
              <radialGradient id="ld-vortex" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stop-color="#ef4444" stop-opacity="0.76" />
                <stop offset="42%" stop-color="#7f1d1d" stop-opacity="0.84" />
                <stop offset="76%" stop-color="#26080c" stop-opacity="0.65" />
                <stop offset="100%" stop-color="#090b10" stop-opacity="0" />
              </radialGradient>
              <linearGradient id="ld-parch-tile" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#e8dcc4" />
                <stop offset="55%" stop-color="#d2c1a0" />
                <stop offset="100%" stop-color="#b09b76" />
              </linearGradient>
              <linearGradient id="ld-stone-tile" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#dcd0b8" />
                <stop offset="60%" stop-color="#b9aa8e" />
                <stop offset="100%" stop-color="#8c7d65" />
              </linearGradient>
              <radialGradient id="ld-sanctuary-parch" cx="50%" cy="50%" r="70%">
                <stop offset="0%" stop-color="#dfd1b4" />
                <stop offset="75%" stop-color="#bda985" />
                <stop offset="100%" stop-color="#8f7b58" />
              </radialGradient>
              <filter id="ld-pawn-shadow" x="-35%" y="-35%" width="170%" height="170%">
                <feDropShadow dx="0" dy="5" stdDeviation="3.6" flood-color="#000" flood-opacity="0.78" />
              </filter>
            </defs>

            {/* Outer Forged Brass & Obsidian Frame */}
            <rect
              x="-12"
              y="-12"
              width={geom.viewSize + 24}
              height={geom.viewSize + 24}
              rx="14"
              fill={st.layout === 'graveyard' ? '#12151c' : '#171412'}
              fill-opacity="0.92"
              stroke="#9c8050"
              stroke-width="4"
            />

            {/* 1. Classic & Express 4 Ornate Gothic Sanctuaries (Reference #5) */}
            {geom.quadrants &&
              geom.quadrants.map((q) => {
                const col = COLOR_THEMES[q.colorIdx];
                return (
                  <g key={`q-${q.colorIdx}`}>
                    {/* Velvet / Stained Wood Outer Quadrant */}
                    <rect
                      x={q.x + 5}
                      y={q.y + 5}
                      width={q.w - 10}
                      height={q.h - 10}
                      rx="12"
                      fill={col.quad}
                      stroke="#b89762"
                      stroke-width="3.5"
                    />
                    {/* Corner Gothic Filigree Brackets */}
                    <path
                      d={`M ${q.x + 14} ${q.y + 34} V ${q.y + 14} H ${q.x + 34} M ${q.x + q.w - 34} ${q.y + 14} H ${q.x + q.w - 14} V ${q.y + 34} M ${q.x + 14} ${q.y + q.h - 34} V ${q.y + q.h - 14} H ${q.x + 34} M ${q.x + q.w - 34} ${q.y + q.h - 14} H ${q.x + q.w - 14} V ${q.y + q.h - 34}`}
                      fill="none"
                      stroke="#e6c885"
                      stroke-width="2"
                      stroke-opacity="0.72"
                    />
                    {/* Aged Parchment Inner Sanctuary (exact Ref #5 contrast!) */}
                    <rect
                      x={q.x + q.w * 0.14}
                      y={q.y + q.h * 0.14}
                      width={q.w * 0.72}
                      height={q.h * 0.72}
                      rx="14"
                      fill="url(#ld-sanctuary-parch)"
                      stroke="#3b2d1d"
                      stroke-width="2.6"
                    />
                    {/* Recessed Dark Stone Pawn Sockets */}
                    {geom.bases[q.colorIdx].map((bp, bi) => (
                      <g key={bi}>
                        <circle
                          cx={bp.x}
                          cy={bp.y}
                          r={geom.tileSize * 0.43}
                          fill={col.deep}
                          stroke="#3b2d1d"
                          stroke-width="3"
                        />
                        <circle
                          cx={bp.x}
                          cy={bp.y}
                          r={geom.tileSize * 0.34}
                          fill="none"
                          stroke={col.rim}
                          stroke-opacity="0.5"
                          stroke-width="1.4"
                        />
                      </g>
                    ))}
                  </g>
                );
              })}

            {/* 1b. Graveyard Atmosphere: Iron Fence, Twisted Branches, Raven Feathers & Swirling Vortex (Ref #4) */}
            {st.layout === 'graveyard' && (
              <g>
                {/* Wrought-iron cemetery top fence silhouette */}
                <g stroke="#29303d" stroke-width="2.2" opacity="0.65">
                  <line x1="210" y1="22" x2="790" y2="22" />
                  <line x1="210" y1="42" x2="790" y2="42" />
                  {Array.from({ length: 17 }, (_, i) => {
                    const fx = 226 + i * 34;
                    return (
                      <g key={i}>
                        <line x1={fx} y1="10" x2={fx} y2="54" />
                        <polygon points={`${fx},4 ${fx - 3.5},12 ${fx + 3.5},12`} fill="#3b4454" stroke="none" />
                      </g>
                    );
                  })}
                </g>

                {/* Scattered Black Shinigami Feathers on Cobblestones */}
                {[
                  [340, 310, 28],
                  [670, 340, -40],
                  [320, 680, -22],
                  [665, 675, 35],
                ].map(([fx, fy, rot], fi) => (
                  <g key={fi} transform={`translate(${fx}, ${fy}) rotate(${rot})`} opacity="0.55">
                    <path d="M -22 0 C -8 -9 10 -8 24 0 C 10 8 -8 9 -22 0 Z" fill="#0b0d12" />
                    <line x1="-25" y1="0" x2="25" y2="0" stroke="#333b48" stroke-width="1.4" />
                  </g>
                ))}

                {/* Connected Carved Stone Curb Beneath Winding Path */}
                <polygon
                  points={geom.track.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')}
                  fill="none"
                  stroke="#2a2420"
                  stroke-width="64"
                  stroke-linejoin="round"
                />

                {/* Multi-Ring Swirling Crimson Abyss Vortex at Exact Center (500, 500) */}
                <circle cx="500" cy="500" r="165" fill="url(#ld-vortex)" />
                <circle cx="500" cy="500" r="102" fill="none" stroke="#991b1b" stroke-width="3" stroke-dasharray="18 10" />
                <circle cx="500" cy="500" r="74" fill="#17070a" fill-opacity="0.88" stroke="#ef4444" stroke-width="2.5" />
                <path
                  d="M 500 448 C 534 448 556 476 546 510 C 536 538 502 548 476 532 C 454 518 456 484 480 472 C 498 464 518 478 512 498"
                  fill="none"
                  stroke="#f87171"
                  stroke-width="3"
                  stroke-linecap="round"
                  opacity="0.8"
                />

                {/* Corner Crypt Stone Sanctuaries */}
                {geom.bases.map((pts, cIdx) => {
                  const col = COLOR_THEMES[cIdx];
                  return (
                    <g key={`crypt-${cIdx}`}>
                      {pts.map((bp, bi) => (
                        <g key={bi}>
                          <rect
                            x={bp.x - geom.tileSize * 0.46}
                            y={bp.y - geom.tileSize * 0.46}
                            width={geom.tileSize * 0.92}
                            height={geom.tileSize * 0.92}
                            rx="10"
                            fill={col.quad}
                            stroke="#9c8050"
                            stroke-width="2.4"
                          />
                          <circle
                            cx={bp.x}
                            cy={bp.y}
                            r={geom.tileSize * 0.31}
                            fill={col.deep}
                            stroke={col.rim}
                            stroke-opacity="0.6"
                            stroke-width="1.5"
                          />
                        </g>
                      ))}
                    </g>
                  );
                })}
              </g>
            )}

            {/* 2. Weathered Parchment / Cracked-Stone Shared Track Slabs */}
            {geom.track.map((pt, idx) => {
              const isSafe = safeSet.has(idx);
              const startColor = startSet[idx];
              const spec = st.special_tiles[String(idx)];
              const half = geom.tileSize * 0.465;

              let fill = st.layout === 'graveyard' ? 'url(#ld-stone-tile)' : 'url(#ld-parch-tile)';
              let stroke = '#2b221a';
              if (startColor != null) {
                fill = COLOR_THEMES[startColor].main;
                stroke = COLOR_THEMES[startColor].rim;
              } else if (spec?.kind === 'portal') {
                fill = '#2e1065';
                stroke = '#c084fc';
              } else if (spec?.kind === 'boost') {
                fill = '#422006';
                stroke = '#eab308';
              } else if (spec?.kind === 'trap') {
                fill = '#450a0a';
                stroke = '#f87171';
              }

              return (
                <g key={`tr-${idx}`}>
                  <rect
                    x={pt.x - half}
                    y={pt.y - half}
                    width={half * 2}
                    height={half * 2}
                    rx={st.layout === 'graveyard' ? 9 : 4}
                    fill={fill}
                    stroke={stroke}
                    stroke-width="2.2"
                  />
                  {/* Hairline stone crack on every 4th slab for tactile Death Note texture */}
                  {startColor == null && !spec && idx % 4 === 1 && (
                    <path
                      d={`M ${pt.x - half + 5} ${pt.y - half + 8} L ${pt.x - half + 14} ${pt.y - half + 15} L ${pt.x - half + 11} ${pt.y - half + 22}`}
                      fill="none"
                      stroke="#4a3c2c"
                      stroke-opacity="0.38"
                      stroke-width="1.2"
                    />
                  )}
                  {isSafe && !spec && (
                    <g transform={`translate(${pt.x}, ${pt.y}) scale(1.05)`}>
                      <SigilSafeStarG light={startColor != null} />
                    </g>
                  )}
                  {spec && (
                    <g transform={`translate(${pt.x}, ${pt.y}) scale(1.05)`}>
                      {spec.kind === 'portal' && <SigilPortalG />}
                      {spec.kind === 'boost' && <SigilGaleG />}
                      {spec.kind === 'trap' && <SigilTrapG />}
                    </g>
                  )}
                </g>
              );
            })}

            {/* 3. Colored Private Home Lanes */}
            {geom.homeLanes.map((lane, colorIdx) => {
              const col = COLOR_THEMES[colorIdx];
              const half = geom.tileSize * 0.445;
              return lane.map((pt, si) => (
                <g key={`hl-${colorIdx}-${si}`}>
                  <rect
                    x={pt.x - half}
                    y={pt.y - half}
                    width={half * 2}
                    height={half * 2}
                    rx="6"
                    fill={col.quad}
                    stroke="#b89762"
                    stroke-width="2"
                  />
                  <rect
                    x={pt.x - half + 5}
                    y={pt.y - half + 5}
                    width={half * 2 - 10}
                    height={half * 2 - 10}
                    rx="3"
                    fill="none"
                    stroke={col.rim}
                    stroke-opacity="0.38"
                    stroke-width="1.1"
                  />
                </g>
              ));
            })}

            {/* 4. Stained-Glass Gothic Crown Shrine (Classic & Express — Zero Emojis!) */}
            {st.layout !== 'graveyard' && (
              <g>
                {(() => {
                  const { x, y, size } = geom.centerBox;
                  const cx = x + size / 2;
                  const cy = y + size / 2;
                  return (
                    <>
                      <polygon points={`${x},${y} ${cx},${cy} ${x},${y + size}`} fill={COLOR_THEMES[0].quad} stroke="#c9a252" stroke-width="2.4" />
                      <polygon points={`${x},${y} ${x + size},${y} ${cx},${cy}`} fill={COLOR_THEMES[1].quad} stroke="#c9a252" stroke-width="2.4" />
                      <polygon points={`${x + size},${y} ${x + size},${y + size} ${cx},${cy}`} fill={COLOR_THEMES[2].quad} stroke="#c9a252" stroke-width="2.4" />
                      <polygon points={`${x},${y + size} ${x + size},${y + size} ${cx},${cy}`} fill={COLOR_THEMES[3].quad} stroke="#c9a252" stroke-width="2.4" />
                      <circle cx={cx} cy={cy} r={size * 0.23} fill="#121015" stroke="#e6c885" stroke-width="2.8" />
                      <g transform={`translate(${cx}, ${cy - 1}) scale(1.15)`}>
                        <SigilCrownG />
                      </g>
                    </>
                  );
                })()}
              </g>
            )}

            {/* 5. Sculpted Armored Gothic Bishop-Pawn Pieces (matching ChessPieces.tsx) */}
            {renderedPawns.map((p) => {
              const col = COLOR_THEMES[st.slot_colors[p.seat] ?? p.seat];
              const isLegal = isMyChoose && p.seat === mySeat && legalSet.has(p.pawnIdx);
              return (
                <g
                  key={`pw-${p.seat}-${p.pawnIdx}`}
                  class={`ludo-pawn-g${isLegal ? ' legal' : ''}`}
                  style={{ transform: `translate(${p.x}px, ${p.y}px)` }}
                  onClick={() => handleMovePawn(p.pawnIdx)}
                  filter="url(#ld-pawn-shadow)"
                >
                  {/* Visually centered pawn silhouette inside socket/tile */}
                  <g transform="translate(0, 8)">
                    {isLegal && (
                      <circle
                        cx="0"
                        cy="-8"
                        r="34"
                        fill={col.bright}
                        fill-opacity="0.24"
                        stroke="#fef08a"
                        stroke-width="3.4"
                        class="ludo-legal-ring"
                      />
                    )}
                    {/* Forged Pedestal Base */}
                    <ellipse cx="0" cy="14" rx="18" ry="7.5" fill={col.deep} stroke={isLegal ? '#fef08a' : col.rim} stroke-width="1.8" />
                    <path
                      d="M -14 13 C -12 0 -8 -8 -6 -13 H 6 C 8 -8 12 0 14 13 Z"
                      fill={col.main}
                      stroke="#090b10"
                      stroke-width="1.8"
                    />
                    {/* Vertical Specular Armor Ridge */}
                    <line x1="-2.5" y1="-11" x2="-4.5" y2="11" stroke={col.rim} stroke-opacity="0.55" stroke-width="2" stroke-linecap="round" />
                    {/* Spiked Gothic Collar */}
                    <polygon
                      points="-11,-13 -7,-16.5 7,-16.5 11,-13 7,-10.5 -7,-10.5"
                      fill={col.deep}
                      stroke={col.rim}
                      stroke-width="1.4"
                    />
                    {/* Sculpted Orb Head + Finial Spike */}
                    <circle cx="0" cy="-23" r="9.5" fill={col.bright} stroke="#090b10" stroke-width="1.8" />
                    <polygon points="0,-37 3.2,-31 -3.2,-31" fill={col.rim} stroke="#090b10" stroke-width="1.2" />
                    {/* Faceted Center Gem */}
                    <polygon points="0,-27 3.5,-23 0,-19 -3.5,-23" fill={col.gem} stroke={col.deep} stroke-width="1" />
                  </g>
                </g>
              );
            })}
          </svg>
        </div>

        {/* Bottom Action Dock: Bone Dice + Vector Sigil Legend */}
        <div class="board-action-dock">
          <GothicDice
            value={st.dice ?? st.last_event?.dice ?? null}
            rolling={rolling}
            canRoll={isMyRoll}
            label="پرتاب تاس"
            size={60}
            onRoll={handleRoll}
          />
          <div class="snakes-legend">
            <span class="sigil-legend-item"><MiniSigil kind="star" size={16} /> خانه امن</span>
            {st.layout === 'graveyard' && (
              <>
                <span class="sigil-legend-item"><MiniSigil kind="portal" size={16} /> پورتال (+۶)</span>
                <span class="sigil-legend-item"><MiniSigil kind="gale" size={16} /> جهش (+۳)</span>
                <span class="sigil-legend-item"><MiniSigil kind="trap" size={16} /> تله (-۳)</span>
              </>
            )}
            {st.layout === 'express' && (
              <span class="sigil-legend-item"><MiniSigil kind="gale" size={16} /> جهش سرعت (+۳)</span>
            )}
            {st.layout === 'classic' && (
              <span class="sigil-legend-item">تاس ۶ = ورود و نوبت جایزه</span>
            )}
          </div>
        </div>
      </div>

      <aside class="board-game-side">
        <div class="side-card">
          <GothicCorners variant="iron" size={16} />
          <div class="side-card-title">نقشه: {st.map_title}</div>
          <p class="side-card-desc">
            با آوردن ۶ مهره از قلعه وارد مسیر می‌شود. شکار مهره حریف، ورود به تالار تاج یا آوردن ۶ یک نوبت جایزه می‌دهد (سه ۶ پیاپی می‌سوزد).
          </p>
        </div>
        <EmoteBar onEmote={onEmote} disabled={room.spectator} />
      </aside>
    </div>
  );
}

/**
 * Death Note Gothic 8-Ball Billiards View (60fps HTML5 Canvas + Carved Skull/Iron Frame).
 * Modeled directly after Reference Images #1, #2, and #3:
 * - Sculpted hardwood & wrought-iron table rails with 4 corner skull castings & 2 side castings
 * - Sloped cushion noses, recessed leather-lattice pockets, and Nano Banana WebP felts
 * - Direct top-HUD interactive 3D Spin Cue-Ball & gothic player plaques (zero emojis!)
 * - Surgical 8-Ball-Pool Fine-Aim Precision Gear Wheel (0.068° micro-step + vernier drag)
 * - Auto-unlocking multi-modal phenolic ball clack audio
 */
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { BilliardBall, BilliardsState, EmoteEvent, RoomSnapshot } from '../types';
import { toFa } from '../lib/format';
import { EmoteIcon, UiIcon } from '../components/GothicUiIcons';
import { sound } from '../lib/sound';
import { isReducedMotion, triggerBoardShake } from '../lib/feel';
import { haptic } from '../lib/telegram';
import { EmoteBar } from '../components/GameHeader';
import { GothicCorners } from '../components/GothicAtmosphere';
import { MiniSigil } from '../components/GothicGameSigils';
import { drawGothicCue, GOTHIC_CUES, loadSavedCue, saveCueChoice } from './BilliardsCues';
import feltShinigamiUrl from '../assets/billiards/felt_shinigami.webp';
import feltKiraUrl from '../assets/billiards/felt_kira.webp';
import feltDetectiveUrl from '../assets/billiards/felt_detective.webp';
import feltRyukUrl from '../assets/billiards/felt_ryuk.webp';

interface BilliardsViewProps {
  room: RoomSnapshot;
  onAction: (action: Record<string, unknown>) => void;
  onEmote: (emote: string) => void;
  lastEmote: EmoteEvent | null;
}

const FELT_URLS: Record<string, string> = {
  shinigami: feltShinigamiUrl,
  kira: feltKiraUrl,
  detective: feltDetectiveUrl,
  ryuk: feltRyukUrl,
};

const RAIL_THEMES: Record<
  string,
  { woodHi: string; woodMid: string; woodLo: string; ironHi: string; ironLo: string; cushion: string; gem: string }
> = {
  shinigami: {
    woodHi: '#424952',
    woodMid: '#242930',
    woodLo: '#0f1317',
    ironHi: '#b6c2d1',
    ironLo: '#38414f',
    cushion: '#1e3c4f',
    gem: '#38bdf8',
  },
  kira: {
    woodHi: '#3d1c22',
    woodMid: '#210e12',
    woodLo: '#0d0507',
    ironHi: '#cbd5e1',
    ironLo: '#3f3844',
    cushion: '#540f16',
    gem: '#ef4444',
  },
  detective: {
    woodHi: '#333b4a',
    woodMid: '#1a202b',
    woodLo: '#0a0d13',
    ironHi: '#dbeafe',
    ironLo: '#334155',
    cushion: '#172536',
    gem: '#93c5fd',
  },
  ryuk: {
    woodHi: '#4f3a24',
    woodMid: '#2c1f12',
    woodLo: '#120c06',
    ironHi: '#e6c885',
    ironLo: '#574325',
    cushion: '#422f1b',
    gem: '#eab308',
  },
};

const BALL_COLORS: Record<number, string> = {
  0: '#f5f0e6',
  1: '#eab308',
  2: '#2563eb',
  3: '#dc2626',
  4: '#7c3aed',
  5: '#ea580c',
  6: '#16a34a',
  7: '#881337',
  8: '#111318',
  9: '#eab308',
  10: '#2563eb',
  11: '#dc2626',
  12: '#7c3aed',
  13: '#ea580c',
  14: '#16a34a',
  15: '#881337',
};

const FRAME_PAD = 48;
const MICRO_AIM_STEP = 0.0012; // ~0.068 deg (10x finer surgical precision!)

function CuePreviewCanvas({ cueId }: { cueId: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = 300 * dpr;
    cv.height = 46 * dpr;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, 300, 46);
    ctx.save();
    ctx.translate(12, 23);
    drawGothicCue(ctx, cueId, 256, 950, 1.15);
    ctx.restore();
  }, [cueId]);
  return <canvas ref={ref} style={{ width: '100%', height: 46, display: 'block' }} />;
}

/** Sculpted Gothic Iron Corner Skull Casting (Ref #1 & #2 corners) */
function drawCornerSkullCasting(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  rotRad: number,
  ironHi: string,
  ironLo: string,
  gem: string,
) {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(rotRad);

  const g = ctx.createLinearGradient(-34, -34, 38, 38);
  g.addColorStop(0, ironHi);
  g.addColorStop(0.55, ironLo);
  g.addColorStop(1, '#111319');

  // L-shaped forged corner armor plate wrapping the corner pocket
  ctx.fillStyle = g;
  ctx.strokeStyle = '#07090d';
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.moveTo(-42, -42);
  ctx.lineTo(54, -42);
  ctx.lineTo(44, -22);
  ctx.quadraticCurveTo(8, -22, -22, 8);
  ctx.quadraticCurveTo(-22, 28, -22, 44);
  ctx.lineTo(-42, 54);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // Inner filigree scroll lines
  ctx.strokeStyle = ironHi;
  ctx.lineWidth = 1.1;
  ctx.beginPath();
  ctx.moveTo(-34, 36);
  ctx.quadraticCurveTo(-33, -10, -16, -16);
  ctx.quadraticCurveTo(-10, -33, 36, -34);
  ctx.stroke();

  // Miniature sculpted gothic skull boss on corner apex (-25, -25)
  ctx.save();
  ctx.translate(-24, -24);
  ctx.rotate(-Math.PI / 4);
  ctx.fillStyle = ironHi;
  ctx.strokeStyle = '#090b10';
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.arc(0, -2, 8.5, Math.PI * 0.85, Math.PI * 2.15);
  ctx.lineTo(5, 8);
  ctx.lineTo(-5, 8);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  // Skull glowing eye sockets
  ctx.fillStyle = gem;
  ctx.beginPath();
  ctx.arc(-3, -1.5, 1.8, 0, Math.PI * 2);
  ctx.arc(3, -1.5, 1.8, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Iron rivets
  ctx.fillStyle = ironHi;
  for (const [rx, ry] of [[38, -32], [-32, 38]]) {
    ctx.beginPath();
    ctx.arc(rx, ry, 2.2, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.restore();
}

/** Sculpted Gothic Iron Side-Pocket Casting */
function drawSideCasting(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  flipY: boolean,
  ironHi: string,
  ironLo: string,
  gem: string,
) {
  ctx.save();
  ctx.translate(cx, cy);
  if (flipY) ctx.scale(1, -1);
  const g = ctx.createLinearGradient(-48, -44, 48, -10);
  g.addColorStop(0, ironLo);
  g.addColorStop(0.5, ironHi);
  g.addColorStop(1, ironLo);
  ctx.fillStyle = g;
  ctx.strokeStyle = '#080a0e';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(-54, -44);
  ctx.lineTo(54, -44);
  ctx.lineTo(42, -26);
  ctx.quadraticCurveTo(0, -34, -42, -26);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // Center gothic diamond gem
  ctx.fillStyle = gem;
  ctx.beginPath();
  ctx.moveTo(0, -41);
  ctx.lineTo(4.5, -35.5);
  ctx.lineTo(0, -30);
  ctx.lineTo(-4.5, -35.5);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function computeAimGuide(
  balls: BilliardBall[],
  cueX: number,
  cueY: number,
  angle: number,
  tableW: number,
  tableH: number,
  ballR: number,
) {
  const ux = Math.cos(angle);
  const uy = Math.sin(angle);
  const diam = ballR * 2;

  let bestT = 1e9;
  let hitWall: 'x' | 'y' | null = null;
  if (ux < -1e-6) {
    const t = (ballR - cueX) / ux;
    if (t > 0 && t < bestT) { bestT = t; hitWall = 'x'; }
  } else if (ux > 1e-6) {
    const t = (tableW - ballR - cueX) / ux;
    if (t > 0 && t < bestT) { bestT = t; hitWall = 'x'; }
  }
  if (uy < -1e-6) {
    const t = (ballR - cueY) / uy;
    if (t > 0 && t < bestT) { bestT = t; hitWall = 'y'; }
  } else if (uy > 1e-6) {
    const t = (tableH - ballR - cueY) / uy;
    if (t > 0 && t < bestT) { bestT = t; hitWall = 'y'; }
  }

  let hitBall: BilliardBall | null = null;
  for (const b of balls) {
    if (b.potted || b.id === 0) continue;
    const fx = cueX - b.x;
    const fy = cueY - b.y;
    const proj = fx * ux + fy * uy;
    if (proj >= 0) continue;
    const c = fx * fx + fy * fy - diam * diam;
    const disc = proj * proj - c;
    if (disc < 0) continue;
    const t = -proj - Math.sqrt(disc);
    if (t > 0 && t < bestT) {
      bestT = t;
      hitBall = b;
      hitWall = null;
    }
  }

  const gx = cueX + ux * bestT;
  const gy = cueY + uy * bestT;

  if (hitBall) {
    const nx = hitBall.x - gx;
    const ny = hitBall.y - gy;
    const nlen = Math.hypot(nx, ny) || 1;
    const onx = nx / nlen;
    const ony = ny / nlen;
    const dot = ux * onx + uy * ony;
    const tx = ux - dot * onx;
    const ty = uy - dot * ony;
    const tlen = Math.hypot(tx, ty);
    return {
      gx,
      gy,
      hitBall,
      objDir: { x: onx, y: ony },
      deflectDir: tlen > 0.08 ? { x: tx / tlen, y: ty / tlen } : null,
      reflectDir: null,
    };
  }

  return {
    gx,
    gy,
    hitBall: null,
    objDir: null,
    deflectDir: null,
    reflectDir: hitWall === 'x' ? { x: -ux, y: uy } : hitWall === 'y' ? { x: ux, y: -uy } : null,
  };
}

function drawBall(
  ctx: CanvasRenderingContext2D,
  id: number,
  x: number,
  y: number,
  r: number,
  spinX = 0,
  spinY = 0,
) {
  ctx.save();
  ctx.fillStyle = 'rgba(0,0,0,0.52)';
  ctx.beginPath();
  ctx.ellipse(x + 3.4, y + 4.4, r * 1.04, r * 0.94, 0, 0, Math.PI * 2);
  ctx.fill();

  const baseColor = BALL_COLORS[id] || '#e5e7eb';
  const isStripe = id >= 9 && id <= 15;

  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.clip();

  if (isStripe) {
    ctx.fillStyle = '#f7f1e3';
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
    ctx.fillStyle = baseColor;
    ctx.fillRect(x - r, y - r * 0.55, r * 2, r * 1.1);
  } else {
    ctx.fillStyle = baseColor;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }

  if (id > 0) {
    ctx.fillStyle = '#f9f5eb';
    ctx.beginPath();
    ctx.arc(x, y, r * 0.45, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#0d0f14';
    ctx.font = `900 ${Math.round(r * 0.63)}px Georgia, serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(id), x, y + 0.6);
  } else {
    ctx.fillStyle = '#dc2626';
    ctx.beginPath();
    ctx.arc(x + spinX * r * 0.44, y - spinY * r * 0.44, r * 0.17, 0, Math.PI * 2);
    ctx.fill();
  }

  const shade = ctx.createRadialGradient(x - r * 0.35, y - r * 0.35, r * 0.06, x, y, r * 1.06);
  shade.addColorStop(0, 'rgba(255,255,255,0.52)');
  shade.addColorStop(0.24, 'rgba(255,255,255,0.08)');
  shade.addColorStop(0.7, 'rgba(0,0,0,0.12)');
  shade.addColorStop(1, 'rgba(0,0,0,0.62)');
  ctx.fillStyle = shade;
  ctx.fillRect(x - r, y - r, r * 2, r * 2);
  ctx.restore();
}

export function BilliardsView({ room, onAction, onEmote, lastEmote }: BilliardsViewProps) {
  const st = room.state as BilliardsState;
  const mySeat = room.you_seat;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const [portrait, setPortrait] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 700 : false,
  );
  const [cueId, setCueId] = useState<string>(() => loadSavedCue());
  const [cueModalOpen, setCueModalOpen] = useState(false);
  const [spinOpen, setSpinOpen] = useState(false);

  const [aimAngle, setAimAngle] = useState<number>(0);
  const [power, setPower] = useState<number>(0);
  const [spin, setSpin] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [draggingPower, setDraggingPower] = useState(false);
  const [placingCue, setPlacingCue] = useState<{ x: number; y: number; valid: boolean } | null>(null);
  const [vernierOffset, setVernierOffset] = useState<number>(0);

  const stRef = useRef<BilliardsState>(st);
  stRef.current = st;
  const portraitRef = useRef(portrait);
  portraitRef.current = portrait;
  const cueIdRef = useRef(cueId);
  cueIdRef.current = cueId;
  const aimRef = useRef(aimAngle);
  aimRef.current = aimAngle;
  const powerRef = useRef(power);
  powerRef.current = power;
  const spinRef = useRef(spin);
  spinRef.current = spin;
  const placingRef = useRef(placingCue);
  placingRef.current = placingCue;
  const mySeatRef = useRef(mySeat);
  mySeatRef.current = mySeat;

  const replayRef = useRef<{
    seq: number;
    startMs: number;
    duration: number;
    frames: number[][];
    events: NonNullable<BilliardsState['last_shot']>['events'];
    firedEvents: Set<number>;
    playing: boolean;
    lungeUntilMs: number;
    shotAngle: number;
    shotPower: number;
    pottedFlash: { x: number; y: number; startMs: number }[];
  }>({
    seq: st.shot_seq || 0,
    startMs: 0,
    duration: 0,
    frames: [],
    events: [],
    firedEvents: new Set(),
    playing: false,
    lungeUntilMs: 0,
    shotAngle: 0,
    shotPower: 0,
    pottedFlash: [],
  });

  const feltImgRef = useRef<HTMLImageElement | null>(null);
  useEffect(() => {
    const src = FELT_URLS[st.theme] || feltShinigamiUrl;
    const img = new Image();
    img.src = src;
    img.onload = () => {
      feltImgRef.current = img;
    };
    if (img.complete) feltImgRef.current = img;
  }, [st.theme]);

  useEffect(() => {
    const onResize = () => setPortrait(window.innerWidth < 700);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => {
    replayRef.current.seq = st.shot_seq || 0;
    replayRef.current.playing = false;
    setPower(0);
    setSpin({ x: 0, y: 0 });
    setPlacingCue(null);
    setAimAngle(0);
  }, [room.id]);

  useEffect(() => {
    const shot = st.last_shot;
    if (!shot || shot.seq === replayRef.current.seq) return;
    replayRef.current = {
      seq: shot.seq,
      startMs: performance.now() + 85,
      duration: shot.duration,
      frames: shot.frames || [],
      events: shot.events || [],
      firedEvents: new Set(),
      playing: !isReducedMotion() && (shot.frames?.length || 0) > 1,
      lungeUntilMs: performance.now() + 115,
      shotAngle: shot.angle,
      shotPower: shot.power,
      pottedFlash: [],
    };
    setPower(0);
    setSpin({ x: 0, y: 0 });
    setPlacingCue(null);

    sound.play('cue');
    haptic(shot.power > 0.72 ? 'heavy' : 'tap');
    if (shot.power > 0.78) {
      triggerBoardShake(stageRef.current, 'small');
    }
    if (shot.foul) {
      window.setTimeout(() => sound.play('foul'), Math.min(1800, Math.round(shot.duration * 650)));
    }
  }, [st.shot_seq]);

  useEffect(() => {
    if (!st.can_act || mySeat === null) return;
    const cue = st.balls.find((b) => b.id === 0);
    if (!cue || cue.potted) return;
    if (st.phase === 'break') {
      setAimAngle(0);
      return;
    }
    if (st.phase === 'ball_in_hand') {
      setPlacingCue({ x: cue.x, y: cue.y, valid: true });
    } else {
      setPlacingCue(null);
    }
    const myGroup = st.groups[mySeat];
    const legalObjs = st.balls.filter((b) => {
      if (b.potted || b.id === 0) return false;
      if (myGroup === 'solid') return b.id >= 1 && b.id <= 7;
      if (myGroup === 'stripe') return b.id >= 9 && b.id <= 15;
      return b.id !== 8;
    });
    const pool = legalObjs.length > 0 ? legalObjs : st.balls.filter((b) => !b.potted && b.id === 8);
    if (pool.length > 0) {
      let best = pool[0];
      let bestD = Infinity;
      for (const b of pool) {
        const d = Math.hypot(b.x - cue.x, b.y - cue.y);
        if (d < bestD) { bestD = d; best = b; }
      }
      setAimAngle(Math.atan2(best.y - cue.y, best.x - cue.x));
    }
  }, [st.can_act, st.phase, st.shot_seq]);

  const clientToTable = (clientX: number, clientY: number): { x: number; y: number } => {
    const cv = canvasRef.current;
    if (!cv) return { x: 500, y: 250 };
    const rect = cv.getBoundingClientRect();
    const cur = stRef.current;
    const fullW = cur.table_w + FRAME_PAD * 2;
    const fullH = cur.table_h + FRAME_PAD * 2;
    const nx = (clientX - rect.left) / Math.max(1, rect.width);
    const ny = (clientY - rect.top) / Math.max(1, rect.height);
    if (portraitRef.current) {
      const cx = nx * fullH;
      const cy = ny * fullW;
      return { x: cy - FRAME_PAD, y: cur.table_h - (cx - FRAME_PAD) };
    }
    return { x: nx * fullW - FRAME_PAD, y: ny * fullH - FRAME_PAD };
  };

  const checkCueSpotValid = (x: number, y: number): boolean => {
    const cur = stRef.current;
    const margin = cur.ball_r + 3;
    if (x < margin || x > cur.table_w - margin || y < margin || y > cur.table_h - margin) return false;
    if (cur.phase === 'break' && x > 265) return false;
    for (const [px, py] of cur.pockets) {
      if (Math.hypot(x - px, y - py) < cur.pocket_r + cur.ball_r * 0.45) return false;
    }
    for (const b of cur.balls) {
      if (b.potted || b.id === 0) continue;
      if (Math.hypot(x - b.x, y - b.y) < cur.ball_r * 2.02) return false;
    }
    return true;
  };

  const pointerModeRef = useRef<'none' | 'aim' | 'place'>('none');
  const prevDragAngleRef = useRef<number>(0);

  const onCanvasPointerDown = (e: PointerEvent) => {
    sound.unlock();
    const cur = stRef.current;
    if (!cur.can_act || replayRef.current.playing) return;
    const pt = clientToTable(e.clientX, e.clientY);
    const cue = cur.balls.find((b) => b.id === 0);
    if (!cue) return;
    const cx = placingRef.current ? placingRef.current.x : cue.x;
    const cy = placingRef.current ? placingRef.current.y : cue.y;

    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);

    if ((cur.phase === 'ball_in_hand' && placingRef.current) || (cur.phase === 'break' && Math.hypot(pt.x - cx, pt.y - cy) < 38)) {
      pointerModeRef.current = 'place';
      setPlacingCue({ x: pt.x, y: pt.y, valid: checkCueSpotValid(pt.x, pt.y) });
      return;
    }

    pointerModeRef.current = 'aim';
    const rawAng = Math.atan2(pt.y - cy, pt.x - cx);
    prevDragAngleRef.current = rawAng;
    setAimAngle(rawAng);
  };

  const onCanvasPointerMove = (e: PointerEvent) => {
    if (pointerModeRef.current === 'none') return;
    const cur = stRef.current;
    const pt = clientToTable(e.clientX, e.clientY);
    if (pointerModeRef.current === 'place') {
      const clampedX = Math.max(cur.ball_r + 3, Math.min(cur.phase === 'break' ? 265 : cur.table_w - cur.ball_r - 3, pt.x));
      const clampedY = Math.max(cur.ball_r + 3, Math.min(cur.table_h - cur.ball_r - 3, pt.y));
      setPlacingCue({ x: clampedX, y: clampedY, valid: checkCueSpotValid(clampedX, clampedY) });
      return;
    }
    const cue = cur.balls.find((b) => b.id === 0);
    if (!cue) return;
    const cx = placingRef.current ? placingRef.current.x : cue.x;
    const cy = placingRef.current ? placingRef.current.y : cue.y;
    const nextAng = Math.atan2(pt.y - cy, pt.x - cx);
    let delta = nextAng - prevDragAngleRef.current;
    while (delta > Math.PI) delta -= Math.PI * 2;
    while (delta < -Math.PI) delta += Math.PI * 2;
    prevDragAngleRef.current = nextAng;
    setAimAngle((a) => a + delta);
  };

  const onCanvasPointerUp = () => {
    if (pointerModeRef.current === 'place' && placingRef.current?.valid && stRef.current.phase === 'break') {
      onAction({ type: 'place_cue', x: placingRef.current.x, y: placingRef.current.y });
      setPlacingCue(null);
    }
    pointerModeRef.current = 'none';
  };

  // Surgical Fine-Aim Vernier Gear Wheel + Hold-to-Glide Micro Buttons
  const vernierDragX = useRef<number | null>(null);
  const holdTimerRef = useRef<number | null>(null);

  const stopHoldAim = () => {
    if (holdTimerRef.current) {
      clearInterval(holdTimerRef.current);
      holdTimerRef.current = null;
    }
  };

  const startHoldAim = (dir: -1 | 1) => {
    sound.unlock();
    if (!st.can_act || replayRef.current.playing) return;
    setAimAngle((a) => a + dir * MICRO_AIM_STEP);
    setVernierOffset((v) => v + dir * 4);
    stopHoldAim();
    holdTimerRef.current = window.setInterval(() => {
      setAimAngle((a) => a + dir * MICRO_AIM_STEP);
      setVernierOffset((v) => v + dir * 3);
    }, 55);
  };

  useEffect(() => () => stopHoldAim(), []);

  const onVernierDown = (e: PointerEvent) => {
    sound.unlock();
    if (!st.can_act || replayRef.current.playing) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    vernierDragX.current = e.clientX;
  };

  const onVernierMove = (e: PointerEvent) => {
    if (vernierDragX.current === null) return;
    const dx = e.clientX - vernierDragX.current;
    vernierDragX.current = e.clientX;
    // Ultra-fine vernier ratio: 100px drag = 0.032 rad (~1.8 degrees!)
    setAimAngle((a) => a + dx * 0.00032);
    setVernierOffset((v) => v + dx);
  };

  const onVernierUp = () => {
    vernierDragX.current = null;
  };

  const confirmCuePlacement = () => {
    if (!placingCue || !placingCue.valid) return;
    sound.play('ui');
    onAction({ type: 'place_cue', x: placingCue.x, y: placingCue.y });
    setPlacingCue(null);
  };

  const fireShot = (pwr: number) => {
    const cur = stRef.current;
    if (!cur.can_act || replayRef.current.playing) return;
    if (pwr < 0.06) {
      setPower(0);
      return;
    }
    const payload: Record<string, unknown> = {
      type: 'shoot',
      angle: Number(aimRef.current.toFixed(5)),
      power: Number(Math.min(1, pwr).toFixed(3)),
      spin_x: Number(spinRef.current.x.toFixed(2)),
      spin_y: Number(spinRef.current.y.toFixed(2)),
    };
    if (cur.phase === 'ball_in_hand' && placingRef.current?.valid) {
      payload.cue_x = Number(placingRef.current.x.toFixed(1));
      payload.cue_y = Number(placingRef.current.y.toFixed(1));
    }
    onAction(payload);
    setPower(0);
  };

  const powerTrackRef = useRef<HTMLDivElement>(null);
  const updatePowerFromEvent = (e: PointerEvent) => {
    const el = powerTrackRef.current;
    if (!el) return 0;
    const rect = el.getBoundingClientRect();
    const frac = (e.clientX - rect.left) / Math.max(1, rect.width);
    const clamped = Math.max(0, Math.min(1, frac));
    setPower(clamped);
    return clamped;
  };

  const onPowerDown = (e: PointerEvent) => {
    sound.unlock();
    if (!st.can_act || replayRef.current.playing) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setDraggingPower(true);
    updatePowerFromEvent(e);
  };

  const onPowerMove = (e: PointerEvent) => {
    if (!draggingPower) return;
    updatePowerFromEvent(e);
  };

  const onPowerUp = (e: PointerEvent) => {
    if (!draggingPower) return;
    setDraggingPower(false);
    const pwr = updatePowerFromEvent(e);
    fireShot(pwr);
  };

  // Main 60fps Canvas Render Loop
  useEffect(() => {
    let raf = 0;
    const render = (now: number) => {
      const cv = canvasRef.current;
      if (cv) {
        const ctx = cv.getContext('2d');
        const cur = stRef.current;
        if (ctx && cur) {
          const isPort = portraitRef.current;
          const fullW = cur.table_w + FRAME_PAD * 2;
          const fullH = cur.table_h + FRAME_PAD * 2;
          const logicalW = isPort ? fullH : fullW;
          const logicalH = isPort ? fullW : fullH;
          const dpr = Math.min(2, window.devicePixelRatio || 1);
          const targetW = Math.round(logicalW * dpr);
          const targetH = Math.round(logicalH * dpr);
          if (cv.width !== targetW || cv.height !== targetH) {
            cv.width = targetW;
            cv.height = targetH;
          }

          ctx.save();
          ctx.scale(dpr, dpr);
          ctx.clearRect(0, 0, logicalW, logicalH);

          if (isPort) {
            ctx.translate(fullH, 0);
            ctx.rotate(Math.PI / 2);
          }

          const tc = RAIL_THEMES[cur.theme] || RAIL_THEMES.shinigami;

          // 1. Carved Gothic Hardwood Cabinet Frame
          const woodGrad = ctx.createLinearGradient(0, 0, 0, fullH);
          woodGrad.addColorStop(0, tc.woodHi);
          woodGrad.addColorStop(0.15, tc.woodMid);
          woodGrad.addColorStop(0.85, tc.woodLo);
          woodGrad.addColorStop(1, tc.woodMid);
          ctx.fillStyle = woodGrad;
          ctx.beginPath();
          ctx.roundRect(2, 2, fullW - 4, fullH - 4, 24);
          ctx.fill();

          // Subtle wood grain & inner carved channel
          ctx.strokeStyle = 'rgba(0,0,0,0.55)';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.roundRect(9, 9, fullW - 18, fullH - 18, 18);
          ctx.stroke();

          ctx.strokeStyle = tc.ironLo;
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.roundRect(3.5, 3.5, fullW - 7, fullH - 7, 22);
          ctx.stroke();

          // Translate into 1000x500 playing bed
          ctx.save();
          ctx.translate(FRAME_PAD, FRAME_PAD);

          // 2. Sloped Rubber Cushion Noses & Nano Banana Felt
          ctx.fillStyle = '#090b0f';
          ctx.fillRect(-14, -14, cur.table_w + 28, cur.table_h + 28);
          ctx.fillStyle = tc.cushion;
          ctx.fillRect(-11, -11, cur.table_w + 22, cur.table_h + 22);

          const feltImg = feltImgRef.current;
          if (feltImg && feltImg.complete && feltImg.naturalWidth > 0) {
            ctx.drawImage(feltImg, 0, 0, cur.table_w, cur.table_h);
          } else {
            ctx.fillStyle = tc.cushion;
            ctx.fillRect(0, 0, cur.table_w, cur.table_h);
          }

          // Deep realistic cushion lip shadows on all 4 sides
          const shT = ctx.createLinearGradient(0, 0, 0, 24);
          shT.addColorStop(0, 'rgba(0,0,0,0.58)');
          shT.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = shT;
          ctx.fillRect(0, 0, cur.table_w, 24);

          const shB = ctx.createLinearGradient(0, cur.table_h - 24, 0, cur.table_h);
          shB.addColorStop(0, 'rgba(0,0,0,0)');
          shB.addColorStop(1, 'rgba(0,0,0,0.58)');
          ctx.fillStyle = shB;
          ctx.fillRect(0, cur.table_h - 24, cur.table_w, 24);

          const shL = ctx.createLinearGradient(0, 0, 22, 0);
          shL.addColorStop(0, 'rgba(0,0,0,0.46)');
          shL.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = shL;
          ctx.fillRect(0, 0, 22, cur.table_h);

          const shR = ctx.createLinearGradient(cur.table_w - 22, 0, cur.table_w, 0);
          shR.addColorStop(0, 'rgba(0,0,0,0)');
          shR.addColorStop(1, 'rgba(0,0,0,0.46)');
          ctx.fillStyle = shR;
          ctx.fillRect(cur.table_w - 22, 0, 22, cur.table_h);

          // Baulk line & head/foot spots
          ctx.strokeStyle = 'rgba(235, 225, 205, 0.2)';
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(250, 0);
          ctx.lineTo(250, cur.table_h);
          ctx.stroke();

          ctx.fillStyle = 'rgba(235, 225, 205, 0.34)';
          ctx.beginPath();
          ctx.arc(250, cur.table_h / 2, 3.6, 0, Math.PI * 2);
          ctx.arc(725, cur.table_h / 2, 3.6, 0, Math.PI * 2);
          ctx.fill();

          // 3. Sculpted Forged-Iron Corner Skull Castings & Side Castings (Ref #1 & #2)
          drawCornerSkullCasting(ctx, 0, 0, 0, tc.ironHi, tc.ironLo, tc.gem);
          drawCornerSkullCasting(ctx, cur.table_w, 0, Math.PI / 2, tc.ironHi, tc.ironLo, tc.gem);
          drawCornerSkullCasting(ctx, cur.table_w, cur.table_h, Math.PI, tc.ironHi, tc.ironLo, tc.gem);
          drawCornerSkullCasting(ctx, 0, cur.table_h, -Math.PI / 2, tc.ironHi, tc.ironLo, tc.gem);
          drawSideCasting(ctx, cur.table_w / 2, 0, false, tc.ironHi, tc.ironLo, tc.gem);
          drawSideCasting(ctx, cur.table_w / 2, cur.table_h, true, tc.ironHi, tc.ironLo, tc.gem);

          // Gothic diamond sights inlaid along wood rails
          ctx.fillStyle = tc.ironHi;
          for (const fx of [0.14, 0.25, 0.36, 0.64, 0.75, 0.86]) {
            const sx = cur.table_w * fx;
            for (const sy of [-FRAME_PAD * 0.54, cur.table_h + FRAME_PAD * 0.54]) {
              ctx.beginPath();
              ctx.moveTo(sx, sy - 4);
              ctx.lineTo(sx + 5, sy);
              ctx.lineTo(sx, sy + 4);
              ctx.lineTo(sx - 5, sy);
              ctx.closePath();
              ctx.fill();
            }
          }
          for (const fy of [0.25, 0.5, 0.75]) {
            const sy = cur.table_h * fy;
            for (const sx of [-FRAME_PAD * 0.54, cur.table_w + FRAME_PAD * 0.54]) {
              ctx.beginPath();
              ctx.moveTo(sx, sy - 5);
              ctx.lineTo(sx + 4, sy);
              ctx.lineTo(sx, sy + 5);
              ctx.lineTo(sx - 4, sy);
              ctx.closePath();
              ctx.fill();
            }
          }

          // 4. Deep Recessed Leather-Lattice Pocket Wells
          for (const [px, py] of cur.pockets) {
            // Forged iron rim collar
            ctx.fillStyle = '#06070a';
            ctx.strokeStyle = tc.ironLo;
            ctx.lineWidth = 3.2;
            ctx.beginPath();
            ctx.arc(px, py, cur.pocket_r + 2, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();

            // Subtle leather net cross-hatch inside dark pocket rim
            ctx.save();
            ctx.beginPath();
            ctx.arc(px, py, cur.pocket_r, 0, Math.PI * 2);
            ctx.clip();
            const pg = ctx.createRadialGradient(px + 2, py + 3, 3, px, py, cur.pocket_r);
            pg.addColorStop(0, '#000000');
            pg.addColorStop(0.7, '#06070a');
            pg.addColorStop(1, '#26201c');
            ctx.fillStyle = pg;
            ctx.fillRect(px - cur.pocket_r, py - cur.pocket_r, cur.pocket_r * 2, cur.pocket_r * 2);

            ctx.strokeStyle = 'rgba(180, 150, 115, 0.16)';
            ctx.lineWidth = 1;
            for (let k = -cur.pocket_r; k <= cur.pocket_r; k += 8) {
              ctx.beginPath();
              ctx.moveTo(px + k, py - cur.pocket_r);
              ctx.lineTo(px + k + 12, py + cur.pocket_r);
              ctx.moveTo(px + k, py + cur.pocket_r);
              ctx.lineTo(px + k + 12, py - cur.pocket_r);
              ctx.stroke();
            }
            ctx.restore();
          }

          // 5. Replay Interpolation & Synced Collision Foley
          const rp = replayRef.current;
          let drawBalls: BilliardBall[] = cur.balls;

          if (rp.playing && rp.frames.length >= 2) {
            const elapsed = (now - rp.startMs) / 1000;
            if (elapsed <= 0) {
              const f0 = rp.frames[0];
              const m: BilliardBall[] = [];
              for (let i = 1; i + 2 < f0.length; i += 3) {
                m.push({ id: f0[i], x: f0[i + 1], y: f0[i + 2], potted: false });
              }
              drawBalls = m;
            } else if (elapsed >= rp.duration) {
              rp.playing = false;
              drawBalls = cur.balls;
            } else {
              for (let ei = 0; ei < rp.events.length; ei++) {
                const ev = rp.events[ei];
                if (ev.t <= elapsed && !rp.firedEvents.has(ei)) {
                  rp.firedEvents.add(ei);
                  if (ev.kind === 'ball') {
                    sound.playClack(ev.speed ?? 0.65);
                    if ((ev.speed || 0) > 0.72) {
                      triggerBoardShake(stageRef.current, 'small');
                    }
                  } else if (ev.kind === 'rail') {
                    sound.play('rail');
                  } else if (ev.kind === 'pocket') {
                    sound.play('pocket');
                    haptic('move');
                    if (ev.pocket != null && cur.pockets[ev.pocket]) {
                      const [px, py] = cur.pockets[ev.pocket];
                      rp.pottedFlash.push({ x: px, y: py, startMs: now });
                    }
                  }
                }
              }

              let idx = 0;
              while (idx + 1 < rp.frames.length - 1 && rp.frames[idx + 1][0] < elapsed) idx++;
              const fa = rp.frames[idx];
              const fb = rp.frames[Math.min(rp.frames.length - 1, idx + 1)];
              const span = Math.max(0.0001, fb[0] - fa[0]);
              const alpha = Math.max(0, Math.min(1, (elapsed - fa[0]) / span));

              const mapB = new Map<number, [number, number]>();
              for (let i = 1; i + 2 < fb.length; i += 3) mapB.set(fb[i], [fb[i + 1], fb[i + 2]]);
              const interp: BilliardBall[] = [];
              for (let i = 1; i + 2 < fa.length; i += 3) {
                const bid = fa[i];
                const bPt = mapB.get(bid);
                if (bPt) {
                  interp.push({
                    id: bid,
                    x: fa[i + 1] + (bPt[0] - fa[i + 1]) * alpha,
                    y: fa[i + 2] + (bPt[1] - fa[i + 2]) * alpha,
                    potted: false,
                  });
                }
              }
              drawBalls = interp;
            }
          }

          rp.pottedFlash = rp.pottedFlash.filter((pf) => now - pf.startMs < 460);
          for (const pf of rp.pottedFlash) {
            const p = (now - pf.startMs) / 460;
            ctx.strokeStyle = `rgba(250, 204, 21, ${(1 - p).toFixed(2)})`;
            ctx.lineWidth = 3 * (1 - p);
            ctx.beginPath();
            ctx.arc(pf.x, pf.y, cur.pocket_r * (0.7 + p * 0.9), 0, Math.PI * 2);
            ctx.stroke();
          }

          const place = placingRef.current;
          const renderedBalls = drawBalls.map((b) =>
            b.id === 0 && place && !rp.playing ? { ...b, x: place.x, y: place.y, potted: false } : b,
          );
          const cueBall = renderedBalls.find((b) => b.id === 0 && !b.potted);

          // 6. Crisp Aiming Reticle & Ghost Ball (Ref #1 & #2)
          const canShowAim =
            cur.can_act &&
            !rp.playing &&
            cueBall &&
            (cur.phase === 'aim' || cur.phase === 'break' || (cur.phase === 'ball_in_hand' && place?.valid));

          if (canShowAim && cueBall) {
            const guide = computeAimGuide(
              renderedBalls,
              cueBall.x,
              cueBall.y,
              aimRef.current,
              cur.table_w,
              cur.table_h,
              cur.ball_r,
            );

            const seat = mySeatRef.current;
            const myGrp = seat != null ? cur.groups[seat] : null;
            let illegalHit = false;
            if (guide.hitBall && !cur.is_break && myGrp !== null) {
              const myLeft = renderedBalls.some(
                (b) => !b.potted && (myGrp === 'solid' ? b.id >= 1 && b.id <= 7 : b.id >= 9 && b.id <= 15),
              );
              if (myLeft) {
                if (guide.hitBall.id === 8) illegalHit = true;
                else if (myGrp === 'solid' && guide.hitBall.id > 7) illegalHit = true;
                else if (myGrp === 'stripe' && guide.hitBall.id < 9) illegalHit = true;
              } else if (guide.hitBall.id !== 8) {
                illegalHit = true;
              }
            } else if (guide.hitBall && !cur.is_break && myGrp === null && guide.hitBall.id === 8) {
              illegalHit = true;
            }

            const lineColor = illegalHit ? 'rgba(239, 68, 68, 0.92)' : 'rgba(248, 244, 232, 0.94)';
            ctx.save();
            ctx.strokeStyle = 'rgba(0,0,0,0.5)';
            ctx.lineWidth = 4.2;
            ctx.beginPath();
            ctx.moveTo(cueBall.x, cueBall.y);
            ctx.lineTo(guide.gx, guide.gy);
            ctx.stroke();

            ctx.strokeStyle = lineColor;
            ctx.lineWidth = 2.2;
            ctx.beginPath();
            ctx.moveTo(cueBall.x, cueBall.y);
            ctx.lineTo(guide.gx, guide.gy);
            ctx.stroke();

            // Target reticle circle (Ref #2 crosshair style)
            ctx.beginPath();
            ctx.arc(guide.gx, guide.gy, cur.ball_r, 0, Math.PI * 2);
            ctx.stroke();

            if (illegalHit) {
              ctx.beginPath();
              ctx.moveTo(guide.gx - 7, guide.gy - 7);
              ctx.lineTo(guide.gx + 7, guide.gy + 7);
              ctx.moveTo(guide.gx + 7, guide.gy - 7);
              ctx.lineTo(guide.gx - 7, guide.gy + 7);
              ctx.stroke();
            } else if (guide.hitBall && guide.objDir) {
              ctx.strokeStyle = 'rgba(250, 204, 21, 0.95)';
              ctx.lineWidth = 2.6;
              ctx.beginPath();
              ctx.moveTo(guide.hitBall.x, guide.hitBall.y);
              ctx.lineTo(guide.hitBall.x + guide.objDir.x * 115, guide.hitBall.y + guide.objDir.y * 115);
              ctx.stroke();

              if (guide.deflectDir) {
                ctx.strokeStyle = 'rgba(248, 244, 232, 0.72)';
                ctx.lineWidth = 2.0;
                ctx.beginPath();
                ctx.moveTo(guide.gx, guide.gy);
                ctx.lineTo(guide.gx + guide.deflectDir.x * 48, guide.gy + guide.deflectDir.y * 48);
                ctx.stroke();
              }
            } else if (guide.reflectDir) {
              ctx.strokeStyle = 'rgba(248, 244, 232, 0.6)';
              ctx.lineWidth = 1.8;
              ctx.beginPath();
              ctx.moveTo(guide.gx, guide.gy);
              ctx.lineTo(guide.gx + guide.reflectDir.x * 65, guide.gy + guide.reflectDir.y * 65);
              ctx.stroke();
            }
            ctx.restore();
          }

          // 7. Balls
          for (const b of renderedBalls) {
            if (b.potted) continue;
            drawBall(
              ctx,
              b.id,
              b.x,
              b.y,
              cur.ball_r,
              b.id === 0 ? spinRef.current.x : 0,
              b.id === 0 ? spinRef.current.y : 0,
            );
          }

          if (place && cueBall && !rp.playing) {
            ctx.save();
            ctx.strokeStyle = place.valid ? '#4ade80' : '#ef4444';
            ctx.lineWidth = 2.8;
            ctx.setLineDash([6, 4]);
            ctx.beginPath();
            ctx.arc(cueBall.x, cueBall.y, cur.ball_r + 10, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();
          }

          // 8. Sculpted Gothic Cue Stick
          const inLunge = rp.playing && now < rp.lungeUntilMs;
          if ((canShowAim || inLunge) && cueBall) {
            const ang = inLunge ? rp.shotAngle : aimRef.current;
            const pullback = inLunge
              ? Math.max(0, ((rp.startMs - now) / 85) * rp.shotPower * 78)
              : 14 + powerRef.current * 86;
            ctx.save();
            ctx.translate(cueBall.x, cueBall.y);
            ctx.rotate(ang + Math.PI);
            ctx.translate(cur.ball_r + pullback, 0);
            drawGothicCue(ctx, cueIdRef.current, 330, now, 1.0);
            ctx.restore();
          }

          ctx.restore();
          ctx.restore();
        }
      }
      raf = requestAnimationFrame(render);
    };

    raf = requestAnimationFrame(render);
    return () => cancelAnimationFrame(raf);
  }, []);

  const seatBallSlots = useMemo(() => {
    const aliveIds = new Set(st.balls.filter((b) => !b.potted).map((b) => b.id));
    return [0, 1].map((sIdx) => {
      const grp = st.groups[sIdx];
      if (!grp) return { groupLabel: 'میز باز', ids: [] as number[] };
      const all = grp === 'solid' ? [1, 2, 3, 4, 5, 6, 7] : [9, 10, 11, 12, 13, 14, 15];
      const rem = all.filter((id) => aliveIds.has(id));
      return {
        groupLabel: grp === 'solid' ? 'توپ کامل (۱-۷)' : 'راه‌راه (۹-۱۵)',
        ids: rem.length > 0 ? rem : aliveIds.has(8) ? [8] : [],
      };
    });
  }, [st.balls, st.groups]);

  const activeTurn = st.turn;
  const isMyTurn = mySeat !== null && st.can_act && !replayRef.current.playing;
  const activeCueMeta = GOTHIC_CUES.find((c) => c.id === cueId) || GOTHIC_CUES[0];

  const handleSpinTap = (e: PointerEvent) => {
    const el = e.currentTarget as HTMLElement;
    const rect = el.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const ny = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
    const len = Math.hypot(nx, ny);
    const scale = len > 0.85 ? 0.85 / len : 1;
    setSpin({ x: nx * scale, y: ny * scale });
  };

  return (
    <div class="billiards-shell">
      {/* Ornate Gothic Pool HUD (Ref #1 & #2) */}
      <div class="pool-hud">
        {[0, 1].map((idx) => {
          const s = room.seats[idx];
          const slots = seatBallSlots[idx];
          const isTurn = activeTurn === idx && st.phase !== 'over';
          const showEmote = lastEmote && lastEmote.seat === idx;
          return (
            <div
              key={idx}
              class={`pool-player-card${isTurn ? ' active' : ''}${idx === mySeat ? ' mine' : ''}`}
            >
              <GothicCorners variant={isTurn ? 'crimson' : 'iron'} size={15} />
              <div class="pool-player-head">
                <div style={{ display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                  <span class="pool-crest-avatar">{(s?.name || 'L')[0]}</span>
                  <span class="pool-player-name">{s?.name || `بازیکن ${toFa(idx + 1)}`}</span>
                </div>
                <span class="pool-player-grp">{slots.groupLabel}</span>
                {showEmote && <span class="seat-emote-pop"><EmoteIcon emote={lastEmote.emote} size={18} /></span>}
              </div>
              <div class="pool-ball-slots">
                {slots.ids.length === 0
                  ? Array.from({ length: 7 }).map((_, k) => <span key={k} class="pool-slot empty" />)
                  : slots.ids.map((bid) => (
                      <span
                        key={bid}
                        class={`pool-slot filled${bid >= 9 ? ' stripe' : ''}${bid === 8 ? ' eight' : ''}`}
                        style={{ backgroundColor: BALL_COLORS[bid] }}
                      >
                        {bid}
                      </span>
                    ))}
              </div>
            </div>
          );
        })}
      </div>

      {/* Gothic Notice Plaque + Spin Reticle & Cue Switcher */}
      <div class="pool-toolbar">
        <div class={`pool-notice${isMyTurn ? ' my-turn' : ''}${st.foul_reason ? ' foul' : ''}`}>
          {st.notice}
        </div>
        <div class="pool-quick-btns">
          <button
            type="button"
            class={`pool-tool-btn${spin.x !== 0 || spin.y !== 0 ? ' active' : ''}`}
            onClick={() => {
              sound.play('ui');
              setSpinOpen((v) => !v);
            }}
            title="تنظیم اسپین توپ سفید"
          >
            <span class="hud-spin-ball">
              <span
                class="hud-spin-dot"
                style={{
                  transform: `translate(${(spin.x * 6).toFixed(1)}px, ${(-spin.y * 6).toFixed(1)}px)`,
                }}
              />
            </span>
            <span>اسپین</span>
          </button>

          <button
            type="button"
            class="pool-tool-btn"
            onClick={() => {
              sound.play('ui');
              setCueModalOpen(true);
            }}
            title="انتخاب چوب گوتیک"
          >
            <MiniSigil kind="cues" size={17} />
            <span>{activeCueMeta.title}</span>
          </button>

          <button
            type="button"
            class="pool-tool-btn"
            onClick={() => {
              sound.play('ui');
              setPortrait((p) => !p);
            }}
            title="چرخش نمای میز"
            aria-label="چرخش نمای میز"
          >
            <MiniSigil kind="rotate" size={16} />
          </button>
        </div>
      </div>

      {/* Main Canvas Stage + Gothic Iron Potted Ball Return Tube */}
      <div ref={stageRef} class={`pool-stage${portrait ? ' is-portrait' : ' is-landscape'}`}>
        <canvas
          ref={canvasRef}
          class={`pool-canvas${portrait ? ' portrait' : ' landscape'}`}
          onPointerDown={onCanvasPointerDown as any}
          onPointerMove={onCanvasPointerMove as any}
          onPointerUp={onCanvasPointerUp as any}
          onPointerCancel={onCanvasPointerUp as any}
        />

        <div class="pool-potted-rail" aria-label="توپ‌های پاکت‌شده">
          <span class="pool-rail-lbl">پاکت</span>
          <div class="pool-rail-balls">
            {st.potted_order.length === 0 ? (
              <span class="pool-rail-empty">—</span>
            ) : (
              st.potted_order.map((bid) => (
                <span
                  key={bid}
                  class={`pool-slot filled${bid >= 9 ? ' stripe' : ''}${bid === 8 ? ' eight' : ''}`}
                  style={{ backgroundColor: BALL_COLORS[bid] }}
                >
                  {bid}
                </span>
              ))
            )}
          </div>
        </div>
      </div>

      {isMyTurn && st.phase === 'ball_in_hand' && placingCue && (
        <div class="pool-bih-bar">
          <span>
            {placingCue.valid
              ? 'توپ سفید را روی میز جابه‌جا کن و تأیید کن (یا مستقیم ضربه بزن)'
              : 'این نقطه با توپ یا دهانه پاکت تداخل دارد'}
          </span>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            disabled={!placingCue.valid}
            onClick={confirmCuePlacement}
          >
            تأیید محل توپ
          </button>
        </div>
      )}

      {/* Surgical Fine-Aim Vernier Wheel + Pullback Cue Power Chamber */}
      <div class="pool-controls-dock">
        <div class="pool-vernier-row">
          <button
            type="button"
            class="vernier-step-btn"
            disabled={!isMyTurn}
            onPointerDown={() => startHoldAim(-1)}
            onPointerUp={stopHoldAim}
            onPointerLeave={stopHoldAim}
            onPointerCancel={stopHoldAim}
            aria-label="تنظیم فوق‌دقیق چپ"
          >
            ‹
          </button>
          <div
            class={`vernier-wheel${isMyTurn ? ' ready' : ''}`}
            style={{ backgroundPositionX: `${vernierOffset.toFixed(1)}px` }}
            onPointerDown={onVernierDown as any}
            onPointerMove={onVernierMove as any}
            onPointerUp={onVernierUp}
            onPointerCancel={onVernierUp}
          >
            <span class="vernier-wheel-lbl">چرخ تنظیم فوق‌دقیق زاویه</span>
          </div>
          <button
            type="button"
            class="vernier-step-btn"
            disabled={!isMyTurn}
            onPointerDown={() => startHoldAim(1)}
            onPointerUp={stopHoldAim}
            onPointerLeave={stopHoldAim}
            onPointerCancel={stopHoldAim}
            aria-label="تنظیم فوق‌دقیق راست"
          >
            ›
          </button>
        </div>

        <div
          ref={powerTrackRef}
          class={`pool-power-track${isMyTurn ? ' ready' : ''}${draggingPower ? ' pulling' : ''}`}
          onPointerDown={onPowerDown as any}
          onPointerMove={onPowerMove as any}
          onPointerUp={onPowerUp as any}
          onPointerCancel={() => {
            setDraggingPower(false);
            setPower(0);
          }}
        >
          <div class="pool-power-fill" style={{ width: `${Math.round(power * 100)}%` }} />
          <span class="pool-power-label">
            {!isMyTurn
              ? st.phase === 'animating'
                ? 'توپ‌ها در حال حرکت...'
                : 'منتظر ضربه حریف...'
              : draggingPower
                ? power < 0.06
                  ? 'رها کن برای لغو ضربه'
                  : `قدرت ضربه: ${toFa(Math.round(power * 100))}٪ — رها کن برای شلیک`
                : 'کشیدن چوب و تعیین قدرت ضربه'}
          </span>
        </div>

        <EmoteBar onEmote={onEmote} disabled={room.spectator} />
      </div>

      {/* Spin / English Modal */}
      {spinOpen && (
        <div class="modal-backdrop" role="dialog" aria-modal="true" onClick={() => setSpinOpen(false)}>
          <div class="modal-card pool-mini-modal" onClick={(e) => e.stopPropagation()}>
            <GothicCorners variant="iron" size={20} />
            <div class="modal-head">
              <h3>اسپین و کات توپ سفید</h3>
              <button class="icon-btn" onClick={() => setSpinOpen(false)} aria-label="بستن">
                <UiIcon name="close" size={15} />
              </button>
            </div>
            <p style={{ fontSize: 12.5, color: 'var(--text-dim)', margin: '0 0 12px' }}>
              نقطه سرخ را جابه‌جا کن: بالا = دنباله (Follow)، پایین = برگشت (Draw)، چپ/راست = پیچ باند.
            </p>
            <div
              class="spin-pad-ball"
              onPointerDown={handleSpinTap as any}
              onPointerMove={(e: any) => {
                if (e.buttons === 1) handleSpinTap(e);
              }}
            >
              <div class="spin-pad-cross-h" />
              <div class="spin-pad-cross-v" />
              <div
                class="spin-pad-dot"
                style={{ left: `${50 + spin.x * 42}%`, top: `${50 - spin.y * 42}%` }}
              />
            </div>
            <div class="play-actions-row" style={{ marginTop: 14 }}>
              <button
                type="button"
                class="btn btn-ghost"
                onClick={() => {
                  sound.play('ui');
                  setSpin({ x: 0, y: 0 });
                }}
              >
                مرکز توپ
              </button>
              <button
                type="button"
                class="btn btn-primary"
                onClick={() => {
                  sound.play('ui');
                  setSpinOpen(false);
                }}
              >
                تأیید
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 7 Sculpted Gothic Cues Selector Modal */}
      {cueModalOpen && (
        <div class="modal-backdrop" role="dialog" aria-modal="true" onClick={() => setCueModalOpen(false)}>
          <div class="modal-card pool-cue-modal" onClick={(e) => e.stopPropagation()}>
            <GothicCorners variant="gold" size={20} />
            <div class="modal-head">
              <h3>کلکسیون چوب‌های گوتیک</h3>
              <button class="icon-btn" onClick={() => setCueModalOpen(false)} aria-label="بستن">
                <UiIcon name="close" size={15} />
              </button>
            </div>
            <div class="cue-list">
              {GOTHIC_CUES.map((c) => {
                const active = cueId === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    class={`cue-option${active ? ' active' : ''}`}
                    onClick={() => {
                      sound.play('ui');
                      setCueId(c.id);
                      saveCueChoice(c.id);
                      setCueModalOpen(false);
                    }}
                  >
                    <div class="cue-option-head">
                      <strong>{c.title}</strong>
                      <span>{active ? 'انتخاب‌شده' : c.subtitle}</span>
                    </div>
                    <CuePreviewCanvas cueId={c.id} />
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

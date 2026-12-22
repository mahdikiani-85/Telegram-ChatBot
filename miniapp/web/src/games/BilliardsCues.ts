/**
 * 7 Hand-Sculpted Death Note Gothic Billiard Cues (Canvas 2D High-Detail Renderer)
 * Modeled directly after Reference Sheet #3:
 * 1. detective   — Ivory ash & forged obsidian filigree with crimson/silver collars
 * 2. bat_cross   — Gothic silver Bat-Wing Cross guard, glowing ruby cabochon & hanging chain
 * 3. barbed      — Grained dark walnut wrapped in 3D forged-iron barbed thorn vines
 * 4. lightning   — Jet-carbon cue with spiked collars & dual crackling crimson-white lightning
 * 5. studded     — Dark gunmetal armored war-cue with crimson flutes & spiked mace collars
 * 6. skull_crown — Cathedral gold/silver stained-glass filigree with winged skull & 3-spire crown
 * 7. crystal     — Faceted translucent blood-ruby crystal core with gothic silver filigree & spear gem
 */

export interface GothicCueMeta {
  id: string;
  title: string;
  subtitle: string;
  accent: string;
}

export const GOTHIC_CUES: GothicCueMeta[] = [
  { id: 'detective', title: 'کلاسیک ال', subtitle: 'چوب اش و ابسیدین با تذهیب نقره‌ای کارآگاه', accent: '#cbd5e1' },
  { id: 'bat_cross', title: 'خفاش‌صلیب', subtitle: 'محافظ بال‌خفاشی نقره، یاقوت سرخ و زنجیر آویز', accent: '#ef4444' },
  { id: 'barbed', title: 'سیم‌خاردار', subtitle: 'چوب گردوی تیره با پیچش خارهای آهنین سه‌بعدی', accent: '#d97706' },
  { id: 'lightning', title: 'صاعقه کیرا', subtitle: 'کربن سیاه با رگه‌های دوشاخه آذرخش سرخ', accent: '#f43f5e' },
  { id: 'studded', title: 'زرهی گوتیک', subtitle: 'فولاد تیره شیاردار با حلقه‌های میخ‌دار جنگی', accent: '#dc2626' },
  { id: 'skull_crown', title: 'تاج شینیگامی', subtitle: 'تذهیب کلیسایی طلا و نقره با جمجمه بالدار و تاج', accent: '#eab308' },
  { id: 'crystal', title: 'کریستال خونین', subtitle: 'بلور یاقوتی تراش‌خورده با قفس نقره‌ای و نیزه سرخ', accent: '#fb7185' },
];

const CUE_STORAGE_KEY = 'arena_billiards_cue_v1';

export function loadSavedCue(): string {
  try {
    const v = localStorage.getItem(CUE_STORAGE_KEY);
    if (v && GOTHIC_CUES.some((c) => c.id === v)) return v;
  } catch {}
  return 'bat_cross';
}

export function saveCueChoice(id: string): void {
  try {
    localStorage.setItem(CUE_STORAGE_KEY, id);
  } catch {}
}

function drawMetallicRing(
  ctx: CanvasRenderingContext2D,
  x: number,
  w: number,
  r: number,
  hi: string,
  mid: string,
  lo: string,
) {
  const g = ctx.createLinearGradient(0, -r, 0, r);
  g.addColorStop(0, lo);
  g.addColorStop(0.28, hi);
  g.addColorStop(0.6, mid);
  g.addColorStop(1, '#07090d');
  ctx.fillStyle = g;
  ctx.fillRect(x - w / 2, -r, w, r * 2);
}

function drawRubyGem(ctx: CanvasRenderingContext2D, cx: number, cy: number, rx: number, ry: number) {
  const g = ctx.createRadialGradient(cx - rx * 0.3, cy - ry * 0.3, 0.5, cx, cy, Math.max(rx, ry));
  g.addColorStop(0, '#ffe4e6');
  g.addColorStop(0.35, '#ef4444');
  g.addColorStop(0.8, '#881337');
  g.addColorStop(1, '#2a050d');
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = '#fda4af';
  ctx.lineWidth = 0.7;
  ctx.stroke();
}

/**
 * Draw a sculpted gothic billiard cue horizontally along +X:
 * Tip at x = 0 (facing left toward cue ball), ornate pommel around x = length.
 */
export function drawGothicCue(
  ctx: CanvasRenderingContext2D,
  cueId: string,
  length: number,
  animTimeMs = 0,
  scaleThickness = 1.0,
): void {
  const tipR = 3.1 * scaleThickness;
  const buttR = 7.4 * scaleThickness;
  const bodyEnd = length * 0.92;
  const rAt = (x: number) => tipR + ((buttR - tipR) * Math.max(0, x - 12)) / Math.max(1, bodyEnd - 12);

  ctx.save();
  // Realistic cast shadow onto felt
  ctx.save();
  ctx.fillStyle = 'rgba(0, 0, 0, 0.52)';
  ctx.beginPath();
  ctx.moveTo(2, tipR + 3);
  ctx.lineTo(bodyEnd + 10, buttR + 5);
  ctx.lineTo(bodyEnd + 10, -buttR + 7);
  ctx.lineTo(2, -tipR + 5);
  ctx.closePath();
  ctx.filter = 'blur(2.5px)';
  ctx.fill();
  ctx.restore();

  // 1. Chalked Leather Tip & Bone/Silver Ferrule
  ctx.fillStyle = cueId === 'crystal' || cueId === 'lightning' ? '#e11d48' : '#38bdf8';
  ctx.beginPath();
  ctx.roundRect(0, -tipR, 5.5, tipR * 2, [2.5, 0, 0, 2.5]);
  ctx.fill();

  drawMetallicRing(
    ctx,
    9.5,
    8,
    tipR * 1.02,
    '#ffffff',
    cueId === 'lightning' || cueId === 'studded' ? '#94a3b8' : '#efe5cf',
    '#475569',
  );

  // 2. Main Tapered Forearm Shaft
  const shaftGrad = ctx.createLinearGradient(0, -buttR, 0, buttR);
  if (cueId === 'detective') {
    shaftGrad.addColorStop(0, '#9c835e');
    shaftGrad.addColorStop(0.28, '#f8edd6');
    shaftGrad.addColorStop(0.62, '#cfb68b');
    shaftGrad.addColorStop(1, '#5c4930');
  } else if (cueId === 'barbed') {
    shaftGrad.addColorStop(0, '#3d2817');
    shaftGrad.addColorStop(0.3, '#9a6f48');
    shaftGrad.addColorStop(0.65, '#5c3c22');
    shaftGrad.addColorStop(1, '#1f1209');
  } else if (cueId === 'lightning' || cueId === 'studded') {
    shaftGrad.addColorStop(0, '#1e2430');
    shaftGrad.addColorStop(0.28, '#5a657a');
    shaftGrad.addColorStop(0.6, '#191d26');
    shaftGrad.addColorStop(1, '#06070a');
  } else if (cueId === 'skull_crown') {
    shaftGrad.addColorStop(0, '#6b5c43');
    shaftGrad.addColorStop(0.3, '#f3ebd8');
    shaftGrad.addColorStop(0.62, '#b8aa90');
    shaftGrad.addColorStop(1, '#3d3529');
  } else if (cueId === 'crystal') {
    shaftGrad.addColorStop(0, '#4c0519');
    shaftGrad.addColorStop(0.28, '#fda4af');
    shaftGrad.addColorStop(0.58, '#be123c');
    shaftGrad.addColorStop(1, '#29030d');
  } else {
    // bat_cross
    shaftGrad.addColorStop(0, '#333947');
    shaftGrad.addColorStop(0.3, '#cbd5e1');
    shaftGrad.addColorStop(0.62, '#64748b');
    shaftGrad.addColorStop(1, '#171b24');
  }

  ctx.beginPath();
  ctx.moveTo(13.5, -tipR);
  ctx.lineTo(bodyEnd, -buttR);
  ctx.lineTo(bodyEnd, buttR);
  ctx.lineTo(13.5, tipR);
  ctx.closePath();
  ctx.fillStyle = shaftGrad;
  ctx.fill();
  ctx.strokeStyle = '#090b10';
  ctx.lineWidth = 0.9;
  ctx.stroke();

  // 3. Forged Obsidian / Crimson Handle Wrap (48% .. 90%)
  const gripStart = bodyEnd * 0.48;
  const gripEnd = bodyEnd * 0.96;
  if (cueId !== 'crystal' && cueId !== 'barbed') {
    ctx.beginPath();
    ctx.moveTo(gripStart, -rAt(gripStart));
    ctx.lineTo(gripEnd, -rAt(gripEnd));
    ctx.lineTo(gripEnd, rAt(gripEnd));
    ctx.lineTo(gripStart, rAt(gripStart));
    ctx.closePath();
    const gWrap = ctx.createLinearGradient(0, -buttR, 0, buttR);
    gWrap.addColorStop(0, '#11141c');
    gWrap.addColorStop(0.3, '#384050');
    gWrap.addColorStop(0.65, '#12151d');
    gWrap.addColorStop(1, '#040507');
    ctx.fillStyle = gWrap;
    ctx.fill();
  }

  // 4. Intricate Per-Cue Gothic Artistry (Reference #3)
  if (cueId === 'detective') {
    // Crimson & polished silver gothic points + diamond filigree
    ctx.fillStyle = '#991b1b';
    for (let i = 0; i < 2; i++) {
      const ySign = i === 0 ? -1 : 1;
      ctx.beginPath();
      ctx.moveTo(gripStart, ySign * rAt(gripStart) * 0.85);
      ctx.lineTo(gripStart - length * 0.22, ySign * 0.6);
      ctx.lineTo(gripStart, ySign * 1.2);
      ctx.closePath();
      ctx.fill();
    }
    drawMetallicRing(ctx, gripStart, 5, rAt(gripStart) + 0.5, '#f8fafc', '#94a3b8', '#334155');
    drawMetallicRing(ctx, gripStart + 5, 3, rAt(gripStart) + 0.3, '#fca5a5', '#dc2626', '#450a0a');
    drawMetallicRing(ctx, gripEnd, 6, rAt(gripEnd) + 0.5, '#f8fafc', '#94a3b8', '#334155');

    // Silver gothic lancet diamonds along grip
    for (let x = gripStart + 22; x < gripEnd - 14; x += 24) {
      ctx.strokeStyle = '#e2e8f0';
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.moveTo(x - 8, 0);
      ctx.lineTo(x, -rAt(x) * 0.62);
      ctx.lineTo(x + 8, 0);
      ctx.lineTo(x, rAt(x) * 0.62);
      ctx.closePath();
      ctx.stroke();
      drawRubyGem(ctx, x, 0, 2.2, 1.8);
    }
    // Silver gothic finial cap
    drawMetallicRing(ctx, bodyEnd + 4, 8, buttR * 0.95, '#f8fafc', '#cbd5e1', '#334155');
  } else if (cueId === 'bat_cross') {
    // Reference #3 Cue #1: Crimson diamond inlays, hanging silver chain, sculpted Bat-Wing Cross + Ruby!
    for (const frac of [0.36, 0.52, 0.70, 0.86]) {
      const rx = bodyEnd * frac;
      const rr = rAt(rx) + 0.9;
      drawMetallicRing(ctx, rx, 5, rr, '#f1f5f9', '#64748b', '#1e293b');
      drawRubyGem(ctx, rx, 0, 2.8, 2.1);
    }
    // Hanging silver rosary chain drape under handle
    ctx.strokeStyle = '#cbd5e1';
    ctx.lineWidth = 1.1;
    ctx.setLineDash([2.2, 2]);
    ctx.beginPath();
    ctx.moveTo(bodyEnd * 0.54, rAt(bodyEnd * 0.54));
    ctx.quadraticCurveTo(bodyEnd * 0.72, buttR + 9 * scaleThickness, bodyEnd * 0.90, buttR);
    ctx.stroke();
    ctx.setLineDash([]);

    // Sculpted Bat-Wing Cross Guard Pommel
    const px = bodyEnd + 5;
    const wingSpan = buttR * 2.45;
    const wingG = ctx.createLinearGradient(px - 8, -wingSpan, px + 14, wingSpan);
    wingG.addColorStop(0, '#f1f5f9');
    wingG.addColorStop(0.5, '#64748b');
    wingG.addColorStop(1, '#1e293b');
    ctx.fillStyle = wingG;
    ctx.strokeStyle = '#090b10';
    ctx.lineWidth = 1.2;

    // Upper & lower bat wings
    for (const s of [-1, 1]) {
      ctx.beginPath();
      ctx.moveTo(px - 5, s * buttR * 0.7);
      ctx.quadraticCurveTo(px - 2, s * wingSpan * 1.05, px + 9, s * wingSpan * 0.92);
      ctx.quadraticCurveTo(px + 5, s * wingSpan * 0.55, px + 11, s * wingSpan * 0.35);
      ctx.lineTo(px + 18, 0);
      ctx.lineTo(px - 4, 0);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
    // Center cross & glowing ruby cabochon
    drawRubyGem(ctx, px + 3, 0, 4.6 * scaleThickness, 3.6 * scaleThickness);
  } else if (cueId === 'barbed') {
    // Reference #3 Cue #2: Dark grained walnut + crimson leather wrap + 3D iron barbed wire thorns!
    // Wood grain lines
    ctx.strokeStyle = 'rgba(20, 10, 4, 0.45)';
    ctx.lineWidth = 0.9;
    for (const off of [-0.45, 0.1, 0.5]) {
      ctx.beginPath();
      ctx.moveTo(25, tipR * off);
      ctx.lineTo(bodyEnd, buttR * off);
      ctx.stroke();
    }
    // Dark leather band near butt
    drawMetallicRing(ctx, bodyEnd * 0.78, 26, rAt(bodyEnd * 0.78) + 0.4, '#451a1d', '#1c0d0f', '#090506');
    drawMetallicRing(ctx, bodyEnd * 0.95, 7, buttR + 0.8, '#e2e8f0', '#64748b', '#1e293b');

    // Criss-crossing 3D Metallic Barbed Wire + Sharp Thorns
    for (let x = bodyEnd * 0.22; x < bodyEnd * 0.9; x += 17) {
      const rr = rAt(x) + 1.1;
      // Dark shadow wire
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      ctx.moveTo(x - 6, -rr);
      ctx.lineTo(x + 6, rr);
      ctx.stroke();
      // Bright silver wire highlight
      ctx.strokeStyle = '#e2e8f0';
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(x - 6, -rr);
      ctx.lineTo(x + 6, rr);
      ctx.stroke();
      // Sharp 4-point barb spikes
      ctx.strokeStyle = '#f8fafc';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(x - 3.5, -2.5);
      ctx.lineTo(x + 3.5, 2.5);
      ctx.moveTo(x + 2.5, -3.5);
      ctx.lineTo(x - 2.5, 3.5);
      ctx.stroke();
    }
  } else if (cueId === 'lightning') {
    // Reference #3 Cue #3: Black iron + crimson power rings + spiked silver collar + crackling lightning!
    for (const frac of [0.24, 0.34, 0.48, 0.80, 0.90]) {
      const rx = bodyEnd * frac;
      const rr = rAt(rx) + 0.6;
      if (frac === 0.48) {
        drawMetallicRing(ctx, rx, 7, rr + 1.2, '#f8fafc', '#94a3b8', '#1e293b');
      } else {
        drawMetallicRing(ctx, rx, 4.5, rr, '#fda4af', '#e11d48', '#4c0519');
      }
    }
    drawMetallicRing(ctx, bodyEnd + 3, 7, buttR + 0.6, '#f8fafc', '#64748b', '#0f172a');

    // Dual-layer glowing crimson + white core lightning
    const tPhase = animTimeMs * 0.015;
    for (let branch = 0; branch < 2; branch++) {
      const sign = branch === 0 ? 1 : -0.7;
      ctx.save();
      ctx.shadowColor = '#f43f5e';
      ctx.shadowBlur = 10;
      ctx.strokeStyle = branch === 0 ? '#fb7185' : '#e11d48';
      ctx.lineWidth = branch === 0 ? 2.2 : 1.4;
      ctx.beginPath();
      const sx = bodyEnd * 0.30;
      ctx.moveTo(sx, 0);
      for (let x = sx + 10; x <= bodyEnd; x += 10) {
        const amp = rAt(x) * 0.95;
        const y = sign * Math.sin(x * 0.43 + tPhase + branch * 2.1) * amp;
        ctx.lineTo(x, y);
      }
      ctx.stroke();

      if (branch === 0) {
        ctx.shadowBlur = 0;
        ctx.strokeStyle = '#fff1f2';
        ctx.lineWidth = 0.85;
        ctx.stroke();
      }
      ctx.restore();
    }
  } else if (cueId === 'studded') {
    // Reference #3 Cue #4: Gunmetal armored cue with crimson longitudinal flutes & spiked mace collars!
    // Crimson longitudinal armor channel
    ctx.strokeStyle = '#dc2626';
    ctx.lineWidth = 1.9;
    ctx.beginPath();
    ctx.moveTo(bodyEnd * 0.25, 0);
    ctx.lineTo(bodyEnd * 0.94, 0);
    ctx.stroke();

    for (const frac of [0.36, 0.50, 0.66, 0.82, 0.95]) {
      const rx = bodyEnd * frac;
      const rr = rAt(rx) + 1.0;
      drawMetallicRing(ctx, rx, 7, rr, '#e2e8f0', '#475569', '#0f172a');
      // Sharp top & bottom iron spikes
      ctx.fillStyle = '#cbd5e1';
      ctx.beginPath();
      ctx.moveTo(rx - 2.4, -rr);
      ctx.lineTo(rx, -rr - 3.8 * scaleThickness);
      ctx.lineTo(rx + 2.4, -rr);
      ctx.moveTo(rx - 2.4, rr);
      ctx.lineTo(rx, rr + 3.8 * scaleThickness);
      ctx.lineTo(rx + 2.4, rr);
      ctx.fill();
    }
    drawMetallicRing(ctx, bodyEnd + 4, 8, buttR * 1.08, '#cbd5e1', '#475569', '#0f172a');
  } else if (cueId === 'skull_crown') {
    // Reference #3 Cue #5: Ornate cathedral stained-glass filigree, bat wings, ivory skull & crown!
    for (let x = bodyEnd * 0.34; x < bodyEnd * 0.88; x += 22) {
      const rr = rAt(x);
      // Stained-glass crimson arch window framed in antique gold
      ctx.fillStyle = '#991b1b';
      ctx.strokeStyle = '#eab308';
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(x - 7, 0);
      ctx.lineTo(x, -rr * 0.82);
      ctx.lineTo(x + 7, 0);
      ctx.lineTo(x, rr * 0.82);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
    // Winged Skull & Royal Ruby Medallion at Pommel
    const px = bodyEnd + 5;
    const crownR = buttR * 1.65;
    drawRubyGem(ctx, px + 3, 0, crownR, crownR * 0.92);
    // Mini gold crown spires extending right
    ctx.fillStyle = '#eab308';
    ctx.strokeStyle = '#291d09';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(px + crownR * 0.7, -crownR * 0.65);
    ctx.lineTo(px + crownR + 7, -crownR * 0.8);
    ctx.lineTo(px + crownR + 3, -crownR * 0.25);
    ctx.lineTo(px + crownR + 9, 0);
    ctx.lineTo(px + crownR + 3, crownR * 0.25);
    ctx.lineTo(px + crownR + 7, crownR * 0.8);
    ctx.lineTo(px + crownR * 0.7, crownR * 0.65);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    // Sculpted Ivory Skull emblem at collar
    ctx.fillStyle = '#f5efe2';
    ctx.beginPath();
    ctx.arc(px - 2, 0, buttR * 0.75, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#dc2626';
    ctx.beginPath();
    ctx.arc(px - 1, -1.8, 1.3, 0, Math.PI * 2);
    ctx.arc(px - 1, 1.8, 1.3, 0, Math.PI * 2);
    ctx.fill();
  } else if (cueId === 'crystal') {
    // Reference #3 Cue #7: Faceted glowing blood-ruby crystal shaft with silver filigree cages & spearhead!
    const pulse = 0.65 + 0.35 * Math.sin(animTimeMs * 0.009);
    // Facet highlight line along center ridge
    ctx.strokeStyle = `rgba(255, 228, 230, ${pulse.toFixed(2)})`;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(16, -0.5);
    ctx.lineTo(bodyEnd, -0.5);
    ctx.stroke();

    // Ornate silver filigree cages along shaft
    for (const frac of [0.30, 0.50, 0.70, 0.88]) {
      const rx = bodyEnd * frac;
      const rr = rAt(rx) + 0.9;
      drawMetallicRing(ctx, rx, 8, rr, '#ffffff', '#94a3b8', '#1e293b');
      drawRubyGem(ctx, rx, 0, 2.5, 1.8);
    }

    // Faceted Glowing Blood-Crystal Spearhead Pommel
    const px = bodyEnd;
    ctx.save();
    ctx.shadowColor = '#f43f5e';
    ctx.shadowBlur = 11;
    const cg = ctx.createLinearGradient(px, -buttR * 1.4, px + 18, buttR * 1.4);
    cg.addColorStop(0, '#ffe4e6');
    cg.addColorStop(0.4, '#f43f5e');
    cg.addColorStop(0.85, '#9f1239');
    cg.addColorStop(1, '#4c0519');
    ctx.fillStyle = cg;
    ctx.strokeStyle = '#fecdd3';
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    ctx.moveTo(px - 2, -buttR * 1.15);
    ctx.lineTo(px + 9, -buttR * 1.35);
    ctx.lineTo(px + 20, 0);
    ctx.lineTo(px + 9, buttR * 1.35);
    ctx.lineTo(px - 2, buttR * 1.15);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    // Inner crystal facet line
    ctx.beginPath();
    ctx.moveTo(px - 1, 0);
    ctx.lineTo(px + 19, 0);
    ctx.stroke();
    ctx.restore();
  }

  ctx.restore();
}

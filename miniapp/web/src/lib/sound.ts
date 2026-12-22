/**
 * Gothic Death Note Procedural Web Audio Engine
 * Follows audio-design skill principles:
 * - Bus architecture: SFX/UI -> Master Gain -> Limiter (DynamicsCompressor) -> Destination
 * - True headroom (never clips even during rapid card dealing bursts)
 * - Pitch & gain micro-variation on repeated foley to eliminate "machine-gun" fatigue
 * - Clean mute/unmute + automatic resume on user gesture
 */

const STORAGE_KEY = 'arena_sound_v1';

export type SoundKind =
  | 'move'
  | 'capture'
  | 'check'
  | 'card'
  | 'drop'
  | 'pop'
  | 'win'
  | 'lose'
  | 'turn'
  | 'error'
  | 'ruff'
  | 'ui'
  | 'cue'
  | 'rail'
  | 'pocket'
  | 'foul'
  | 'dice'
  | 'hop'
  | 'snake'
  | 'ladder'
  | 'shield'
  | 'curse'
  | 'portal';

class SoundEngine {
  private ctx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private sfxBus: GainNode | null = null;
  private uiBus: GainNode | null = null;
  public enabled: boolean;

  constructor() {
    try {
      this.enabled = localStorage.getItem(STORAGE_KEY) !== '0';
    } catch {
      this.enabled = true;
    }
    this.installGestureUnlock();
  }

  /** Eagerly unlock & resume Web Audio on the very first user gesture anywhere in the Mini App. */
  private installGestureUnlock(): void {
    if (typeof window === 'undefined') return;
    const handler = () => {
      const ctx = this.ensure();
      if (ctx && ctx.state === 'running') {
        window.removeEventListener('pointerdown', handler, true);
        window.removeEventListener('touchstart', handler, true);
        window.removeEventListener('mousedown', handler, true);
        window.removeEventListener('keydown', handler, true);
      }
    };
    window.addEventListener('pointerdown', handler, true);
    window.addEventListener('touchstart', handler, true);
    window.addEventListener('mousedown', handler, true);
    window.addEventListener('keydown', handler, true);
  }

  /** Public hook for canvas/drag controls to guarantee AudioContext is awake before async WS replay arrives. */
  unlock(): void {
    this.ensure();
  }

  setEnabled(on: boolean): void {
    this.enabled = on;
    try {
      localStorage.setItem(STORAGE_KEY, on ? '1' : '0');
    } catch {}
    if (this.masterGain && this.ctx) {
      this.masterGain.gain.setTargetAtTime(on ? 0.85 : 0.0001, this.ctx.currentTime, 0.02);
    }
  }

  private ensure(): AudioContext | null {
    if (!this.enabled) return null;
    if (!this.ctx) {
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AC) return null;
      const ctx = new AC();
      const limiter = ctx.createDynamicsCompressor();
      limiter.threshold.value = -6;
      limiter.knee.value = 12;
      limiter.ratio.value = 12;
      limiter.attack.value = 0.002;
      limiter.release.value = 0.12;

      const master = ctx.createGain();
      master.gain.value = 0.85;

      const sfx = ctx.createGain();
      sfx.gain.value = 0.9;

      const ui = ctx.createGain();
      ui.gain.value = 0.72;

      sfx.connect(master);
      ui.connect(master);
      master.connect(limiter);
      limiter.connect(ctx.destination);

      this.ctx = ctx;
      this.masterGain = master;
      this.sfxBus = sfx;
      this.uiBus = ui;
    }
    const st = this.ctx.state as string;
    if (st === 'suspended' || st === 'interrupted') {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  private jitter(base: number, pct = 0.045): number {
    return base * (1 + (Math.random() * 2 - 1) * pct);
  }

  private tone(
    freq: number,
    endFreq: number,
    dur: number,
    type: OscillatorType,
    vol: number,
    delay = 0,
    bus: 'sfx' | 'ui' = 'sfx',
  ): void {
    const ctx = this.ensure();
    const target = bus === 'ui' ? this.uiBus : this.sfxBus;
    if (!ctx || !target) return;
    const t = ctx.currentTime + delay;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(Math.max(24, freq), t);
    if (endFreq !== freq) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(24, endFreq), t + dur);
    }
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(vol, t + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(gain);
    gain.connect(target);
    osc.start(t);
    osc.stop(t + dur + 0.025);
  }

  private noiseBurst(dur: number, freq: number, q: number, vol: number, delay = 0): void {
    const ctx = this.ensure();
    if (!ctx || !this.sfxBus) return;
    const sampleCount = Math.max(1, Math.floor(ctx.sampleRate * dur));
    const buf = ctx.createBuffer(1, sampleCount, ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < sampleCount; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (sampleCount * 0.35));
    }
    const src = ctx.createBufferSource();
    src.buffer = buf;

    const filter = ctx.createBiquadFilter();
    filter.type = 'bandpass';
    filter.frequency.value = freq;
    filter.Q.value = q;

    const gain = ctx.createGain();
    const t = ctx.currentTime + delay;
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(vol, t + 0.004);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.sfxBus);
    src.start(t);
    src.stop(t + dur + 0.02);
  }

  play(kind: SoundKind): void {
    if (!this.enabled) return;
    switch (kind) {
      case 'ui':
        // Crisp gothic iron click
        this.tone(this.jitter(640, 0.03), 420, 0.045, 'triangle', 0.07, 0, 'ui');
        break;
      case 'move':
        // Weighted obsidian stone piece placement
        this.tone(this.jitter(195, 0.05), 88, 0.08, 'triangle', 0.16);
        this.noiseBurst(0.035, this.jitter(950, 0.08), 1.6, 0.07);
        break;
      case 'capture':
        // Heavy gothic impact + dark resonance
        this.tone(this.jitter(290, 0.04), 62, 0.14, 'sawtooth', 0.13);
        this.tone(145, 55, 0.13, 'triangle', 0.17, 0.015);
        this.noiseBurst(0.065, 620, 1.1, 0.14);
        break;
      case 'check':
        // Dramatic Death Note gothic cathedral bell warning
        this.tone(587.33, 554.37, 0.24, 'triangle', 0.15);
        this.tone(880, 830.6, 0.28, 'sine', 0.11, 0.06);
        this.tone(293.66, 277.18, 0.34, 'sine', 0.1, 0.02);
        break;
      case 'card':
        // Crisp parchment card snap/flick with subtle pitch randomization
        this.noiseBurst(0.055, this.jitter(2400, 0.09), 1.2, 0.11);
        this.tone(this.jitter(360, 0.05), 180, 0.045, 'sine', 0.07);
        break;
      case 'ruff':
        // Crimson trump slash
        this.noiseBurst(0.08, 1600, 1.8, 0.15);
        this.tone(440, 659.25, 0.14, 'triangle', 0.14, 0.02);
        this.tone(880, 880, 0.18, 'sine', 0.09, 0.07);
        break;
      case 'drop':
        // Metallic medallion drop & bounce clink
        this.tone(this.jitter(310, 0.05), 115, 0.09, 'triangle', 0.16);
        this.tone(this.jitter(720, 0.06), 520, 0.07, 'sine', 0.08, 0.055);
        this.tone(this.jitter(540, 0.05), 420, 0.05, 'sine', 0.05, 0.105);
        break;
      case 'pop':
        // Subtle gothic quill / emote chime
        this.tone(this.jitter(520, 0.04), this.jitter(710, 0.04), 0.08, 'sine', 0.1, 0, 'ui');
        break;
      case 'turn':
        // Clean harmonic reminder
        this.tone(523.25, 659.25, 0.12, 'sine', 0.085, 0, 'ui');
        break;
      case 'error':
        // Muted low stone rejection
        this.tone(175, 118, 0.13, 'sawtooth', 0.085, 0, 'ui');
        break;
      case 'win':
        // Dark baroque victory arpeggio (D minor -> D major resolution)
        this.tone(293.66, 293.66, 0.18, 'triangle', 0.13, 0);
        this.tone(440.0, 440.0, 0.18, 'triangle', 0.13, 0.1);
        this.tone(587.33, 587.33, 0.22, 'triangle', 0.14, 0.2);
        this.tone(739.99, 739.99, 0.42, 'sine', 0.15, 0.31);
        this.tone(880.0, 880.0, 0.44, 'sine', 0.1, 0.33);
        break;
      case 'lose':
        // Sombre gothic cathedral bell descent
        this.tone(329.63, 293.66, 0.24, 'triangle', 0.12, 0);
        this.tone(261.63, 220.0, 0.38, 'sine', 0.13, 0.18);
        this.tone(146.83, 138.59, 0.46, 'sine', 0.1, 0.22);
        break;
      case 'cue':
        // Crisp chalked leather cue tip strike
        this.noiseBurst(0.038, this.jitter(1850, 0.07), 1.3, 0.42);
        this.tone(this.jitter(520, 0.05), 165, 0.055, 'triangle', 0.38);
        this.tone(this.jitter(1280, 0.04), 620, 0.028, 'sine', 0.24);
        break;
      case 'rail':
        // Solid rubber cushion thud
        this.tone(this.jitter(165, 0.06), 58, 0.095, 'triangle', 0.36);
        this.noiseBurst(0.036, this.jitter(480, 0.1), 1.0, 0.24);
        break;
      case 'pocket':
        // Deep pocket drop + leather basket rattle
        this.tone(this.jitter(220, 0.04), 68, 0.15, 'triangle', 0.42);
        this.tone(this.jitter(410, 0.06), 195, 0.11, 'sine', 0.28, 0.05);
        this.noiseBurst(0.085, 820, 1.1, 0.32, 0.035);
        break;
      case 'foul':
        // Ominous scratch warning chord
        this.tone(220, 125, 0.22, 'sawtooth', 0.22);
        this.tone(164.8, 98, 0.28, 'triangle', 0.26, 0.08);
        break;
      case 'dice':
        // Bone dice rattle & clatter on gothic stone
        this.noiseBurst(0.04, this.jitter(2900, 0.12), 2.6, 0.11, 0);
        this.tone(this.jitter(820, 0.08), 520, 0.035, 'triangle', 0.09, 0.01);
        this.noiseBurst(0.038, this.jitter(2400, 0.12), 2.2, 0.1, 0.07);
        this.tone(this.jitter(680, 0.08), 440, 0.04, 'triangle', 0.085, 0.08);
        this.noiseBurst(0.045, this.jitter(1900, 0.1), 2.0, 0.09, 0.14);
        break;
      case 'hop':
        // Crisp gothic stone pawn hop
        this.tone(this.jitter(360, 0.06), 220, 0.045, 'triangle', 0.11);
        this.noiseBurst(0.02, this.jitter(1400, 0.1), 1.8, 0.045);
        break;
      case 'snake':
        // Sinister Shinigami serpent hiss + downward slide
        this.noiseBurst(0.28, 3600, 3.5, 0.13);
        this.tone(420, 130, 0.34, 'sawtooth', 0.09, 0.03);
        break;
      case 'ladder':
        // Ascending iron rung climb chime
        this.tone(330, 370, 0.07, 'triangle', 0.11, 0);
        this.tone(440, 494, 0.07, 'triangle', 0.12, 0.075);
        this.tone(587.33, 659.25, 0.12, 'sine', 0.13, 0.15);
        break;
      case 'shield':
        // Metallic Shinigami ward activation
        this.tone(523.25, 783.99, 0.16, 'sine', 0.13);
        this.tone(1046.5, 1318.5, 0.22, 'triangle', 0.08, 0.04);
        break;
      case 'curse':
        // Death Note ink-scratch dark resonance
        this.noiseBurst(0.11, 1800, 2.2, 0.12);
        this.tone(246.94, 146.83, 0.28, 'sawtooth', 0.1, 0.02);
        this.tone(185, 110, 0.32, 'sine', 0.11, 0.06);
        break;
      case 'portal':
        // Swirling graveyard portal shimmer
        this.tone(260, 740, 0.22, 'sine', 0.12);
        this.tone(520, 980, 0.2, 'triangle', 0.08, 0.05);
        break;
    }
  }

  /**
   * Authentic phenolic-resin billiard ball clack (0..1 intensity).
   * Synthesizes sharp broadband contact transient + solid resonant sphere modes (~980Hz, 2150Hz, 3400Hz).
   */
  playClack(intensity = 0.75): void {
    const ctx = this.ensure();
    if (!ctx || !this.sfxBus) return;
    const v = Math.max(0.22, Math.min(1, Math.pow(intensity, 0.65)));
    const t = ctx.currentTime;

    // 1. Sharp 8ms phenolic impact click (highpass-filtered impulse)
    const len = Math.max(1, Math.floor(ctx.sampleRate * 0.014));
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) {
      ch[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.18));
    }
    const noise = ctx.createBufferSource();
    noise.buffer = buf;
    const hp = ctx.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.value = 1100;
    const ng = ctx.createGain();
    ng.gain.setValueAtTime(0.62 * v, t);
    ng.gain.exponentialRampToValueAtTime(0.001, t + 0.014);
    noise.connect(hp);
    hp.connect(ng);
    ng.connect(this.sfxBus);
    noise.start(t);
    noise.stop(t + 0.018);

    // 2. Solid sphere vibrational modes (gives that unmistakable hard ivory/resin "CLACK!")
    const modes: [number, number, number, OscillatorType][] = [
      [this.jitter(960 + v * 140, 0.04), 0.042, 0.36 * v, 'triangle'],
      [this.jitter(2180 + v * 260, 0.045), 0.032, 0.44 * v, 'sine'],
      [this.jitter(3480 + v * 320, 0.05), 0.022, 0.28 * v, 'sine'],
    ];
    for (const [freq, dur, gainVal, oscType] of modes) {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = oscType;
      osc.frequency.setValueAtTime(freq, t);
      osc.frequency.exponentialRampToValueAtTime(freq * 0.76, t + dur);
      g.gain.setValueAtTime(gainVal, t);
      g.gain.exponentialRampToValueAtTime(0.0008, t + dur);
      osc.connect(g);
      g.connect(this.sfxBus);
      osc.start(t);
      osc.stop(t + dur + 0.01);
    }
  }
}

export const sound = new SoundEngine();

/**
 * Oculus / Ready-Player-Me / ARKit-compatible viseme set.
 *
 * Order is important: the procedural head uses the index to pick a mouth
 * shape, and the GLB head looks up morph targets named `viseme_<id>` (RPM
 * convention) or `mouth_<id>` (some custom rigs). Both are tried in order.
 *
 * We keep this list deliberately phoneme-coarse — fine enough for convincing
 * speech, simple enough that a regex-based mapper can drive it from raw text.
 */
export const VISEMES = [
  "sil", // silence / closed mouth
  "PP",  // p, b, m  (lips together)
  "FF",  // f, v     (upper teeth on lower lip)
  "TH",  // th       (tongue between teeth)
  "DD",  // t, d, n, l, s, z (alveolar)
  "kk",  // k, g, ng (back of tongue)
  "CH",  // ch, sh, j, zh
  "SS",  // s, z     (sibilant)
  "nn",  // soft nasal
  "RR",  // r, er    (rhotic)
  "aa",  // a as in "father"
  "E",   // e as in "bed", "bait"
  "I",   // i as in "bit", "machine"
  "O",   // o as in "boat", "thought"
  "U",   // u as in "boot", "good"
] as const;

export type Viseme = (typeof VISEMES)[number];

export const SILENCE: Viseme = "sil";


// ─── Grapheme → viseme heuristic ───────────────────────────────────────────
//
// A naive English grapheme→viseme mapper. Walks letters left to right, peeks
// for digraphs (sh, ch, th, ng, ck, qu) before falling back to single-letter
// rules. The point isn't linguistic accuracy — it's producing a plausible
// stream of mouth shapes for visual lip-sync that runs entirely in the
// browser without external phonetisers.

const DIGRAPH: Record<string, Viseme> = {
  sh: "CH",
  ch: "CH",
  th: "TH",
  ng: "kk",
  ck: "kk",
  qu: "kk",
  ph: "FF",
  wh: "U",
  oo: "U",
  ee: "I",
  ea: "I",
  ai: "E",
  ay: "E",
  oa: "O",
  ow: "O",
  ou: "O",
  oy: "O",
  ie: "I",
  er: "RR",
  ar: "aa",
  or: "O",
  ur: "RR",
  ir: "RR",
};

const SINGLE: Record<string, Viseme> = {
  a: "aa",
  e: "E",
  i: "I",
  o: "O",
  u: "U",
  y: "I",
  p: "PP",
  b: "PP",
  m: "PP",
  f: "FF",
  v: "FF",
  t: "DD",
  d: "DD",
  n: "DD",
  l: "DD",
  s: "SS",
  z: "SS",
  c: "kk",   // approximated; refined to "SS" if followed by e/i/y
  k: "kk",
  g: "kk",
  q: "kk",
  x: "kk",
  j: "CH",
  r: "RR",
  w: "U",
  h: "sil",
};


export interface VisemeFrame {
  viseme: Viseme;
  /** When (ms, relative to start) this viseme should be at peak weight. */
  at: number;
  /** How long it should remain visible. */
  duration: number;
  /** 0..1 emphasis. Used by the renderer to scale mouth opening. */
  weight: number;
}


/**
 * Convert raw text into a sequence of visemes.
 *
 * This is purely string-driven (no audio) and is what we use to lip-sync
 * `SpeechSynthesisUtterance`. When a real audio path is available, drive the
 * renderer from FFT instead and ignore this entirely.
 */
export function textToVisemes(text: string): Viseme[] {
  const out: Viseme[] = [];
  const lower = (text || "").toLowerCase();
  let i = 0;
  while (i < lower.length) {
    const ch = lower[i];

    // Word boundary / punctuation -> short silence frame.
    if (!/[a-z]/.test(ch)) {
      // Collapse consecutive non-letters into a single silence.
      if (out[out.length - 1] !== "sil") out.push("sil");
      i += 1;
      continue;
    }

    const pair = lower.slice(i, i + 2);
    if (DIGRAPH[pair]) {
      out.push(DIGRAPH[pair]);
      i += 2;
      continue;
    }

    let v = SINGLE[ch];
    // Refine soft-c (face → "FF" no, → "SS"; cell → "SS").
    if (ch === "c" && /[eiy]/.test(lower[i + 1] ?? "")) v = "SS";
    // Refine soft-g (gem, giant) → "CH".
    if (ch === "g" && /[eiy]/.test(lower[i + 1] ?? "")) v = "CH";

    if (v) out.push(v);
    i += 1;
  }
  // Always end on silence so the mouth closes after the last sound.
  if (out[out.length - 1] !== "sil") out.push("sil");
  return out;
}


/**
 * Schedule visemes for a span of speech. Distributes them evenly across
 * `durationMs` so they line up with TTS without per-phoneme timing.
 *
 * `wordWeights` (optional) lets the caller emphasise certain words: e.g.
 * boost weight on the first vowel of every word boundary so the mouth
 * "punches" on each syllable instead of mush.
 */
export function scheduleVisemes(
  text: string,
  durationMs: number,
  opts: { startAt?: number; minFrameMs?: number } = {},
): VisemeFrame[] {
  const visemes = textToVisemes(text);
  if (visemes.length === 0 || durationMs <= 0) return [];

  const startAt = opts.startAt ?? 0;
  const minMs = Math.max(35, opts.minFrameMs ?? 55);

  // Spread evenly but respect a per-frame minimum so very fast speech still
  // produces visible movement.
  const evenMs = Math.max(minMs, durationMs / visemes.length);

  const frames: VisemeFrame[] = [];
  let cursor = startAt;
  let lastWasSil = true;
  for (const v of visemes) {
    const isSil = v === "sil";
    const dur = isSil ? Math.max(20, evenMs * 0.6) : evenMs;
    // Vowels open wider than consonants.
    const weight =
      isSil ? 0
      : "aaEIOU".includes(v[0] ?? "") ? 0.85
      : 0.55;

    // Collapse runs of silence into a single frame.
    if (isSil && lastWasSil) {
      cursor += dur;
      continue;
    }
    frames.push({ viseme: v, at: cursor, duration: dur, weight });
    cursor += dur;
    lastWasSil = isSil;
  }
  return frames;
}


// ─── Renderer-side helpers ─────────────────────────────────────────────────
/**
 * Pick the active viseme from a schedule given a millisecond offset since
 * speech started. Returns silence when nothing is currently playing.
 */
export function visemeAt(frames: VisemeFrame[], tMs: number): { viseme: Viseme; weight: number } {
  if (frames.length === 0) return { viseme: SILENCE, weight: 0 };
  // Binary-search-friendly linear scan; `frames` rarely exceeds a few hundred.
  for (let i = frames.length - 1; i >= 0; i--) {
    const f = frames[i];
    if (tMs >= f.at) {
      const within = tMs - f.at;
      if (within > f.duration) return { viseme: SILENCE, weight: 0 };
      // Triangular envelope: ramp up, hold, ramp down.
      const phase = within / f.duration;
      const env =
        phase < 0.2 ? phase / 0.2
        : phase > 0.8 ? (1 - phase) / 0.2
        : 1;
      return { viseme: f.viseme, weight: f.weight * env };
    }
  }
  return { viseme: SILENCE, weight: 0 };
}


/**
 * Procedural mouth target for a given viseme — width, height, roundness.
 * The procedural head reads this; the GLB head ignores it (it uses morphs).
 */
export interface MouthShape {
  width: number;     // 0..1 — corner-to-corner stretch
  openness: number;  // 0..1 — vertical aperture
  roundness: number; // 0..1 — lip protrusion / O-shape
  jaw: number;       // 0..1 — jaw drop
}

export function mouthShapeFor(v: Viseme, weight: number): MouthShape {
  const w = Math.max(0, Math.min(1, weight));
  const base: MouthShape = { width: 0.4, openness: 0, roundness: 0, jaw: 0 };
  switch (v) {
    case "sil": return base;
    case "PP":  return { width: 0.45, openness: 0.02 * w,  roundness: 0.0, jaw: 0.05 * w };
    case "FF":  return { width: 0.55, openness: 0.15 * w,  roundness: 0.0, jaw: 0.1 * w };
    case "TH":  return { width: 0.5,  openness: 0.25 * w,  roundness: 0.1, jaw: 0.15 * w };
    case "DD":  return { width: 0.5,  openness: 0.3  * w,  roundness: 0.1, jaw: 0.2  * w };
    case "kk":  return { width: 0.5,  openness: 0.35 * w,  roundness: 0.1, jaw: 0.25 * w };
    case "CH":  return { width: 0.55, openness: 0.3  * w,  roundness: 0.55, jaw: 0.2 * w };
    case "SS":  return { width: 0.7,  openness: 0.15 * w,  roundness: 0.0, jaw: 0.1 * w };
    case "nn":  return { width: 0.45, openness: 0.2  * w,  roundness: 0.05, jaw: 0.15 * w };
    case "RR":  return { width: 0.6,  openness: 0.25 * w,  roundness: 0.45, jaw: 0.2 * w };
    case "aa":  return { width: 0.7,  openness: 0.85 * w,  roundness: 0.05, jaw: 0.7 * w };
    case "E":   return { width: 0.75, openness: 0.45 * w,  roundness: 0.0, jaw: 0.35 * w };
    case "I":   return { width: 0.85, openness: 0.3  * w,  roundness: 0.0, jaw: 0.25 * w };
    case "O":   return { width: 0.4,  openness: 0.7  * w,  roundness: 0.85, jaw: 0.55 * w };
    case "U":   return { width: 0.35, openness: 0.4  * w,  roundness: 0.95, jaw: 0.3 * w };
  }
  return base;
}

import type { AvatarEmotion, AvatarState } from "../../store/useAgentStore";

export interface AvatarPalette {
  accent: string;       // primary glow color
  base: string;         // head body
  ring: string;         // halo / orbit ring
  brow: number;         // -1 (sad/concerned) ... +1 (raised/surprised)
  glow: number;         // 0..1 emissive multiplier
}

const STATE_GLOW: Record<AvatarState, number> = {
  idle: 0.18,
  listening: 0.32,
  thinking: 0.45,
  speaking: 0.55,
};

export function paletteFor(state: AvatarState, emotion: AvatarEmotion): AvatarPalette {
  // HumynX brand orange + charcoal metal; emotion shifts accent slightly.
  let accent = "#F37021";
  let brow = 0;
  if (emotion === "focused") accent = "#ff9356";
  if (emotion === "concerned") {
    accent = "#fb7185";
    brow = -0.55;
  }
  if (emotion === "happy") {
    accent = "#ffb38a";
    brow = +0.35;
  }

  // Listening: cool cyan on sensors so “I hear you” reads instantly.
  if (state === "listening") accent = "#5eead4";

  return {
    accent,
    base: "#2a2a30",
    ring: accent,
    brow,
    glow: STATE_GLOW[state],
  };
}

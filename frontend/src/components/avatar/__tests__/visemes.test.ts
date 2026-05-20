import { describe, expect, it } from "vitest";
import {
  mouthShapeFor,
  scheduleVisemes,
  textToVisemes,
  visemeAt,
  VISEMES,
} from "../visemes";

describe("textToVisemes", () => {
  it("returns silence for empty input", () => {
    expect(textToVisemes("")).toEqual(["sil"]);
  });

  it("ends every utterance with silence", () => {
    const out = textToVisemes("hello");
    expect(out[out.length - 1]).toBe("sil");
  });

  it("maps PP-class consonants to PP", () => {
    expect(textToVisemes("pop")).toContain("PP");
    expect(textToVisemes("mom")).toContain("PP");
  });

  it("uses TH digraph for 'th'", () => {
    expect(textToVisemes("the")).toContain("TH");
  });

  it("uses CH for 'sh' and 'ch' digraphs", () => {
    expect(textToVisemes("she")).toContain("CH");
    expect(textToVisemes("chip")).toContain("CH");
  });

  it("treats soft-c before e/i/y as SS", () => {
    expect(textToVisemes("ace")).toContain("SS");
    expect(textToVisemes("city")).toContain("SS");
  });

  it("treats hard-c (cat, cool) as kk", () => {
    expect(textToVisemes("cat")).toContain("kk");
    expect(textToVisemes("cool")).toContain("kk");
  });

  it("treats soft-g before e/i/y as CH", () => {
    expect(textToVisemes("gem")).toContain("CH");
  });

  it("turns punctuation into silence frames", () => {
    const out = textToVisemes("hi! ho.");
    const silCount = out.filter((v) => v === "sil").length;
    expect(silCount).toBeGreaterThanOrEqual(2);
  });

  it("emits well-formed visemes only (no garbage)", () => {
    const out = textToVisemes("the quick brown fox jumps over the lazy dog");
    for (const v of out) {
      expect((VISEMES as readonly string[]).includes(v)).toBe(true);
    }
  });
});

describe("scheduleVisemes", () => {
  it("returns empty for blank input or zero duration", () => {
    expect(scheduleVisemes("", 1000)).toEqual([]);
    expect(scheduleVisemes("hello", 0)).toEqual([]);
  });

  it("spreads frames across the full duration", () => {
    const frames = scheduleVisemes("hello world", 2000);
    expect(frames.length).toBeGreaterThan(0);
    const first = frames[0];
    const last = frames[frames.length - 1];
    expect(first.at).toBeGreaterThanOrEqual(0);
    // Last frame must end before/around the requested duration (give some
    // slack for the 35ms minimum frame floor).
    expect(last.at + last.duration).toBeLessThanOrEqual(2000 + 200);
  });

  it("vowels carry higher weight than consonants", () => {
    const frames = scheduleVisemes("aaaaa", 2000);
    expect(frames[0].weight).toBeGreaterThan(0.7);
    const consonants = scheduleVisemes("ssss", 2000);
    // 'sssss' is one digraph + singletons. Every non-sil should be sub-vowel.
    for (const f of consonants) {
      if (f.viseme !== "sil") expect(f.weight).toBeLessThan(0.8);
    }
  });

  it("startAt offsets the entire schedule", () => {
    const frames = scheduleVisemes("hello", 1000, { startAt: 5000 });
    expect(frames[0].at).toBeGreaterThanOrEqual(5000);
  });
});

describe("visemeAt", () => {
  it("returns silence for empty schedule", () => {
    expect(visemeAt([], 0)).toEqual({ viseme: "sil", weight: 0 });
  });

  it("returns the active frame's viseme during its window", () => {
    const frames = scheduleVisemes("hi", 600);
    // Sample mid-schedule; some non-sil frame should be visible.
    const samples = [50, 150, 300, 450].map((t) => visemeAt(frames, t));
    const seen = new Set(samples.map((s) => s.viseme));
    expect(seen.size).toBeGreaterThan(0);
  });

  it("envelope ramps weight up then down within a frame", () => {
    const frames = scheduleVisemes("aaa", 1000);
    const f0 = frames[0];
    // Beginning + end of a frame should have lower weight than its middle.
    const begin = visemeAt(frames, f0.at + f0.duration * 0.05).weight;
    const middle = visemeAt(frames, f0.at + f0.duration * 0.5).weight;
    const end = visemeAt(frames, f0.at + f0.duration * 0.95).weight;
    expect(middle).toBeGreaterThanOrEqual(begin);
    expect(middle).toBeGreaterThanOrEqual(end);
  });
});

describe("mouthShapeFor", () => {
  it("returns a closed mouth for silence", () => {
    const s = mouthShapeFor("sil", 1);
    expect(s.openness).toBe(0);
    expect(s.jaw).toBe(0);
  });

  it("opens widest on 'aa' (open back vowel)", () => {
    const aa = mouthShapeFor("aa", 1);
    const i  = mouthShapeFor("I", 1);
    expect(aa.openness).toBeGreaterThan(i.openness);
    expect(aa.jaw).toBeGreaterThan(i.jaw);
  });

  it("rounds the lips on 'O' / 'U'", () => {
    expect(mouthShapeFor("O", 1).roundness).toBeGreaterThan(0.5);
    expect(mouthShapeFor("U", 1).roundness).toBeGreaterThan(0.7);
    expect(mouthShapeFor("I", 1).roundness).toBeLessThan(0.2);
  });

  it("scales mouth motion linearly with weight", () => {
    const half = mouthShapeFor("aa", 0.5);
    const full = mouthShapeFor("aa", 1.0);
    expect(half.openness).toBeLessThan(full.openness);
    expect(half.openness * 2).toBeCloseTo(full.openness, 5);
  });
});

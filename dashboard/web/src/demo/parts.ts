// What a journey is cut into, and how long each piece of it is. Nothing here touches a page.
import lengths from "./lengths.json";
import type { Journey, Step } from "./play";

export interface Part {
  name: string;
  /** The first of its steps, and the one after its last. */
  from: number;
  to: number;
}
export function partsOf(steps: Step[]): Part[] {
  const parts: Part[] = [];
  steps.forEach((s, i) => {
    if (s.part) parts.push({ name: s.part, from: i, to: i });
    parts.at(-1)!.to = i + 1;
  });
  return parts;
}
export const partOf = (parts: Part[], step: number) =>
  Math.max(
    0,
    parts.findIndex((p) => step < p.to),
  );

/** Long enough to read it and to look at the page, before anything happens. */
export const readingTime = (words: string) => Math.min(5200, 1300 + words.length * 48);

type Lengths = Record<"phone" | "computer", Record<string, number[]>>;
/** How long each step takes: as it was measured (lengths.mjs), and guessed for one that is newer than that. */
export function lengthsOf(j: Journey, wide: boolean): number[] {
  const measured = (lengths as Lengths)[wide ? "computer" : "phone"][j.id];
  const parts = (s: Step) => (s.do ? (Array.isArray(s.do) ? s.do.length : 1) : 0);
  return j.steps.map((s, i) =>
    measured?.length === j.steps.length ? measured[i]! : readingTime(s.says) + parts(s) * 1400 + (s.plays ? 15_000 : 0),
  );
}

export interface Measure {
  /** Where each part ends, from 0 to 1. */
  ends: number[];
  /** How far a journey is when a step has gone on for so long. It never runs into the next one. */
  far: (step: number, ms: number) => number;
  /** How long the part has gone on by then. */
  into: (step: number, ms: number) => number;
}
export function measure(parts: Part[], each: number[]): Measure {
  const before = (step: number) => each.slice(0, step).reduce((sum, ms) => sum + ms, 0);
  const all = before(each.length);
  return {
    ends: parts.map((p) => before(p.to) / all),
    far: (step, ms) => (before(step) + Math.min(ms, each[step] ?? 0)) / all,
    into: (step, ms) => before(step) - before(parts[partOf(parts, step)]!.from) + ms,
  };
}

/** Back, as a music player does it: only right after the beginning is it the one before. */
export const goesBack = (into: number) => into < 3000;

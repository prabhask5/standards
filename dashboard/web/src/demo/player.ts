// Plays the journeys. One is a list of steps that are done one after another, each by the hand and on the page there
// is. To get to a part in the middle, everything before it is really done, at once and under a card with the part's
// name; going back is the same, from the beginning.
import { hurry } from "../motion";
import { hold, real, rush, watched } from "./clock";
import { goesBack, lengthsOf, type Measure, measure, type Part, partOf, partsOf, readingTime } from "./parts";
import { type Hand, type Journey, stepParts } from "./play";
import { keep, read } from "./store";
import type { World } from "./world";

export interface Playing {
  journey: number;
  step: number;
  /** It stands still. */
  held: boolean;
  /** It is on its way somewhere, under a card. */
  going: boolean;
  /** What the card says. */
  card?: { name: string; says: string } | undefined;
}
export interface Left {
  journey: number;
  part: number;
}
/** What the player is given: the app it plays on. */
export interface Stage {
  journeys: Journey[];
  hand: Hand;
  /** Everything is as it was at the beginning of this one. */
  anew: (j: Journey) => World;
  /** What was said by a step on the way, and goes by itself, has gone when the next one is done. */
  said: () => number;
  passes: (first: number) => void;
  changed: () => void;
  /** The last one has come to its end. */
  ended: () => void;
}

/** The card lies there for so long at least: a part's name is read faster than a journey's. */
const PART_MS = 700;
const JOURNEY_MS = 1900;
/** The card is there, or gone. */
const FADE_MS = 220;
const LEFT = "standards-demo-left";
/** From here on the page has a side bar, and the bar of the demo stands in the middle. */
/** A phone on its side is none: there it asks to be turned, and what is under that stays as it was. */
export const wide = () =>
  window.matchMedia("(min-width: 56.25rem) and (min-height: 501px), (min-width: 56.25rem) and (pointer: fine), (min-width: 1000px)")
    .matches;
const really = (ms: number) => new Promise<void>((done) => real.setTimeout(done, ms));
const rest = (ms: number) => new Promise<void>((done) => window.setTimeout(done, ms));

/** A phone on its side asks to be turned, and nothing is seen of the journey: it waits, as it does where somebody
 * stopped it. Asked at every turn, and whenever a journey begins. */
const SIDE = "(orientation: landscape) and (min-width: 540px) and (max-height: 500px) and (pointer: coarse)";

export class Player {
  playing: Playing | undefined;
  parts: Part[] = [];
  /** What could not be done, how long each step took, and each jump: the tests and lengths.mjs look here. */
  readonly missed: string[] = [];
  readonly took: Record<string, number[]> = {};
  readonly jumps: { journey: string; step: number; ms: number }[] = [];
  private measured: Measure = { ends: [], far: () => 0, into: () => 0 };
  /** Counts what was started: one that is no longer the last stops at its next step. */
  private turn = 0;
  private began = 0;
  private goal: number | undefined;
  private asked = 0;
  private world: World | undefined;

  constructor(private readonly on: Stage) {
    window.matchMedia(SIDE).addEventListener("change", () => {
      if (this.playing) this.stands();
    });
  }

  private say(change: Partial<Playing>): void {
    this.playing = { journey: 0, step: 0, held: false, going: false, ...this.playing, ...change };
    this.on.changed();
  }
  private spent = () => (this.playing?.going ? 0 : watched() - this.began);
  /** The step that is on, or that it is on its way to. */
  at = () => this.goal ?? this.playing?.step ?? 0;
  /** How far it is just now, from 0 to 1. */
  far = () => (this.playing ? this.measured.far(this.at(), this.spent()) : 0);
  ends = () => this.measured.ends;
  part = () => partOf(this.parts, this.at());
  /** Whether going back goes to the one before, and does not begin this one again. */
  early(what: "part" | "journey"): boolean {
    return (what === "part" || this.part() === 0) && goesBack(this.measured.into(this.at(), this.spent()));
  }

  start(journey: number, part = 0): void {
    const j = this.on.journeys[journey]!;
    this.parts = partsOf(j.steps);
    this.measured = measure(this.parts, lengthsOf(j, wide()));
    void this.play(journey, this.parts[part]?.from ?? 0);
  }
  goTo(part: number): void {
    const to = this.parts[part]?.from;
    if (!this.playing || to === undefined) return;
    if (to === 0 || to <= this.playing.step) return this.start(this.playing.journey, part);
    // It is further on: what is between is done from here.
    this.asked = real.now();
    this.say({ card: this.card(this.playing.journey, to), held: false, going: true });
    if (this.goal === undefined) {
      hold(false);
      const mine = this.turn;
      void really(FADE_MS).then(() => mine === this.turn && this.goal !== undefined && this.hurries(true)); // (nothing is seen of it)
    }
    this.goal = to;
    this.on.changed();
  }
  back(what: "part" | "journey"): void {
    if (!this.playing) return;
    const by = this.early(what) ? 1 : 0;
    if (what === "part") this.goTo(Math.max(0, this.part() - by));
    else this.start(Math.max(0, this.playing.journey - by));
  }
  next(what: "part" | "journey"): void {
    if (!this.playing) return;
    if (what === "part") this.goTo(this.part() + 1);
    else if (this.playing.journey + 1 < this.on.journeys.length) this.start(this.playing.journey + 1);
  }
  /** Everything stands still, or goes on. */
  stand(is: boolean): void {
    if (!this.playing) return;
    if (!this.playing.going) hold(is);
    this.say({ held: is });
  }
  private stands() {
    hold(window.matchMedia(SIDE).matches || (this.playing?.held === true && !this.playing.going));
  }
  /** Ends it, and leaves one where one is. */
  stop(): void {
    if (!this.playing) return;
    keep(LEFT, { journey: this.playing.journey, part: this.part() } satisfies Left);
    this.end();
  }
  static left = () => read<Left | null>(LEFT, null);
  names = () => this.on.journeys.map((j) => j.id);
  isLast = () => this.playing?.journey === this.on.journeys.length - 1;

  private end(): void {
    this.turn++;
    this.goal = undefined;
    this.hurries(false);
    hold(false);
    if (this.world) this.world.holds = false; // (what runs goes on to its end)
    this.playing = undefined;
    this.on.changed();
  }
  private hurries(is: boolean): void {
    rush(is);
    hurry(is);
    if (this.world) this.world.fast = is;
  }
  private card(journey: number, step: number): { name: string; says: string } {
    const all = this.on.journeys;
    const j = all[journey]!;
    if (!step) return { name: j.name, says: `${journey + 1} of ${all.length}\n${j.says}` };
    const part = partOf(this.parts, step);
    return { name: this.parts[part]!.name, says: `Part ${part + 1} of ${this.parts.length}\n${j.name}` };
  }

  private async play(journey: number, to: number): Promise<void> {
    const mine = ++this.turn;
    const last = () => mine === this.turn;
    const j = this.on.journeys[journey]!;
    const { hand } = this.on;
    this.goal = to;
    this.asked = real.now();
    this.hurries(false);
    hold(false);
    keep(LEFT, null);
    this.playing = { journey, step: 0, held: false, going: true, card: this.card(journey, to) };
    this.on.changed();
    await really(FADE_MS);
    if (!last()) return;
    const w = (this.world = this.on.anew(j));
    this.hurries(true);
    this.stands();
    await hand.rest();
    const took = (this.took[j.id] = [] as number[]);
    for (let i = 0; i < j.steps.length; i++) {
      const s = j.steps[i]!;
      if (this.goal !== undefined && i >= this.goal) await this.arrives(last);
      if (!last()) return;
      if (this.goal === undefined) this.began = watched();
      w.holds = !s.plays;
      this.say({ step: i });
      if (this.goal === undefined) await rest(readingTime(s.says));
      // What goes on by itself is watched to its end.
      const end = watched() + 60_000;
      while (last() && s.plays && w.busy && watched() < end) {
        if (this.goal !== undefined) w.finish();
        await rest(120);
      }
      if (s.plays && this.goal === undefined) await rest(1200);
      const before = this.on.said();
      for (const p of stepParts(s)) {
        if (!last()) return;
        if (!(await hand.do(p)) && last())
          this.missed.push(`“${j.name}”, step ${i + 1}: ${"tap" in p ? String(p.tap) : JSON.stringify(p)} is not there.`);
        await hand.rest();
      }
      if (!last()) return;
      if (this.goal !== undefined) this.on.passes(before);
      if (this.goal === undefined) took[i] = Math.round(this.spent());
    }
    await rest(1500);
    if (!last()) return;
    if (journey + 1 < this.on.journeys.length) return this.start(journey + 1);
    this.end();
    this.on.ended();
  }
  /** It is where it was going: the card goes away, and it goes on from here as it is meant. */
  private async arrives(last: () => boolean): Promise<void> {
    await this.on.hand.rest();
    if (!last()) return;
    this.hurries(false);
    const ms = real.now() - this.asked;
    this.jumps.push({ journey: this.on.journeys[this.playing!.journey]!.id, step: this.goal!, ms: Math.round(ms) });
    await really(Math.max(0, (this.goal ? PART_MS : JOURNEY_MS) - ms));
    if (!last()) return;
    this.playing = { ...this.playing!, step: this.goal!, going: false, card: undefined };
    this.goal = undefined;
    this.began = watched();
    this.on.changed();
    this.stands();
    await rest(FADE_MS);
  }
}

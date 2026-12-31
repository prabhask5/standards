import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { useMelts } from "../motion";
import { type State, useData, type Week } from "../api";
import { About, Card, Count, lines, Stage, ticks, type Tipped, useGlides, useGoes, useStage } from "../charts";
import { go, useAsked } from "../router";
import { Asking, Empty, short } from "../ui";
import { RepoFilter } from "./runs";
import { Waiting } from "../loading";

interface Point {
  r: number;
  i: number;
  t: number;
  m: string;
  s: State;
  d: number;
}
interface Named {
  name: string;
  repo?: string;
  value: number;
}
interface Numbers {
  /** How far back it looks. */
  days: number;
  /** The days of each point: 1, or 7. */
  step: number;
  weeks: Week[];
  /** The last seven days, and the seven before them. */
  now: Week;
  before: Week;
  repos: string[];
  runs: Point[];
  again: Named[];
  suites: Named[];
  tiers: { tier: number; target: number; middle: number; slow: number; runs: number }[];
  until: string;
}

type Key = "main" | "answer" | "whole" | "rounds" | "queue" | "cached" | "flaky" | "standards" | "minutes" | "checks";
const minutes = (v: number) => (v < 10 ? `${v.toFixed(1)} min` : `${Math.round(v).toLocaleString()} min`);
const percent = (v: number) => `${Math.round(v * 100)}%`;
const whole = (v: number) => Math.round(v).toLocaleString();

/** The last seven days in eight numbers, each with its line over the time that is shown. `down` is for those that are better when small. */
const TILES: { id: Key; name: string; says: string; as: (v: number) => string; down?: boolean }[] = [
  { id: "main", name: "Main passed", says: "of the default branches' runs", as: percent },
  { id: "answer", name: "Until the first failure", says: "from the push", as: minutes, down: true },
  { id: "whole", name: "A pull request's run", says: "from the push to the verdict", as: minutes, down: true },
  { id: "rounds", name: "Runs until green", says: "for each pull request", as: (v) => v.toFixed(1), down: true },
  { id: "queue", name: "Waiting for a machine", says: "a run's longest wait", as: (v) => `${Math.round(v)} s`, down: true },
  { id: "cached", name: "Packages from the cache", says: "of all jobs", as: percent },
  { id: "flaky", name: "Flaky tests", says: "failed once, then passed", as: whole, down: true },
  { id: "standards", name: "Held up by standards", says: "runs no repository could fix", as: whole, down: true },
];

const day = (s: string | number) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const when = (w: Week, step: number) =>
  step === 7
    ? `Week of ${day(w.start)}`
    : new Date(w.start).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

const SPANS: [number, string][] = [
  [7, "Last 7 days"],
  [30, "Last 30 days"],
  [84, "Last 12 weeks"],
];

/** Without the empty start: a measure that began last week is not a clump at the end of a chart. */
function begun(weeks: Week[], has: (w: Week) => boolean): Week[] {
  const first = weeks.findIndex(has);
  return first < 0 ? weeks : weeks.slice(Math.max(0, Math.min(first, weeks.length - 5)));
}

export function MetricsPage() {
  const [repo, setRepo] = useAsked("repo");
  const [table, setTable] = useAsked("as");
  const [asked, setDays] = useAsked("days"); // without one the server picks what suits the runs
  const days = Number(asked);
  const { data, error, again, old } = useData<Numbers>(
    `metrics?repo=${repo}&days=${days}&zone=${-new Date().getTimezoneOffset()}`,
    (w) => w.startsWith("run:"),
    { keep: true },
  );
  // What the drawings are about: the last question that has its answer. Until the next one has, they stay as they are.
  const about = useRef("");
  if (data && !old) about.current = `${repo} ${data.days}`;
  return (
    <>
      <header class="head">
        <div>
          <h1>Metrics</h1>
          <p>The numbers are of the last seven days, and times are the middle one.</p>
        </div>
        <div class="acts">
          <RepoFilter value={repo} set={setRepo} />
          <select
            class="filter"
            aria-label="How far back"
            value={days || (data?.days ?? 30)}
            onChange={(e) => setDays(e.currentTarget.value)}
          >
            {SPANS.map(([n, name]) => (
              <option key={n} value={n}>
                {name}
              </option>
            ))}
          </select>
          <button type="button" class="button of-two" aria-pressed={!!table} onClick={() => setTable(table ? "" : "numbers")}>
            {table ? "Show charts" : "Show numbers"}
          </button>
        </div>
      </header>
      {!data ? (
        <Waiting like="metrics" error={error} again={again} />
      ) : (
        <Asking {...{ old, error, again }}>
          <About.Provider value={about.current}>
            {table ? <Table weeks={data.weeks} step={data.step} /> : <Charts n={data} of={about.current.split(" ")[0]!} />}
          </About.Provider>
        </Asking>
      )}
    </>
  );
}

function Charts({ n, of }: { n: Numbers; of: string }) {
  const at = useGlides<HTMLDivElement>(".tile, .chart");
  useMelts(at);
  if (!n.runs.length)
    return (
      <Empty title="There is nothing to measure here yet">
        {`No run${of ? ` of ${short(of)}` : ""} has ended in this time. Choose a longer time or another repository above; the charts draw themselves from the first run on.`}
      </Empty>
    );
  return (
    <div ref={at}>
      <div class="tiles">
        {TILES.map((t, i) => (
          <Tile key={t.id} n={n} at={i} {...t} />
        ))}
      </div>
      <div class="charts">
        <Board n={n} />
        <Scatter n={n} />
        <Ends weeks={n.weeks} step={n.step} />
        <Band weeks={begun(n.weeks, (w) => w.whole !== null)} step={n.step} />
        <Targets tiers={n.tiers} />
        <Hours runs={n.runs} />
        <Bars
          title="Where the minutes go"
          says="Machine time by suite"
          list={n.suites}
          as={minutes}
          none="No suite has been measured in this time."
        />
        <Bars
          title="What had to be tried again"
          says="By what failed: standards' part, never a repository's"
          list={n.again}
          none="Nothing: no download, machine or answer of GitHub had to be asked for twice in this time."
          as={(v) => `${v} ${v === 1 ? "time" : "times"}`}
        />
        <Amount
          weeks={begun(n.weeks, (w) => w.minutes > 0)}
          step={n.step}
          id="minutes"
          title="Machine minutes"
          says="Of every run"
          as={minutes}
        />
        <Amount
          weeks={begun(n.weeks, (w) => !!w.checks)}
          step={n.step}
          id="checks"
          title="Checks on main"
          says="The most a run had"
          as={whole}
        />
      </div>
    </div>
  );
}

function Tile({ n, id: key, name, says, as, down, at }: { n: Numbers; at: number } & (typeof TILES)[number]) {
  const stage = useStage();
  const weeks = begun(n.weeks, (w) => !!w[key]);
  const values = weeks.map((w) => w[key]);
  const known = values.filter((v): v is number => v !== null);
  const now = n.now[key];
  const before = n.before[key];
  const change = now !== null && before ? (now - before) / before : 0;
  const better = down ? change < 0 : change > 0;
  const most = Math.max(...known, 1e-9);
  const least = Math.min(...known, most * 0.6);
  const W = Math.max(stage.width, 1);
  const x = (i: number) => 3 + (i / Math.max(1, weeks.length - 1)) * (W - 6);
  const y = (v: number) => 33 - ((v - least) / (most - least || 1)) * 28;
  const { solid, bridges } = lines(values, x, y);
  const lastAt = values.findLastIndex((v) => v !== null);
  return (
    <div class="tile plate" style={{ "--i": at }}>
      <div class="on">
        <p class="name">{name}</p>
        <p class="big">{now === null ? <span class="quiet">None yet</span> : <Count to={now} as={as} go={stage.seen} />}</p>
        <p class="small quiet">{says}</p>
        <div ref={stage.at} class={`stage spark ${stage.seen ? "in" : ""}`} aria-hidden="true">
          {stage.width > 0 && known.length > 0 && (
            <Spark key={stage.been.current.about} stage={stage} width={W}>
              {bridges.map((d) => (
                <path key={d} class="bridge" d={d} />
              ))}
              <path class="series drawn" d={solid} pathLength={1} />
              <circle class="dot pop" cx={x(lastAt)} cy={y(values[lastAt]!)} r="3.5" />
            </Spark>
          )}
        </div>
        <p class="small trend">
          {Math.abs(change) >= 0.01 ? (
            <span
              class={better ? "good" : "worse"}
            >{`${change > 0 ? "Up" : "Down"} ${Math.round(Math.abs(change) * 100)}% on the week before`}</span>
          ) : (
            <span class="quiet">{before === null || now === null ? "Nothing to compare with yet" : "As the week before"}</span>
          )}
        </p>
      </div>
    </div>
  );
}

function Spark({ stage, width, children }: { stage: ReturnType<typeof useStage>; width: number; children: ComponentChildren }) {
  const drawing = useRef<SVGSVGElement>(null);
  useGoes(drawing, stage);
  return (
    <svg ref={drawing} class="drawing" width={width} height="38">
      {children}
    </svg>
  );
}

const ENDS: [string, string][] = [
  ["passed", "Passed"],
  ["failed", "Failed"],
  ["standards", "Held up by standards"],
];

/** The signal box's own board: a row for each repository, a lamp for each day. */
function Board({ n }: { n: Numbers }) {
  const [tip, setTip] = useState<Tipped>();
  const ahead = new Date().getTimezoneOffset() * -60;
  const dayOf = (t: number) => Math.floor((t + ahead) / 86_400);
  const today = dayOf(+new Date(n.until) / 1000);
  // From the first day that has a run, and a week at least.
  const DAYS = n.runs.length ? Math.max(7, Math.min(n.days, today - dayOf(n.runs[0]!.t) + 1)) : n.days;
  const rows = useMemo(() => {
    const all = n.repos.map(() => Array.from({ length: DAYS }, () => ({ passed: 0, failed: 0, standards: 0 })));
    for (const p of n.runs) {
      const at = DAYS - 1 - (today - dayOf(p.t));
      const cell = all[p.r]?.[at];
      if (cell && p.s in cell) cell[p.s as "passed"]++;
    }
    return all;
  }, [n]);
  // The lines begin where the longest name ends, in whatever letters it is drawn with.
  const [names, setNames] = useState(94);
  const [, drawnAgain] = useState(0);
  useEffect(() => void document.fonts.ready.then(() => drawnAgain(1)), []);
  const fits = (el: SVGTextElement | null) => {
    const w = Math.ceil(el?.getComputedTextLength() ?? 0);
    if (w > names) setNames(w);
  };
  const top = 6;
  const rowH = 26;
  return (
    <Card title="The board" says="A row for each repository, a lamp for each day" wide key_={ENDS}>
      <Stage
        height={top + rows.length * rowH + 20}
        label={`How the runs of each of ${DAYS} days ended, by repository`}
        tip={tip}
        onPointerLeave={() => setTip(undefined)}
      >
        {(W) => {
          const left = W < 560 ? 0 : names + 16;
          const span = W < 560 ? Math.min(42, DAYS) : DAYS; // a phone has room for half of them
          const each = (W - left) / span;
          const r = Math.min(7, each * 0.36);
          return (
            <>
              {rows.map((cells, y) => (
                <g key={y}>
                  {left > 0 && (
                    <text ref={fits} x="0" y={top + y * rowH + rowH / 2 + 4} class="ink">
                      {short(n.repos[y]!)}
                    </text>
                  )}
                  <line class="axis" x1={left} x2={W} y1={top + (y + 0.5) * rowH} y2={top + (y + 0.5) * rowH} />
                  {cells.slice(-span).map((c, i) => {
                    const all = c.passed + c.failed + c.standards;
                    const cx = left + (i + 0.5) * each;
                    const cy = top + (y + 0.5) * rowH;
                    if (!all) return null;
                    const how = c.failed ? "failed" : c.standards ? "standards" : "passed";
                    const date = day(((today - (span - 1 - i)) * 86_400 - ahead) * 1000);
                    return (
                      <g key={i} class={`lit is-${how}`} style={{ "--d": `${i * (900 / span)}ms` }}>
                        <circle cx={cx} cy={cy} r={r + Math.min(2.5, all * 0.35)} />
                        <rect
                          x={cx - each / 2}
                          y={cy - rowH / 2}
                          width={each}
                          height={rowH}
                          fill="transparent"
                          onPointerEnter={() =>
                            setTip({
                              x: cx,
                              y: cy - 10,
                              text: `${short(n.repos[y]!)}, ${date}: ${[c.passed && `${c.passed} passed`, c.failed && `${c.failed} failed`, c.standards && `${c.standards} held up`].filter(Boolean).join(", ")}`,
                            })
                          }
                        />
                      </g>
                    );
                  })}
                </g>
              ))}
              <text x={left} y={top + rows.length * rowH + 15}>
                {day(((today - span + 1) * 86_400 - ahead) * 1000)}
              </text>
              <text x={W} y={top + rows.length * rowH + 15} text-anchor="end">
                Today
              </text>
            </>
          );
        }}
      </Stage>
      {n.repos.length > 0 && <p class="small quiet narrow-only names">{`From the top: ${n.repos.map(short).join(", ")}.`}</p>}
    </Card>
  );
}

/** Every run of a pull request: when, how long, and how it ended. */
function Scatter({ n }: { n: Numbers }) {
  const [tip, setTip] = useState<Tipped>();
  const runs = n.runs.filter((p) => p.m === "pr");
  const H = 220;
  const to = +new Date(n.until) / 1000;
  // From the first of them on, so that they have the whole width; a day at least.
  const from = Math.min(runs[0]?.t ?? to, to - 86_400);
  // The few that took far longer than the rest stand on the top edge: drawn to their height they would
  // press all the others onto the bottom.
  const sorted = runs.map((p) => p.d).sort((a, b) => a - b);
  const most = Math.max(4, Math.min(sorted.at(-1) ?? 4, (sorted[Math.floor(sorted.length * 0.95)] ?? 4) * 1.25));
  const y = (v: number) => H - 22 - (Math.min(v, most) / most) * (H - 34);
  const over = runs.filter((p) => p.d > most).length;
  return (
    <Card
      title="Every pull request's run"
      says={`Minutes each took; press one to open it${over ? `. ${over === 1 ? "One" : over} at the top edge took longer than ${minutes(most)}` : ""}`}
      wide
      key_={ENDS}
    >
      <Stage
        height={H}
        label={`${runs.length} runs of pull requests by day and minutes`}
        none={!runs.length && "No pull request has run in this time."}
        tip={tip}
        onPointerLeave={() => setTip(undefined)}
      >
        {(W) => {
          const x = (t: number) => 34 + ((t - from) / (to - from)) * (W - 42);
          return (
            <>
              {ticks(most).map((t) => (
                <g key={t}>
                  <line class="axis" x1="34" x2={W} y1={y(t)} y2={y(t)} />
                  <text x="28" y={y(t) + 4} text-anchor="end">
                    {t}
                  </text>
                </g>
              ))}
              {runs.map((p) => (
                <circle
                  key={p.i}
                  class={`drop is-${p.s} ${p.d > most ? "over" : ""}`}
                  style={{ "--d": `${((p.t - from) / (to - from)) * 1000}ms` }}
                  cx={x(p.t)}
                  cy={y(p.d)}
                  r="4.5"
                  onPointerEnter={() =>
                    setTip({ x: x(p.t), y: y(p.d) - 8, text: `${short(n.repos[p.r]!)}, ${day(p.t * 1000)}: ${minutes(p.d)}` })
                  }
                  onClick={() => go(`/runs/${n.repos[p.r]}/${p.i}`)}
                />
              ))}
              <Dates at={[from, from + (to - from) / 3, from + ((to - from) * 2) / 3, to].map((t) => [x(t), t * 1000])} W={W} y={H - 4} />
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

const PH = 170;
const BASE = PH - 20;

const bar = (each: number) => Math.min(each * 0.68, 64);

const LEFT = 34; // where the numbers stand that a height is read against

function useWeek(weeks: Week[]) {
  const [over, setOver] = useState<number>();
  const at = (W: number) => {
    const each = (W - LEFT) / weeks.length;
    return { each, x: (i: number) => LEFT + each * (i + 0.5) };
  };
  const move = (e: PointerEvent) => {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    setOver(Math.max(0, Math.min(weeks.length - 1, Math.floor(((e.clientX - box.left - LEFT) / (box.width - LEFT)) * weeks.length))));
  };
  return { over, at, on: { onPointerMove: move, onPointerLeave: () => setOver(undefined) } };
}

/** The lines a height is read against, each with its number at the left of it. */
const Rungs = ({ most, y, W }: { most: number; y: (v: number) => number; W: number }) => (
  <>
    {ticks(most)
      .slice(1)
      .map((t) => (
        <g key={t}>
          <line class="axis" x1={LEFT} x2={W} y1={y(t)} y2={y(t)} />
          <text x={LEFT - 6} y={y(t) + 4} text-anchor="end">
            {t.toLocaleString()}
          </text>
        </g>
      ))}
  </>
);

/** Dates under a chart, each below its place and the outer ones inside the edges. A date is said once. */
const Dates = ({ at, W, y }: { at: [x: number, when: string | number][]; W: number; y: number }) => (
  <>
    {at
      .filter(([, t], i) => i === 0 || day(t) !== day(at[i - 1]![1]))
      .map(([x, t]) => (
        <text key={x} x={Math.max(20, Math.min(x, W - 20))} y={y} text-anchor="middle">
          {day(t)}
        </text>
      ))}
  </>
);

const Weeks = ({ weeks, W }: { weeks: Week[]; W: number }) => {
  const last = weeks.length - 1;
  const each = (W - LEFT) / weeks.length;
  const shown = last < 4 ? weeks.map((_, i) => i) : [0, Math.round(last / 3), Math.round((last * 2) / 3), last];
  return (
    <>
      <line class="axis" x1={LEFT} x2={W} y1={BASE} y2={BASE} />
      <Dates at={shown.map((i) => [LEFT + each * (i + 0.5), weeks[i]!.start])} W={W} y={PH - 4} />
    </>
  );
};

/** How the runs of each day or week ended, one on top of the other. */
function Ends({ weeks, step }: { weeks: Week[]; step: number }) {
  const { over, at, on } = useWeek(weeks);
  const ended = weeks.map((w) => w.passed + w.failed + w.standards);
  const most = Math.max(1, ...ended);
  const all = ended.reduce((a, b) => a + b, 0);
  const tip = over === undefined ? undefined : { i: over, w: weeks[over]! };
  const [width, setWidth] = useState(0);
  return (
    <Card
      title="How runs ended"
      says={`${all.toLocaleString()} ${all === 1 ? "run" : "runs"}, by ${step === 7 ? "week" : "day"}`}
      key_={ENDS}
    >
      <Stage
        height={PH}
        label="Runs by how they ended, over time"
        none={!weeks.some((w) => w.passed + w.failed + w.standards) && "Nothing has run in this time."}
        tip={
          tip && {
            x: at(width).x(tip.i),
            y: 8,
            text: `${when(tip.w, step)}: ${tip.w.passed} passed, ${tip.w.failed} failed, ${tip.w.standards} held up`,
          }
        }
        {...on}
      >
        {(W) => {
          if (W !== width) queueMicrotask(() => setWidth(W));
          const { each, x } = at(W);
          return (
            <>
              <Rungs most={most} y={(v) => BASE - (v / most) * (BASE - 24)} W={W} />
              {weeks.map((w, i) => {
                let foot = BASE;
                return (
                  <g key={w.start} class="grow" style={{ "--i": i }} opacity={over === undefined || over === i ? 1 : 0.5}>
                    {(["passed", "standards", "failed"] as const).map((k) => {
                      const h = (w[k] / most) * (BASE - 24);
                      if (!h) return null;
                      foot -= h;
                      return (
                        <rect
                          key={k}
                          class={`fill is-${k}`}
                          x={x(i) - bar(each) / 2}
                          y={foot + 1}
                          width={bar(each)}
                          height={Math.max(1, h - 2)}
                          rx="2"
                        />
                      );
                    })}
                  </g>
                );
              })}
              <Weeks weeks={weeks} W={W} />
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

/** The middle run and the slowest tenth: what a pull request can count on. */
function Band({ weeks, step }: { weeks: Week[]; step: number }) {
  const { over, at, on } = useWeek(weeks);
  const [width, setWidth] = useState(0);
  const most = Math.max(1, ...weeks.map((w) => w.slow ?? 0)) * 1.1;
  const y = (v: number) => BASE - (v / most) * (BASE - 14);
  const w = over === undefined ? undefined : weeks[over];
  return (
    <Card title="How long a run takes" says="Minutes: the middle one, and up to where nine of ten stay">
      <Stage
        height={PH}
        label="Minutes a pull request's run took, over time"
        none={!weeks.some((w) => w.whole !== null) && "No pull request's run has been measured in this time."}
        tip={
          w && {
            x: at(width).x(over!),
            y: w.slow === null ? BASE : y(w.slow) - 6,
            text:
              w.whole === null
                ? `${when(w, step)}: no run`
                : `${when(w, step)}: ${minutes(w.whole)}, nine of ten under ${minutes(w.slow!)}`,
          }
        }
        {...on}
      >
        {(W) => {
          if (W !== width) queueMicrotask(() => setWidth(W));
          const { x } = at(W);
          const known = weeks.map((v, i) => ({ i, a: v.whole, b: v.slow })).filter((v) => v.a !== null);
          const { solid, bridges } = lines(
            weeks.map((v) => v.whole),
            x,
            y,
          );
          return (
            <>
              <Rungs most={most} y={y} W={W} />
              <path
                class="area wipe"
                d={`M${known.map((v) => `${x(v.i)} ${y(v.b!)}`).join("L")}L${known
                  .toReversed()
                  .map((v) => `${x(v.i)} ${y(v.a!)}`)
                  .join("L")}Z`}
              />
              {bridges.map((d) => (
                <path key={d} class="bridge" d={d} />
              ))}
              <path class="series drawn" d={solid} pathLength={1} />
              {known.length === 1 && <circle class="dot" cx={x(known[0]!.i)} cy={y(known[0]!.a!)} r="4" />}
              {w && w.whole !== null && <circle class="dot" cx={x(over!)} cy={y(w.whole)} r="4" />}
              <Weeks weeks={weeks} W={W} />
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

const TIERS: Record<number, string> = { 1: "Lint and unit tests", 2: "Services, browsers, images", 3: "Virtual machines" };

/** Each group of suites against the time it is meant to answer in. */
function Targets({ tiers }: { tiers: Numbers["tiers"] }) {
  const { at, seen } = useStage();
  return (
    <Card title="Against the targets" says="When each group of suites has answered on a pull request">
      <div ref={at} class={`gauges stage ${seen ? "in" : ""}`}>
        {tiers.length === 0 && <p class="quiet">No pull request's run has been measured yet. Its suites are, once one has ended.</p>}
        {tiers.map((t, i) => {
          const most = Math.max(t.target * 1.25, t.slow * 1.05);
          return (
            <div key={t.tier} style={{ "--i": i }}>
              <p>
                <strong>{TIERS[t.tier]}</strong>
                <span class="small quiet">{`${minutes(t.middle)}, target ${t.target} min`}</span>
              </p>
              <div
                class="gauge"
                role="img"
                aria-label={`Middle ${minutes(t.middle)}, nine of ten under ${minutes(t.slow)}, target ${t.target} minutes`}
              >
                <span class="slow" style={{ width: `${(t.slow / most) * 100}%` }} />
                <span class={`middle is-${t.middle <= t.target ? "passed" : "failed"}`} style={{ width: `${(t.middle / most) * 100}%` }} />
                <span class="aim" style={{ left: `${(t.target / most) * 100}%` }} />
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

/** When in the week runs start. */
function Hours({ runs }: { runs: Point[] }) {
  const [tip, setTip] = useState<Tipped>();
  const cells = useMemo(() => {
    const all = Array.from({ length: 7 }, () => new Array<number>(24).fill(0));
    for (const p of runs) {
      const at = new Date(p.t * 1000);
      all[(at.getDay() + 6) % 7]![at.getHours()]!++;
    }
    return all;
  }, [runs]);
  const most = Math.max(1, ...cells.flat());
  const names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  return (
    <Card title="When runs start" says="In your own time; the stronger the colour, the more">
      <Stage height={PH} label="Runs by weekday and hour" tip={tip} onPointerLeave={() => setTip(undefined)}>
        {(W) => {
          const left = 34;
          const w = (W - left) / 24;
          const h = BASE / 7;
          return (
            <>
              {cells.map((row, d) => (
                <g key={d}>
                  <text x="0" y={(d + 0.5) * h + 4}>
                    {names[d]}
                  </text>
                  {row.map((n, i) => (
                    <rect
                      key={i}
                      class="cell"
                      style={{ "--d": `${(d + i) * 26}ms`, "--o": n ? 0.18 + 0.82 * (n / most) : 0.05 }}
                      x={left + i * w + 1}
                      y={d * h + 1}
                      width={Math.max(1, w - 2)}
                      height={h - 2}
                      rx="2"
                      onPointerEnter={() =>
                        setTip({ x: left + (i + 0.5) * w, y: d * h - 2, text: `${names[d]} ${i}:00: ${n} ${n === 1 ? "run" : "runs"}` })
                      }
                    />
                  ))}
                </g>
              ))}
              {[0, 6, 12, 18].map((i) => (
                <text key={i} x={left + i * w} y={PH - 4}>
                  {`${i}:00`}
                </text>
              ))}
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

function Bars({ title, says, list, as, none }: { title: string; says: string; list: Named[]; as: (v: number) => string; none: string }) {
  const { at, seen } = useStage();
  const most = Math.max(...list.map((x) => x.value), 1e-9);
  return (
    <Card title={title} says={says}>
      <div ref={at} class={`stage ${seen ? "in" : ""}`}>
        {list.length === 0 && <p class="quiet">{none}</p>}
        <ul class="lengths">
          {list.slice(0, 8).map((x, i) => (
            <li key={(x.repo ?? "") + x.name} style={{ "--i": i }}>
              <span class="name">{x.repo ? `${short(x.repo)}, ${x.name}` : x.name}</span>
              <span class="num small">{as(x.value)}</span>
              <span class="length" style={{ width: `${(x.value / most) * 100}%` }} />
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

/** One bar for each day or week. */
function Amount({
  weeks,
  step,
  id,
  title,
  says,
  as,
}: {
  weeks: Week[];
  step: number;
  id: Key;
  title: string;
  says: string;
  as: (v: number) => string;
}) {
  const { over, at, on } = useWeek(weeks);
  const [width, setWidth] = useState(0);
  const most = Math.max(1, ...weeks.map((w) => w[id] ?? 0));
  const y = (v: number) => BASE - (v / most) * (BASE - 24);
  const v = over === undefined ? undefined : weeks[over]![id];
  return (
    <Card title={title} says={says}>
      <Stage
        height={PH}
        label={`${title}, over time`}
        none={!weeks.some((w) => w[id]) && "Nothing to count in this time."}
        tip={
          over === undefined
            ? undefined
            : {
                x: at(width).x(over),
                y: y(v ?? 0) - 6,
                text: `${when(weeks[over]!, step)}: ${v === null || v === undefined ? "none" : as(v)}`,
              }
        }
        {...on}
      >
        {(W) => {
          if (W !== width) queueMicrotask(() => setWidth(W));
          const { each, x } = at(W);
          return (
            <>
              <Rungs most={most} y={y} W={W} />
              {weeks.map((w, i) => {
                const n = w[id] ?? 0;
                return n > 0 ? (
                  <rect
                    key={w.start}
                    class="grow fill"
                    style={{ "--i": i }}
                    x={x(i) - bar(each) / 2}
                    y={y(n)}
                    width={bar(each)}
                    height={BASE - y(n)}
                    rx="3"
                    opacity={over === undefined || over === i ? 1 : 0.5}
                  />
                ) : null;
              })}
              <Weeks weeks={weeks} W={W} />
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

function Table({ weeks, step }: { weeks: Week[]; step: number }) {
  const columns = [
    ...TILES,
    { id: "minutes" as Key, name: "Machine minutes", as: whole },
    { id: "checks" as Key, name: "Checks on main", as: whole },
  ];
  const at = useGlides<HTMLDivElement>(".plate");
  useMelts(at);
  return (
    <div ref={at}>
      <div class="plate" style={{ overflowX: "auto" }}>
        <table class="list">
          <thead>
            <tr>
              <th>{step === 7 ? "Week of" : "Day"}</th>
              {columns.map((c) => (
                <th class="num" key={c.id}>
                  {c.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {weeks.toReversed().map((w) => (
              <tr key={w.start}>
                <td class="whole">{day(w.start)}</td>
                {columns.map((c) => (
                  <td class="num" key={c.id}>
                    {w[c.id] == null ? "none" : c.as(w[c.id]!)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

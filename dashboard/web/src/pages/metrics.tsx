import { useMemo, useState } from "preact/hooks";
import { type State, useData, type Week } from "../api";
import { Card, Count, lines, Stage, ticks, type Tipped, useStage } from "../charts";
import { go } from "../router";
import { short } from "../ui";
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
  weeks: Week[];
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

/** The week in eight numbers, each with its twelve weeks. `down` is for those that are better when small. */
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

export function MetricsPage() {
  const [repo, setRepo] = useState("");
  const [table, setTable] = useState(false);
  const { data, error, again } = useData<Numbers>(`metrics?repo=${repo}`, (w) => w.startsWith("run:"));
  return (
    <>
      <header class="head">
        <div>
          <h1>Metrics</h1>
          <p>The last twelve weeks{data ? `, ${data.runs.length.toLocaleString()} runs` : ""}. Times are the middle one of the week.</p>
        </div>
        <div class="acts">
          <RepoFilter value={repo} set={setRepo} />
          <button type="button" class="button" aria-pressed={table} onClick={() => setTable(!table)}>
            {table ? "Show charts" : "Show numbers"}
          </button>
        </div>
      </header>
      {!data ? (
        <Waiting like="metrics" error={error} again={again} />
      ) : table ? (
        <Table weeks={data.weeks} />
      ) : (
        <Charts n={data} key={repo} />
      )}
    </>
  );
}

function Charts({ n }: { n: Numbers }) {
  return (
    <>
      <div class="tiles">
        {TILES.map((t, i) => (
          <Tile key={t.id} weeks={n.weeks} at={i} {...t} />
        ))}
      </div>
      <div class="charts">
        <Board n={n} />
        <Scatter n={n} />
        <Ends weeks={n.weeks} />
        <Band weeks={n.weeks} />
        <Targets tiers={n.tiers} />
        <Hours runs={n.runs} />
        <Bars title="Where the minutes go" says="Machine time by suite" list={n.suites} as={minutes} />
        <Bars
          title="What had to be tried again"
          says="By what failed: standards' part, never a repository's"
          list={n.again}
          as={(v) => `${v} ${v === 1 ? "time" : "times"}`}
        />
        <Weekly weeks={n.weeks} id="minutes" title="Machine minutes" says="Of every run" as={minutes} />
        <Weekly weeks={n.weeks} id="checks" title="Checks on main" says="The most a run had" as={whole} />
      </div>
    </>
  );
}

function Tile({ weeks, id: key, name, says, as, down, at }: { weeks: Week[]; at: number } & (typeof TILES)[number]) {
  const stage = useStage();
  const values = weeks.map((w) => w[key]);
  const known = values.filter((v): v is number => v !== null);
  const now = values.at(-1) ?? null;
  const before = values.slice(0, -1).findLast((v) => v !== null) ?? null;
  const change = now !== null && before ? (now - before) / before : 0;
  const better = down ? change < 0 : change > 0;
  const most = Math.max(...known, 1e-9);
  const least = Math.min(...known, most * 0.6);
  const W = Math.max(stage.width, 1);
  const x = (i: number) => 3 + (i / (weeks.length - 1)) * (W - 6);
  const y = (v: number) => 33 - ((v - least) / (most - least || 1)) * 28;
  const { solid, bridges } = lines(values, x, y);
  const lastAt = values.findLastIndex((v) => v !== null);
  return (
    <div class="tile plate" style={{ "--i": at }}>
      <p class="name">{name}</p>
      <p class="big">{now === null ? <span class="quiet">None yet</span> : <Count to={now} as={as} go={stage.seen} />}</p>
      <p class="small quiet">{says}</p>
      <div ref={stage.at} class={`stage spark ${stage.seen ? "in" : ""}`} aria-hidden="true">
        {stage.width > 0 && known.length > 0 && (
          <svg width={W} height="38">
            {bridges.map((d) => (
              <path key={d} class="bridge" d={d} />
            ))}
            <path class="series drawn" d={solid} pathLength={1} />
            <circle class="dot pop" cx={x(lastAt)} cy={y(values[lastAt]!)} r="3.5" />
          </svg>
        )}
      </div>
      <p class="small trend">
        {Math.abs(change) >= 0.01 ? (
          <span
            class={better ? "good" : "worse"}
          >{`${change > 0 ? "Up" : "Down"} ${Math.round(Math.abs(change) * 100)}% on last week`}</span>
        ) : (
          <span class="quiet">As last week</span>
        )}
      </p>
    </div>
  );
}

const DAYS = 84;
const ENDS: [string, string][] = [
  ["passed", "Passed"],
  ["failed", "Failed"],
  ["standards", "Held up by standards"],
];

/** The signal box's own board: a row for each repository, a lamp for each day. */
function Board({ n }: { n: Numbers }) {
  const [tip, setTip] = useState<Tipped>();
  const until = new Date(n.until);
  const today = Math.floor(until.getTime() / 86_400_000);
  const rows = useMemo(() => {
    const all = n.repos.map(() => Array.from({ length: DAYS }, () => ({ passed: 0, failed: 0, standards: 0 })));
    for (const p of n.runs) {
      const at = DAYS - 1 - (today - Math.floor(p.t / 86_400));
      const cell = all[p.r]?.[at];
      if (cell && p.s in cell) cell[p.s as "passed"]++;
    }
    return all;
  }, [n]);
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
          const left = W < 560 ? 0 : 110;
          const span = W < 560 ? 42 : DAYS; // a phone has room for half of them
          const each = (W - left) / span;
          const r = Math.min(5, each * 0.36);
          return (
            <>
              {rows.map((cells, y) => (
                <g key={y}>
                  {left > 0 && (
                    <text x="0" y={top + y * rowH + rowH / 2 + 4} class="ink">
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
                    const when = day((today - (span - 1 - i)) * 86_400_000);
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
                              text: `${short(n.repos[y]!)}, ${when}: ${[c.passed && `${c.passed} passed`, c.failed && `${c.failed} failed`, c.standards && `${c.standards} held up`].filter(Boolean).join(", ")}`,
                            })
                          }
                        />
                      </g>
                    );
                  })}
                </g>
              ))}
              <text x={left} y={top + rows.length * rowH + 15}>
                {day((today - span + 1) * 86_400_000)}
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
  const from = +new Date(n.weeks[0]!.start) / 1000;
  const to = +new Date(n.until) / 1000;
  const sorted = runs.map((p) => p.d).sort((a, b) => a - b);
  const most = Math.max(4, (sorted[Math.floor(sorted.length * 0.99)] ?? 4) * 1.15);
  const y = (v: number) => H - 22 - (Math.min(v, most) / most) * (H - 34);
  return (
    <Card title="Every pull request's run" says="How long each took; press one to open it" wide key_={ENDS}>
      <Stage
        height={H}
        label={`${runs.length} runs of pull requests by day and minutes`}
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
                  class={`drop is-${p.s}`}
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
              <text x="34" y={H - 4}>
                {day(from * 1000)}
              </text>
              <text x={W} y={H - 4} text-anchor="end">
                minutes, until today
              </text>
            </>
          );
        }}
      </Stage>
    </Card>
  );
}

const PH = 170;
const BASE = PH - 20;

function useWeek(weeks: Week[]) {
  const [over, setOver] = useState<number>();
  const at = (W: number) => {
    const each = W / weeks.length;
    return { each, x: (i: number) => each * (i + 0.5) };
  };
  const move = (e: PointerEvent) => {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    setOver(Math.max(0, Math.min(weeks.length - 1, Math.floor(((e.clientX - box.left) / box.width) * weeks.length))));
  };
  return { over, at, on: { onPointerMove: move, onPointerLeave: () => setOver(undefined) } };
}

/** The lines a height is read against, each with its number above it at the left. */
const Rungs = ({ most, y, W, unit = "" }: { most: number; y: (v: number) => number; W: number; unit?: string }) => (
  <>
    {ticks(most)
      .slice(1)
      .map((t) => (
        <g key={t}>
          <line class="axis" x1="0" x2={W} y1={y(t)} y2={y(t)} />
          <text x="0" y={y(t) - 4}>
            {t.toLocaleString() + unit}
          </text>
        </g>
      ))}
  </>
);

const Weeks = ({ weeks, W }: { weeks: Week[]; W: number }) => (
  <>
    <line class="axis" x1="0" x2={W} y1={BASE} y2={BASE} />
    <text x="0" y={PH - 4}>
      {weeks[0] && day(weeks[0].start)}
    </text>
    <text x={W} y={PH - 4} text-anchor="end">
      {weeks.length > 0 && day(weeks.at(-1)!.start)}
    </text>
  </>
);

/** How each week's runs ended, one on top of the other. */
function Ends({ weeks }: { weeks: Week[] }) {
  const { over, at, on } = useWeek(weeks);
  const most = Math.max(1, ...weeks.map((w) => w.passed + w.failed + w.standards));
  const tip = over === undefined ? undefined : { i: over, w: weeks[over]! };
  const [width, setWidth] = useState(0);
  return (
    <Card title="How runs ended" says="Runs of each week" key_={ENDS}>
      <Stage
        height={PH}
        label="Runs of each week by how they ended"
        tip={
          tip && {
            x: at(width).x(tip.i),
            y: 8,
            text: `Week of ${day(tip.w.start)}: ${tip.w.passed} passed, ${tip.w.failed} failed, ${tip.w.standards} held up`,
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
                          x={x(i) - each * 0.34}
                          y={foot + 1}
                          width={each * 0.68}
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
function Band({ weeks }: { weeks: Week[] }) {
  const { over, at, on } = useWeek(weeks);
  const [width, setWidth] = useState(0);
  const most = Math.max(1, ...weeks.map((w) => w.slow ?? 0)) * 1.1;
  const y = (v: number) => BASE - (v / most) * (BASE - 14);
  const w = over === undefined ? undefined : weeks[over];
  return (
    <Card title="How long a run takes" says="The middle one, and up to where nine of ten stay">
      <Stage
        height={PH}
        label="Minutes a pull request's run took, by week"
        tip={
          w && {
            x: at(width).x(over!),
            y: w.slow === null ? BASE : y(w.slow) - 6,
            text:
              w.whole === null
                ? `Week of ${day(w.start)}: no run`
                : `Week of ${day(w.start)}: ${minutes(w.whole)}, nine of ten under ${minutes(w.slow!)}`,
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
              <Rungs most={most} y={y} W={W} unit=" min" />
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
        {tiers.length === 0 && <p class="quiet">No run has been measured yet.</p>}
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

function Bars({ title, says, list, as }: { title: string; says: string; list: Named[]; as: (v: number) => string }) {
  const { at, seen } = useStage();
  const most = Math.max(...list.map((x) => x.value), 1e-9);
  return (
    <Card title={title} says={says}>
      <div ref={at} class={`stage ${seen ? "in" : ""}`}>
        {list.length === 0 && <p class="quiet">Nothing, in twelve weeks.</p>}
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

function Weekly({ weeks, id, title, says, as }: { weeks: Week[]; id: Key; title: string; says: string; as: (v: number) => string }) {
  const { over, at, on } = useWeek(weeks);
  const [width, setWidth] = useState(0);
  const most = Math.max(1, ...weeks.map((w) => w[id] ?? 0));
  const y = (v: number) => BASE - (v / most) * (BASE - 24);
  const v = over === undefined ? undefined : weeks[over]![id];
  return (
    <Card title={title} says={says}>
      <Stage
        height={PH}
        label={`${title}, by week`}
        tip={
          over === undefined
            ? undefined
            : {
                x: at(width).x(over),
                y: y(v ?? 0) - 6,
                text: `Week of ${day(weeks[over]!.start)}: ${v === null || v === undefined ? "none" : as(v)}`,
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
                    x={x(i) - each * 0.34}
                    y={y(n)}
                    width={each * 0.68}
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

function Table({ weeks }: { weeks: Week[] }) {
  const columns = [
    ...TILES,
    { id: "minutes" as Key, name: "Machine minutes", as: whole },
    { id: "checks" as Key, name: "Checks on main", as: whole },
  ];
  return (
    <div class="plate" style={{ overflowX: "auto" }}>
      <table class="list">
        <thead>
          <tr>
            <th>Week of</th>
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
              <td>{day(w.start)}</td>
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
  );
}

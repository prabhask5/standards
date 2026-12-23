import { useState } from "preact/hooks";
import { useData, type Week } from "../api";
import { Waiting } from "../ui";
import { RepoFilter } from "./runs";

interface Metrics {
  weeks: Week[];
  incidents: Record<string, number>;
}
type Key = "main" | "answer" | "whole" | "rounds" | "standards" | "minutes";

const minutes = (v: number) => (v < 10 ? `${v.toFixed(1)} min` : `${Math.round(v).toLocaleString()} min`);
const CHARTS: { key: Key; name: string; says: string; as: (v: number) => string; whole?: number; bars?: boolean }[] = [
  { key: "answer", name: "Until the first failure", says: "From the push, for a pull request that fails", as: minutes },
  { key: "whole", name: "A pull request's whole run", says: "From the push to the verdict", as: minutes },
  { key: "main", name: "Main passed", says: "Share of the default branches' runs", as: (v) => `${Math.round(v * 100)}%`, whole: 1 },
  { key: "rounds", name: "Runs until green", says: "For each pull request, on average", as: (v) => v.toFixed(1) },
  {
    key: "standards",
    name: "Held up by standards",
    says: "Runs that ended for a reason no repository could fix. The goal is none.",
    as: (v) => String(v),
    bars: true,
  },
  { key: "minutes", name: "Runner minutes", says: "Of every run", as: (v) => Math.round(v).toLocaleString(), bars: true },
];

export function MetricsPage() {
  const [repo, setRepo] = useState("");
  const [table, setTable] = useState(false);
  const { data, error, again } = useData<Metrics>(`metrics?repo=${repo}`);
  return (
    <>
      <header class="head">
        <div>
          <h1>Metrics</h1>
          <p>The last 12 weeks. Times are the middle one of the week.</p>
        </div>
        <div class="acts">
          <RepoFilter value={repo} set={setRepo} />
          <button type="button" class="button" aria-pressed={table} onClick={() => setTable(!table)}>
            {table ? "Show charts" : "Show numbers"}
          </button>
        </div>
      </header>
      {!data ? (
        <Waiting error={error} again={again} />
      ) : table ? (
        <Numbers weeks={data.weeks} />
      ) : (
        <div class="charts">
          {CHARTS.map((c) => (
            <Chart weeks={data.weeks} {...c} id={c.key} />
          ))}
        </div>
      )}
    </>
  );
}

const day = (s: string) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function Chart({
  weeks,
  id,
  name,
  says,
  as,
  whole,
  bars,
}: {
  weeks: Week[];
  id: Key;
  name: string;
  says: string;
  as: (v: number) => string;
  whole?: number;
  bars?: boolean;
}) {
  const [over, setOver] = useState<number>();
  const values = weeks.map((w) => w[id]);
  const known = values.filter((v): v is number => v !== null);
  const now = values.at(-1);
  const most = whole ?? Math.max(1, ...known) * 1.1;
  const W = 300;
  const H = 90;
  const each = W / weeks.length;
  const x = (i: number) => each * (i + 0.5);
  const y = (v: number) => H - (v / most) * H;
  // Weeks without runs are gaps, not zeroes.
  let path = "";
  values.forEach((v, i) => {
    if (v !== null) path += `${i && values[i - 1] !== null ? "L" : "M"}${x(i)} ${y(v)}`;
  });
  const at = over === undefined ? undefined : values[over];
  return (
    <figure class="chart plate pad">
      <figcaption>{name}</figcaption>
      <p class="small quiet">{says}</p>
      <p class="now">{now == null ? <span class="quiet">None this week</span> : as(now)}</p>
      <div style={{ position: "relative" }}>
        <svg
          viewBox={`0 0 ${W} ${H + 18}`}
          role="img"
          aria-label={`${name}, by week: ${weeks.map((w, i) => `${day(w.start)} ${values[i] == null ? "none" : as(values[i])}`).join(", ")}`}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            setOver(Math.max(0, Math.min(weeks.length - 1, Math.floor(((e.clientX - box.left) / box.width) * weeks.length))));
          }}
          onPointerLeave={() => setOver(undefined)}
        >
          <line class="axis" x1="0" x2={W} y1={H} y2={H} />
          {over !== undefined && <line class="axis" x1={x(over)} x2={x(over)} y1="0" y2={H} />}
          {bars
            ? values.map(
                (v, i) =>
                  v !== null &&
                  v > 0 && (
                    <path
                      key={i}
                      class="bar"
                      d={bar(x(i) - each * 0.36, y(v), each * 0.72, H - y(v))}
                      opacity={over === undefined || over === i ? 1 : 0.55}
                    />
                  ),
              )
            : known.length > 0 && <path class="series" d={path} />}
          {!bars &&
            values.map(
              (v, i) =>
                v !== null &&
                (i === (over ?? values.length - 1) || (values[i - 1] == null && values[i + 1] == null)) && (
                  <circle key={i} class="dot" cx={x(i)} cy={y(v)} r="4" />
                ),
            )}
          <text x="0" y={H + 15}>
            {weeks[0] && day(weeks[0].start)}
          </text>
          <text x={W} y={H + 15} text-anchor="end">
            {weeks.length > 0 && day(weeks.at(-1)!.start)}
          </text>
        </svg>
        {over !== undefined && (
          <p class="tip" style={{ left: `${Math.min(85, Math.max(15, (x(over) / W) * 100))}%`, top: 0 }}>
            {`Week of ${day(weeks[over]!.start)}: ${at == null ? "none" : as(at)}`}
          </p>
        )}
      </div>
    </figure>
  );
}

/** A bar with its top corners rounded and its foot flat on the axis. */
function bar(x: number, y: number, w: number, h: number): string {
  const r = Math.min(3, h);
  return `M${x} ${y + h}V${y + r}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}V${y + h}Z`;
}

function Numbers({ weeks }: { weeks: Week[] }) {
  return (
    <div class="plate" style={{ overflowX: "auto" }}>
      <table class="list">
        <thead>
          <tr>
            <th>Week of</th>
            {CHARTS.map((c) => (
              <th class="num" key={c.key}>
                {c.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.toReversed().map((w) => (
            <tr key={w.start}>
              <td>{day(w.start)}</td>
              {CHARTS.map((c) => (
                <td class="num" key={c.key}>
                  {w[c.key] == null ? "none" : c.as(w[c.key]!)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

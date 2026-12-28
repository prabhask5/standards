import type { ComponentChildren } from "preact";
import { useLayoutEffect } from "preact/hooks";
import "./loading.css";
import { Empty, Press } from "./ui";

/* What is on the page while something is read: the page's own shape, with a train going over it. The
   shapes follow the pages' own classes, so that nothing moves when the words come.

   It is seen while the browser is busy with the page itself, so it costs next to nothing: whatever
   moves is an element of its own that is painted once and then only moved (the graphics card does that,
   without the page), and there are few of them. Nothing inside a drawing moves: a browser paints the
   whole drawing again for it, sixty times a second. */

/** Words that are not there yet. `w` is how wide, in em or percent. */
const Bone = ({ w, h = 0.75 }: { w: number | string; h?: number }) => (
  <span class="bone" style={{ width: typeof w === "number" ? `${w}em` : w, height: `${h}em` }} />
);
const Lamp = ({ w = 5 }: { w?: number }) => (
  <span class="state">
    <span class="lamp" />
    <Bone w={w} />
  </span>
);
const Pressed = ({ w = "6.5rem" }: { w?: string }) => <span class="bone pressed" style={{ width: w }} />;

// Widths that look like words and not like a pattern. The same ones each time: a page that is asked
// for twice does not look different.
const WIDE = [15, 19, 12, 17, 21, 14, 18, 11, 16, 20];
const some = (n: number) => Array.from({ length: n }, (_, i) => i);

function Rows({ n, act = false, from = 0, lines = 1 }: { n: number; act?: boolean; from?: number; lines?: number }) {
  return (
    <ul class="plate entries">
      {some(n).map((i) => (
        <li class={`entry ${act ? "has-act" : ""}`} key={i}>
          <div class="what">
            <p class="title">
              <Bone w={WIDE[(i + from) % 10]!} h={0.875} />
            </p>
            {some(lines).map((l) => (
              <p class="under" key={l}>
                <Bone w={WIDE[(i + from + l + 3) % 10]! * 0.8} />
              </p>
            ))}
          </div>
          <div class="how">
            <Lamp w={4 + ((i * 3) % 4)} />
          </div>
          {act && (
            <div class="act">
              <Pressed w="100%" />
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

const Head = ({ under = true, acts = 0 }: { under?: boolean; acts?: number }) => (
  <header class="head">
    <div>
      <h1>
        <Bone w={11} h={0.8} />
      </h1>
      {under && (
        <p>
          <Bone w={24} />
        </p>
      )}
    </div>
    {acts > 0 && (
      <div class="acts">
        {some(acts).map((i) => (
          <Pressed key={i} w="9rem" />
        ))}
      </div>
    )}
  </header>
);
const Part = ({ children, w = 9 }: { children: ComponentChildren; w?: number }) => (
  <section>
    <h2>
      <Bone w={w} h={0.8} />
    </h2>
    {children}
  </section>
);
const Deck = () => (
  <div class="plate">
    <div class="deck">
      <div class="states">
        <Lamp w={5} />
        <Lamp w={7} />
      </div>
      <div class="acts">
        <Pressed />
        <Pressed />
      </div>
    </div>
  </div>
);
const Words = ({ lines }: { lines: number }) => (
  <div class="words">
    {some(lines).map((i) => (
      <Bone key={i} w={`${i === lines - 1 ? 44 : 78 + ((i * 7) % 20)}%`} />
    ))}
  </div>
);
/** Lines that grow where a run's suites will be. */
const Lanes = () => (
  <div class="plate pad lanes">
    {[
      [0, 22],
      [18, 40],
      [20, 58],
      [24, 74],
    ].map(([from, long], i) => (
      <span class="lane" key={i} style={{ marginLeft: `${from}%`, width: `${long}%` }} />
    ))}
  </div>
);
const Chart = ({ across = false, i }: { across?: boolean; i: number }) => (
  <figure class={`plate pad chart ${across ? "across" : ""}`}>
    <figcaption>
      <Bone w={8 + (i % 3) * 2} h={0.875} />
      <Bone w={14} />
    </figcaption>
    <div class="grows">
      {some(3).map((group) => (
        <svg key={group} viewBox={`0 0 ${across ? 40 : 14} 100`} preserveAspectRatio="none" style={{ "--n": group }}>
          {some(across ? 40 : 14)
            .filter((k) => k % 3 === group)
            .map((k) => (
              <rect key={k} x={k + 0.08} y={72 - ((k * 37 + i * 19) % 68)} width="0.84" height="100" />
            ))}
        </svg>
      ))}
    </div>
  </figure>
);

const SHAPES = {
  home: () => (
    <>
      <Head />
      <Rows n={3} act />
      <Part>
        <Rows n={1} from={3} />
      </Part>
      <Part>
        <Rows n={5} from={4} />
      </Part>
    </>
  ),
  list: () => <Rows n={9} />,
  pulls: () => <Rows n={5} act />,
  runs: () => (
    <>
      <section class="day">
        <h2>
          <Bone w={4} />
        </h2>
        <Rows n={6} />
      </section>
      <section class="day">
        <h2>
          <Bone w={6} />
        </h2>
        <Rows n={3} from={6} />
      </section>
    </>
  ),
  pull: () => (
    <>
      <Head />
      <Deck />
      <div class="tabs">
        {[7, 5, 8].map((w, i) => (
          <span class="tab" key={i}>
            <Bone w={w} />
          </span>
        ))}
      </div>
      <Part w={7}>
        <div class="plate pad">
          <Words lines={7} />
        </div>
      </Part>
      <Part w={6}>
        <div class="plate pad">
          <Words lines={3} />
        </div>
      </Part>
    </>
  ),
  diff: () => (
    <div class="plate pad code">
      {some(22).map((i) => (
        <p key={i} class={i % 9 === 3 || i % 9 === 4 ? "gone" : i % 9 > 4 && i % 9 < 8 ? "new" : ""}>
          <Bone w={1.5} h={0.625} />
          <Bone w={`${22 + ((i * 29) % 47)}%`} h={0.625} />
        </p>
      ))}
    </div>
  ),
  run: () => (
    <>
      <Head />
      <Deck />
      <Part w={0}>
        <Lanes />
      </Part>
      <Part w={5}>
        <Rows n={5} from={4} />
      </Part>
    </>
  ),
  test: () => (
    <>
      <Head />
      <div class="plate">
        <div class="deck">
          <Lamp w={7} />
          <Pressed />
        </div>
        <div class="pad">
          <div class="tries">
            <span />
          </div>
        </div>
      </div>
      <Part>
        <div class="plate pad">
          <Words lines={4} />
        </div>
      </Part>
    </>
  ),
  metrics: () => (
    <>
      <div class="tiles">
        {some(8).map((i) => (
          <div class="plate tile" key={i} style={{ "--i": i }}>
            <Bone w={8} h={0.875} />
            <p class="big">
              <Bone w={2.6} h={0.75} />
            </p>
            <Bone w={10} />
            <div class="pulse">
              <div>
                <svg viewBox="0 0 200 40" preserveAspectRatio="none">
                  <path d="M0 30 20 24 40 28 60 14 80 20 100 12 120 22 140 10 160 18 180 8 200 12" />
                </svg>
              </div>
            </div>
          </div>
        ))}
      </div>
      <div class="charts">
        <Chart across i={0} />
        {some(6).map((i) => (
          <Chart key={i} i={i + 1} />
        ))}
      </div>
    </>
  ),
  repos: () => (
    <>
      <Head under={false} />
      <Rows n={8} />
    </>
  ),
  repo: () => (
    <>
      <Head acts={2} />
      <Rows n={3} />
      <Part w={4}>
        <Rows n={5} from={3} />
      </Part>
      <Part w={10}>
        <ul class="asked">
          {some(9).map((i) => (
            <li key={i}>
              <span class="cell">
                <Lamp w={6 + ((i * 3) % 5)} />
              </span>
            </li>
          ))}
        </ul>
      </Part>
    </>
  ),
  machine: () => (
    <>
      <Head acts={2} />
      <div class="plate facts">
        {some(3).map((i) => (
          <div key={i}>
            <p>
              <Bone w={6} />
            </p>
            <p>
              <Bone w={8} />
            </p>
          </div>
        ))}
      </div>
      <Part>
        <Rows n={3} act />
      </Part>
    </>
  ),
  hire: () => (
    <>
      <Head />
      <div class="stack form">
        {some(5).map((i) => (
          <div class="field" key={i}>
            <Bone w={6} />
            <Pressed w="100%" />
          </div>
        ))}
      </div>
    </>
  ),
  machines: () => (
    <>
      <Head acts={1} />
      <Part>
        <Rows n={2} act from={0} />
      </Part>
      <Part w={11}>
        <Rows n={3} from={2} />
      </Part>
    </>
  ),
  standards: () => (
    <>
      <Head />
      <Part>
        <Rows n={2} />
      </Part>
      <Part w={14}>
        <Rows n={6} act from={3} />
      </Part>
    </>
  ),
  settings: () => (
    <div class="column">
      <Head under={false} />
      <ul class="plate settings">
        {some(9).map((r) => (
          <li key={r}>
            <div class="setting">
              <span class="what words">
                <Bone w={8 + ((r * 3) % 5)} />
                <Bone w={11 + ((r * 5) % 7)} h={0.625} />
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  ),
};
export type Shape = keyof typeof SHAPES;

const COACH = 128; // how long one is, in the drawing's own units
const COACHES = [0, 1, 2];
const WHEELS = [22, 100];

const Coach = ({ first }: { first: boolean }) => (
  <>
    <path class="body" d={first ? "M4 6h92q22 0 28 26v14h-120Z" : "M4 6h116v40h-116Z"} />
    <path class="stripe" d={`M4 34h${first ? 119 : 116}`} />
    {some(first ? 4 : 5).map((k) => (
      <rect class="window" key={k} x={14 + k * 20} y="14" width="14" height="13" rx="2" />
    ))}
    {first && <path class="window" d="M97 14h4q9 1 12 13h-16Z" />}
  </>
);
const Wheel = () => (
  <>
    <circle r="8" />
    <path d="M-6 0h12M0-6v12" />
  </>
);
const LIGHT = "M392 26 594 2V58L392 38Z";

/** Over the page, in the room above it: the train goes by, and lights what it passes. */
const Passing = () => (
  <div class="passing" aria-hidden="true">
    <div class="rail-line" />
    <svg class="train" viewBox="0 0 594 60">
      <path class="light" d={LIGHT} />
      {COACHES.map((c) => (
        <g key={c} transform={`translate(${c * COACH})`}>
          <Coach first={c === 2} />
          {WHEELS.map((at) => (
            <g class="wheel" key={at} transform={`translate(${at} 50)`}>
              <Wheel />
            </g>
          ))}
        </g>
      ))}
    </svg>
  </div>
);

/** One layer of the scene: what of the drawing is in `box` (x, y, width, height), where it belongs. */
function Layer({ is, box, children }: { is: string; box: [number, number, number, number]; children: ComponentChildren }) {
  const [x, y, w, h] = box;
  return (
    <svg class={is} viewBox={box.join(" ")} style={{ ...placed(x, y, w, h) }}>
      {children}
    </svg>
  );
}
const placed = (x: number, y: number, w: number, h: number) => ({
  left: `${x / 6.4}%`,
  top: `${y / 2.1}%`,
  width: `${w / 6.4}%`,
  height: `${h / 2.1}%`,
});

/** A signal beside the line. The arm of the next one goes up as the train comes by. */
const Signal = ({ x, next = false }: { x: number; next?: boolean }) => (
  <div class={`signal ${next ? "next" : ""}`} style={placed(x - 8, 100, 48, 72)}>
    <svg viewBox="-8 -70 48 72">
      <path class="post" d="M0 0v-62" />
    </svg>
    <svg class="arm" viewBox="-8 -70 48 72">
      <path d="M0-58h26" />
      <circle cy="-58" r="4" />
    </svg>
  </div>
);

const Scene = () => (
  <div class="scene train" aria-hidden="true">
    <Layer is="sky" box={[0, 0, 640, 210]}>
      <circle cx="512" cy="58" r="24" />
    </Layer>
    <Layer is="clouds" box={[0, 0, 1280, 80]}>
      <path
        d={[90, 400]
          .flatMap((x, i) =>
            [0, 640].map((on) => `M${x + on} ${46 + i * 22}h84a11 11 0 0 0 0-22 20 20 0 0 0-36-8 15 15 0 0 0-26 6h-20a12 12 0 0 0-2 24Z`),
          )
          .join("")}
      />
    </Layer>
    <Layer is="far" box={[0, 50, 1440, 130]}>
      <path d="M0 150q80-62 160-30t160-8 160 18 160-34 160 54q80-62 160-30t160-8 160 18 160-34 160 54V210H0Z" />
    </Layer>
    <Layer is="near" box={[0, 120, 1280, 60]}>
      <path d="M0 160q60-34 130-14t150-6 170 16 190 4q60-34 130-14t150-6 170 16 190 4V210H0Z" />
    </Layer>
    <Layer is="poles" box={[0, 80, 800, 92]}>
      {some(5).map((i) => (
        <path key={i} d={`M${i * 160 + 40} 168V84m-14 10h28m-28 12h28`} />
      ))}
      {some(6).map((i) => (
        <path key={i} class="wire" d={`M${i * 160 - 120} 94q80 18 160 0m-160 12q80 18 160 0`} />
      ))}
    </Layer>
    <Signal x={300} />
    <Signal x={940} next />
    <Layer is="bed" box={[0, 168, 640, 42]}>
      <rect y="170" width="640" height="40" />
      <path d="M0 171H640" />
    </Layer>
    <Layer is="sleepers" box={[0, 173, 672, 8]}>
      <path d="M-40 177H672" />
    </Layer>
    <Layer is="light" box={[462, 113, 202, 60]}>
      <path transform="translate(70 113)" d={LIGHT} />
    </Layer>
    {COACHES.map((c) => (
      <div class="coach" key={c} style={{ ...placed(70 + c * COACH, 113, COACH, 60), "--n": c }}>
        <svg viewBox="0 0 128 60">
          <Coach first={c === 2} />
        </svg>
        {WHEELS.map((at) => (
          <svg class="wheel" key={at} viewBox="-9 -9 18 18" style={{ left: `${(at - 9) / 1.28}%` }}>
            <Wheel />
          </svg>
        ))}
      </div>
    ))}
  </div>
);

/** What went wrong, or the shape of what is coming. `gone` is what is not there, when that is the answer. */
export function Waiting({ like, error, again, gone }: { like: Shape; error: string; again: () => unknown; gone?: string | false }) {
  if (error && gone)
    return (
      <>
        <header class="head">
          <h1>{gone}</h1>
        </header>
        <Empty title={error}>The link to it may be an old one: what is no longer kept is only on GitHub.</Empty>
      </>
    );
  if (error)
    return (
      <div class="note bad">
        <p>{error}</p>
        <Press go={async () => again()} doing="Asking…">
          Try again
        </Press>
      </div>
    );
  return <Skeleton like={like} />;
}

const GLANCE = 200;
export function Skeleton({ like }: { like: Shape }) {
  // What was waited for comes in one row after the other. It is said on the page's own element,
  // before anything of it is painted.
  useLayoutEffect(() => {
    const since = Date.now();
    return () => {
      const page = document.getElementById("main");
      if (!page || Date.now() - since < GLANCE) return; // it was hardly seen: the words are simply there
      page.dataset["arrives"] = "";
      window.setTimeout(() => delete page.dataset["arrives"], 1200);
    };
  }, []);
  const Shape = SHAPES[like];
  return (
    <div class="waiting" role="status">
      <span class="unseen">Reading…</span>
      <Passing />
      <div class="shape" aria-hidden="true">
        <Shape />
        <div class="beam" />
      </div>
    </div>
  );
}

/** A part of a page that is read by itself: rows of a list, or lines of a log. */
export function Reading({ rows = 0, lines = 0 }: { rows?: number; lines?: number }) {
  return (
    <div class="waiting" role="status">
      <span class="unseen">Reading…</span>
      <div class="shape" aria-hidden="true">
        {rows > 0 && <Rows n={rows} />}
        {lines > 0 && (
          <div class="plate pad">
            <Words lines={lines} />
          </div>
        )}
        <div class="beam" />
      </div>
    </div>
  );
}

export interface FirstRead {
  repos: { name: string; read: boolean }[];
}

/** The whole screen: a train under way, and what of GitHub has been read. For the first time all of it
 *  is read, which takes a minute or two, and while the page itself starts. */
export function UnderWay({ first }: { first?: FirstRead | undefined }) {
  const all = first?.repos ?? [];
  const read = all.filter((r) => r.read).length;
  const now = all.find((r) => !r.read);
  return (
    <div class="under-way" role="status">
      <Scene />
      {first ? (
        <>
          <h1>Reading GitHub</h1>
          <p class="quiet">
            {now ? `${now.name.split("/")[1]}, ${read + 1} of ${all.length}. ` : ""}
            This is the first time, so it takes a minute or two.
          </p>
          <div class="line-ahead" style={{ "--done": all.length ? read / all.length : 0 }}>
            <span />
          </div>
          <ul class="stops">
            {all.map((r) => (
              <li key={r.name} class={r.read ? "read" : r === now ? "now" : ""}>
                <span class="lamp" />
                {r.name.split("/")[1]}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <span class="unseen">Starting…</span>
      )}
    </div>
  );
}

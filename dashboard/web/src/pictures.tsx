// What stands above a page that is not there, and above one that broke. Fetched when one of them is: nobody waits for
// them, and most never see them. Drawn once; only transforms and opacity move.
import type { ComponentChildren } from "preact";
import "./pictures.css";

const SKY = "#d5e4ea";
const SUN = "#fbf3d6";
const CLOUD = "#f2f7f8";
const FAR = "#b3cbc6";
const NEAR = "#8fb3a5";
const BED = "#c3bfae";
const WOOD = "#7f7663";
const IRON = "#4b5a55";
const COACH = "#1c5a4b";
const RED = "#c2402f";
const GLASS = "#e8f4f1";
const LIGHT = "#fff6cf";
const GRASS = "#5f9079";
const LEAF = "#5f9f86";
const BIRD = "#33433e";

function Land({ children }: { children: ComponentChildren }) {
  const clouds = [90, 400].flatMap((x, i) =>
    [0, 640].map((on) => `M${x + on} ${46 + i * 22}h84a11 11 0 0 0 0-22 20 20 0 0 0-36-8 15 15 0 0 0-26 6h-20a12 12 0 0 0-2 24Z`),
  );
  return (
    <svg class="moment" viewBox="0 0 640 210" aria-hidden="true">
      <path d="M0 0h640v210H0z" fill={SKY} />
      <circle cx="512" cy="52" r="24" fill={SUN} />
      <path class="clouds-by" fill={CLOUD} d={clouds.join("")} />
      <path d="M0 150q80-62 160-30t160-8 160 18 160-34V210H0Z" fill={FAR} />
      <path d="M0 160q60-34 130-14t150-6 170 16 190 4V210H0Z" fill={NEAR} />
      {children}
    </svg>
  );
}
function Rails({ to }: { to: number }) {
  return (
    <>
      <path d={`M0 177H${to}`} stroke={WOOD} stroke-width="7" stroke-dasharray="9 23" />
      <path d={`M0 171H${to}`} stroke={IRON} stroke-width="3" />
    </>
  );
}
function Coach({ at, first }: { at: number; first?: boolean }) {
  return (
    <g transform={`translate(${at} 113)`}>
      <path d={first ? "M4 6h92q22 0 28 26v14h-120Z" : "M4 6h116v40h-116Z"} fill={COACH} />
      <path d={`M4 34h${first ? 119 : 116}`} stroke="#4cc284" stroke-width="4" />
      {Array.from({ length: first ? 4 : 5 }, (_, k) => (
        <rect key={k} x={14 + k * 20} y="14" width="14" height="13" rx="2" fill={GLASS} />
      ))}
      {first && (
        <>
          <path d="M97 14h4q9 1 12 13h-16Z" fill={GLASS} />
          <circle class="head-lamp" cx="119" cy="39" r="3.5" fill={LIGHT} />
        </>
      )}
      {[22, 100].map((x) => (
        <g key={x} transform={`translate(${x} 50)`}>
          <circle r="8" fill="#26332f" />
          <path d="M-6 0h12M0-6v12" stroke="#8a9893" stroke-width="1.5" />
        </g>
      ))}
    </g>
  );
}
const Train = () => (
  <>
    <Coach at={-76} />
    <Coach at={52} />
    <Coach at={180} first />
  </>
);
const Tuft = ({ x, size }: { x: number; size: number }) => (
  <path transform={`translate(${x} 172) scale(${size})`} d="M0 0q-2-10-8-14q8 2 10 9q0-10 5-16q0 9-1 16q4-7 10-8q-7 5-8 13z" fill={GRASS} />
);
const Flower = ({ x, y, of }: { x: number; y: number; of: string }) => (
  <g transform={`translate(${x} ${y})`}>
    <path d="M0 0v13" stroke={GRASS} stroke-width="2" />
    <circle r="4" fill={of} />
    <circle r="1.5" fill={SUN} />
  </g>
);

/** The end of the line: the train comes to the buffers, and behind them is a meadow. */
function Lost() {
  return (
    <Land>
      <path d="M0 170h426q8 14 30 40H0z" fill={BED} />
      <path d="M426 170h214v40H456q-22-26-30-40z" fill="#86ab9b" />
      <path d="M448 182q60 14 192 4" stroke={NEAR} stroke-width="3" fill="none" />
      <Rails to={424} />
      <g class="rolls-in">
        <Train />
        <path d="M300 150L404 134V176L300 156Z" fill={LIGHT} opacity=".5" />
      </g>
      <g transform="translate(414 170)">
        <path d="M-6 0L10-34M22 0L10-34M10-34V0" stroke={IRON} stroke-width="5" stroke-linecap="round" />
        <path d="M-8-44h26v15H-8z" fill={RED} />
        <path d="M0-44h7v15H0z" fill="#fafcfa" />
      </g>
      <g class="hops">
        <path d="M-9 0q0-9 9-9q3-6 8-4l5 2-4 2q0 9-9 9z" fill={BIRD} />
        <path d="M-9 0l-8 3 8-6z" fill={BIRD} />
        <path d="M0 0v4M4 0v4" stroke={BIRD} stroke-width="1.2" />
      </g>
      <Tuft x={446} size={1.1} />
      <Tuft x={470} size={0.8} />
      <Flower x={462} y={158} of="#e8c65a" />
      <Flower x={486} y={166} of="#d98a7c" />
      <Flower x={520} y={170} of="#e8c65a" />
      <Tuft x={540} size={1} />
      <Flower x={566} y={166} of="#fafcfa" />
      <Flower x={598} y={172} of="#d98a7c" />
      <Tuft x={612} size={0.9} />
    </Land>
  );
}

/** A tree on the track: the signal falls to stop, and the train waits in front of it. */
function Broke() {
  return (
    <Land>
      <path d="M0 170h640v40H0z" fill={BED} />
      <Rails to={640} />
      <g transform="translate(372 170)">
        <path d="M0 0v-78" stroke={IRON} stroke-width="4.5" />
        <path d="M-8 0h16" stroke={IRON} stroke-width="5" />
        <g class="falls-to-stop">
          <path d="M-2-78h36v12H-2z" fill={RED} />
          <path d="M22-78h5v12h-5z" fill="#fafcfa" />
        </g>
        <circle cy="-72" r="5" fill={IRON} />
      </g>
      <g class="brakes">
        <Train />
      </g>
      <path class="blinks" d="M300 150L452 126V178L300 156Z" fill={LIGHT} opacity=".6" />
      <g transform="translate(452 0)">
        <path d="M8 164L150 148l6 14L10 178z" fill="#8a6f52" />
        <path d="M8 164l142-16 2 5L9 170z" fill="#a08464" />
        <ellipse cx="9" cy="171" rx="5" ry="7.5" fill="#c9ad86" />
        <ellipse cx="9" cy="171" rx="2.3" ry="3.8" fill="none" stroke="#8a6f52" stroke-width="1.2" />
        <path d="M52 160L40 138M84 156l12-24" stroke="#8a6f52" stroke-width="5" stroke-linecap="round" />
        <g class="rustles">
          <circle cx="118" cy="134" r="24" fill="#4d8a72" />
          <circle cx="150" cy="146" r="27" fill="#3f7862" />
          <circle cx="142" cy="118" r="21" fill={LEAF} />
          <circle cx="98" cy="128" r="13" fill={LEAF} />
          <circle cx="38" cy="134" r="9" fill={LEAF} />
        </g>
      </g>
      {[0, 1, 2].map((i) => (
        <path
          key={i}
          class="leaf-falls"
          style={{ animationDelay: `${-i * 1.7}s` }}
          d={`M${540 + i * 26} 108q6-5 10 0q-5 5-10 0z`}
          fill={LEAF}
        />
      ))}
    </Land>
  );
}

export const Moment = ({ of }: { of: "lost" | "broke" }) => (of === "lost" ? <Lost /> : <Broke />);

import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { type File, useData } from "./api";
import { askColours } from "./colour/ask";
import type { Line } from "./colour/colour";
import { grammarOf } from "./colour/languages";
import { Waiting } from "./loading";
import { Empty } from "./ui";

// Only the lines near the screen are on the page: a change of a hundred thousand lines scrolls like one
// of a hundred. The rest is blank room of the height it had, or will have.
const LINE = 19; // pixels of a line that does not wrap
const CHUNK = 60; // lines that come and go together
const NEAR = "1200px 0px";
const PIECE = 600; // lines that are read together for their colours, about: a piece ends at an empty line

interface Row {
  kind: "add" | "del" | "hunk" | "";
  a: string;
  b: string;
  text: string;
}

export function rowsOf(patch: string): Row[] {
  let a = 0;
  let b = 0;
  return patch.split("\n").map((l): Row => {
    const at = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l);
    if (at) {
      a = Number(at[1]);
      b = Number(at[2]);
      return { kind: "hunk", a: "", b: "", text: l };
    }
    if (l.startsWith("\\")) return { kind: "", a: "", b: "", text: l };
    const kind = l[0] === "+" ? "add" : l[0] === "-" ? "del" : "";
    return { kind, a: kind === "add" ? "" : String(a++), b: kind === "del" ? "" : String(b++), text: l.slice(1) };
  });
}

const watched = new Map<Element, (near: boolean) => void>();
let eye: IntersectionObserver | undefined;
/** Whether an element is on the screen or about to be. One observer watches all of them. */
function useNear() {
  const at = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const el = at.current!;
    eye ??= new IntersectionObserver((seen) => seen.forEach((s) => watched.get(s.target)?.(s.isIntersecting)), { rootMargin: NEAR });
    watched.set(el, setNear);
    eye.observe(el);
    return () => {
      watched.delete(el);
      eye?.unobserve(el);
    };
  }, []);
  return [at, near] as const;
}

const SIGN = { add: "+", del: "−", hunk: "", "": "" };

/** A part of a patch that is coloured as one: what is written in it is all there is to know what a line is. */
class Piece {
  lines: (Line | null)[] | null = null;
  #asked?: Promise<void>;
  constructor(
    readonly rows: Row[],
    readonly raw: string[],
    readonly grammar: string,
  ) {}
  colours() {
    return (this.#asked ??= askColours(this.grammar, this.raw).then((lines) => void (this.lines = lines)));
  }
}

/** The pieces of the changes that show, which know their colours: what was coloured once is not seen without again. */
const made = new Map<string, Piece[]>();
let madeOf = "";
function piecesOf(patch: string, file: string): Piece[] {
  const name = `${file}\n${patch}`;
  const had = made.get(name);
  if (had) return had;
  const grammar = grammarOf(file, patch);
  const raw = patch.split("\n");
  const rows = rowsOf(patch);
  const pieces: Piece[] = [];
  let from = 0;
  for (let i = 1; i <= rows.length; i++) {
    const long = i - from;
    if (i < rows.length && rows[i]!.kind !== "hunk" && !(long >= PIECE && (!rows[i]!.text.trim() || long >= PIECE * 1.5))) continue;
    pieces.push(new Piece(rows.slice(from, i), raw.slice(from, i), grammar));
    from = i;
  }
  made.set(name, pieces);
  return pieces;
}

function Text({ line, text }: { line?: Line | null; text: string }) {
  if (!line) return <>{text}</>;
  const parts = [];
  for (let i = 0; i < line.length; i += 2) parts.push(line[i] ? <span class={`c-${line[i]}`}>{line[i + 1]}</span> : line[i + 1]);
  return <>{parts}</>;
}

function Chunk({ piece, from }: { piece: Piece; from: number }) {
  const [at, near] = useNear();
  const rows = useMemo(() => piece.rows.slice(from, from + CHUNK), [piece, from]);
  const [, coloured] = useState(false);
  useEffect(() => {
    if (!near || !piece.grammar || piece.lines) return;
    let here = true;
    void piece.colours().then(() => here && coloured(true));
    return () => void (here = false);
  }, [near, piece]);
  const tall = useRef(rows.length * LINE);
  useEffect(() => {
    if (near && at.current) tall.current = at.current.offsetHeight;
  }, [near]);
  return (
    <div ref={at} style={near ? undefined : { height: `${tall.current}px` }}>
      {near &&
        rows.map((r, i) => (
          <div key={i} class={`line-of ${r.kind}`}>
            <span class="n">{r.a}</span>
            <span class="n">{r.b}</span>
            <span class="sign">{SIGN[r.kind]}</span>
            <span class="text">
              <Text line={piece.lines?.[from + i]} text={r.text} />
            </span>
          </div>
        ))}
    </div>
  );
}

function Patch({ text, file }: { text: string; file: string }) {
  const [at, near] = useNear();
  const seen = useRef(false);
  seen.current ||= near;
  const lines = useMemo(() => text.split("\n").length, [text]);
  const chunks = useMemo(() => {
    if (!seen.current) return [];
    return piecesOf(text, file).flatMap((piece) =>
      Array.from({ length: Math.ceil(piece.rows.length / CHUNK) }, (_, i) => ({ piece, from: i * CHUNK })),
    );
  }, [text, file, seen.current]);
  return (
    <div ref={at} class="diff" style={seen.current ? undefined : { height: `${lines * LINE}px` }}>
      {chunks.map((c, i) => (
        <Chunk key={i} {...c} />
      ))}
    </div>
  );
}

function OneFile({ f }: { f: File }) {
  const [open, setOpen] = useState(true);
  return (
    <section class="plate one-file">
      <h3>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <code>{f.previous_filename ? `${f.previous_filename} → ${f.filename}` : f.filename}</code>
          <span class="num small">
            <span class="plus">+{f.additions}</span> <span class="minus">−{f.deletions}</span>
          </span>
        </button>
      </h3>
      {open &&
        (f.patch ? (
          <Patch text={f.patch} file={f.filename} />
        ) : (
          <p class="pad quiet">GitHub shows no difference here: the file is binary, very large, or was only moved.</p>
        ))}
    </section>
  );
}

const PATIENCE = 400; // ms that the first lines wait for their colours
/** Whether what is on the screen first has its colours: they came a moment after the lines, which was one more change. */
function useColoured(files: File[] | undefined): boolean {
  const first = files?.find((f) => f.patch);
  const piece = first && piecesOf(first.patch!, first.filename)[0];
  const ready = !piece?.grammar || !!piece.lines;
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!piece || ready) return;
    let here = true;
    const go = () => here && setLate(true);
    void piece.colours().then(go);
    const timer = window.setTimeout(go, PATIENCE);
    return () => {
      here = false;
      window.clearTimeout(timer);
    };
  }, [piece]);
  useEffect(() => () => made.clear(), []);
  return ready || late;
}

/** What a pull request changes. It is asked for when somebody looks at it, not with the page. */
export function Diff({ at }: { at: string }) {
  if (madeOf !== at) made.clear();
  madeOf = at;
  const { data, error, again } = useData<File[]>(`${at}/files`, (w) => w === `pull:${at.slice(6).replace(/\/(\d+)$/, "#$1")}`);
  const coloured = useColoured(data);
  if (!data || !coloured) return <Waiting like="diff" error={data ? "" : error} again={again} />;
  if (!data.length)
    return (
      <Empty title="It changes nothing">
        Its branch has the same files as its base: everything in it was merged already, or taken back again.
      </Empty>
    );
  return (
    <div class="files">
      {data.map((f) => (
        <OneFile f={f} key={f.filename} />
      ))}
    </div>
  );
}

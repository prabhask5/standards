import type { Line } from "./colour";

// Colours are worked out beside the page, one piece after the other, so that scrolling never waits for them.

type Answer = (Line | null)[] | null;
interface Job {
  grammar: string;
  patch: string[];
  done: (lines: Answer) => void;
}

const PATIENCE = 8000; // milliseconds for one piece, its grammar's download included
const queue: Job[] = [];
let worker: Worker | undefined;
let now: Job | undefined;
let clock = 0;

function answer(lines: Answer) {
  clearTimeout(clock);
  now?.done(lines);
  now = undefined;
  next();
}

/** A piece that takes too long, or a worker that cannot run, leaves the piece as it is: plain. */
function giveUp() {
  worker?.terminate();
  worker = undefined;
  answer(null);
}

function next() {
  if (now || !(now = queue.pop())) return; // (the last asked for is what is on the screen)
  if (!worker) {
    worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    worker.onmessage = ({ data }: MessageEvent<Answer>) => answer(data);
    worker.onerror = giveUp;
  }
  worker.postMessage({ grammar: now.grammar, patch: now.patch });
  clock = window.setTimeout(giveUp, PATIENCE);
}

export function askColours(grammar: string, patch: string[]): Promise<Answer> {
  return new Promise((done) => {
    queue.push({ grammar, patch, done });
    next();
  });
}

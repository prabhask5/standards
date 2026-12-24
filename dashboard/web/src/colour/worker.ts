import type { LanguageFn } from "highlight.js";
import { colour } from "./colour";

// Each grammar is a file of its own, fetched when a change has a file of its kind. The largest few, of
// languages nobody here will meet, are left out.
const files = import.meta.glob<LanguageFn>(
  [
    "../../node_modules/highlight.js/es/languages/*.js",
    "!**/*.js.js",
    "!**/{mathematica,isbl,gml,1c,sqf,maxima,mel,stata,gauss,sas,gams,lsl,arcade,cos,axapta,livecodeserver}.js",
  ],
  { import: "default" },
);
const load = (grammar: string) => files[`../../node_modules/highlight.js/es/languages/${grammar}.js`]!();

self.onmessage = async ({ data }: MessageEvent<{ grammar: string; patch: string[] }>) => {
  self.postMessage(await colour(data.grammar, data.patch, load).catch(() => null));
};

import type { HLJSApi, LanguageFn } from "highlight.js";
import core from "highlight.js/lib/core";
import { ours } from "./grammars";
import { WITHIN } from "./languages";

/** A line as what stands in it: kind, text, kind, text. "" is a kind too: plain. */
export type Line = string[];
/** Fetches one grammar of highlight.js. */
export type Load = (grammar: string) => Promise<LanguageFn>;

// highlight.js tells forty things apart. A page with two grounds, for what came and what went, has room for six.
const KINDS: Record<string, string> = {
  word: "keyword built_in name selector-tag selector-pseudo",
  text: "string regexp char link code",
  value: "number literal symbol bullet formula variable",
  note: "comment quote doctag",
  name: "title section attr attribute property selector-id selector-class selector-attr function",
  type: "type class meta template-variable",
};
const kinds = new Map(Object.entries(KINDS).flatMap(([kind, words]) => words.split(" ").map((w) => [w, kind] as const)));

const ENTITIES: Record<string, string> = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#x27;": "'" };

/** highlight.js answers with HTML. This takes it apart again: nothing it says is ever put on the page as HTML. */
export function linesOf(html: string): Line[] {
  const lines: Line[] = [[]];
  const inside = [""];
  for (const [part] of html.matchAll(/<span class="[^"]*">|<\/span>|[^<]+/g)) {
    if (part === "</span>") inside.pop();
    else if (part[0] === "<") {
      const classes = part.slice(13, -2).split(" ");
      const own = classes[0]!.replace("hljs-", "");
      // (inside a comment, everything is comment)
      inside.push(
        inside.at(-1) === "note"
          ? "note"
          : classes.includes("class_")
            ? "type"
            : classes.includes("language_")
              ? "word"
              : (kinds.get(own) ?? ""),
      );
    } else
      part
        .replace(/&(amp|lt|gt|quot|#x27);/g, (e) => ENTITIES[e]!)
        .split("\n")
        .forEach((text, i) => {
          if (i) lines.push([]);
          const line = lines.at(-1)!;
          if (!text) return;
          if (line.length && line.at(-2) === inside.at(-1)) line[line.length - 1] += text;
          else line.push(inside.at(-1)!, text);
        });
  }
  return lines;
}

const BRACED = new Set(
  "c cpp csharp css dart glsl go gradle groovy hcl java javascript kotlin less objectivec pgsql php protobuf rust scala scss stylus swift thrift typescript".split(
    " ",
  ),
);
const MARKED = new Set(["html", "svelte", "vue"]);
const TAGGED = /^\s*(<[/!]?[a-zA-Z-]|\{[#:/@])/m;

/** A piece of a file may begin in the middle of something: a comment, a docstring, a script. What began it. */
export function begun(code: string, grammar: string): string {
  if (MARKED.has(grammar)) {
    const tag = ["script", "style"].find((t) => {
      const end = code.indexOf(`</${t}>`);
      return end >= 0 && !code.slice(0, end).includes(`<${t}`);
    });
    const comment = tag || !TAGGED.test(code) ? begun(code, "typescript") : "";
    return [tag && `<${tag}>`, comment].filter(Boolean).join("\n");
  }
  if (BRACED.has(grammar)) {
    const end = /^[^"'`]*?(^|\s|\*)\*\/\s*$/m.exec(code);
    if (/^\s*\*(\s|$)/.test(code) || (end && !code.slice(0, end.index + end[0].length).includes("/*"))) return "/*";
  }
  if (grammar === "python") {
    const lines = code.split("\n");
    const i = lines.findIndex((l) => l.includes('"""'));
    if (i < 0) return "";
    const before = lines[i]!.slice(0, lines[i]!.indexOf('"""'));
    const opens =
      /[=(,[{:]\s*[rbfuRBFU]*$|^\s*(return\s+)?[rbfuRBFU]+$/.test(before) ||
      (!before.trim() && (/"""\s*\S/.test(lines[i]!) || i === 0 || /:\s*$/.test(lines.slice(0, i).findLast((l) => l.trim()) ?? ":")));
    return opens ? "" : '"""';
  }
  return "";
}

const made = new Map<string, Promise<HLJSApi>>();
/** highlight.js with one grammar and those it needs. Each its own, because a script in Svelte is TypeScript. */
function reader(grammar: string, load: Load): Promise<HLJSApi> {
  let ready = made.get(grammar);
  if (!ready) {
    ready = (async () => {
      const hljs = core.newInstance();
      const all = [...new Set([...(MARKED.has(grammar) ? [] : [grammar]), ...(WITHIN[grammar] ?? [])])];
      const got = await Promise.all(all.map(async (g) => ours[g] ?? (await load(g))));
      all.forEach((g, i) => {
        hljs.registerLanguage(g, got[i]!);
        if (g === "typescript" && MARKED.has(grammar)) hljs.registerLanguage("javascript", got[i]!);
      });
      return hljs;
    })();
    ready.catch(() => made.delete(grammar));
    made.set(grammar, ready);
  }
  return ready;
}

function read(hljs: HLJSApi, grammar: string, code: string): Line[] {
  const start = begun(code, grammar);
  const whole = start ? `${start}\n${code}` : code;
  const { value } =
    MARKED.has(grammar) && !TAGGED.test(whole)
      ? hljs.highlightAuto(whole, ["javascript", "css"])
      : hljs.highlight(whole, { language: MARKED.has(grammar) ? "xml" : grammar, ignoreIllegals: true });
  return linesOf(value).slice(start ? start.split("\n").length : 0);
}

const LONGEST = 4000; // characters of a line. A longer one was written by a machine, for a machine

/** The lines of a piece of a patch, each with its colours, or null where there is nothing to colour. What
 *  went and what came are two files, and each is read as its own. */
export async function colour(grammar: string, patch: string[], load: Load): Promise<(Line | null)[]> {
  const none = patch.map(() => null);
  if (patch.some((l) => l.length > LONGEST)) return none;
  const hljs = await reader(grammar, load);
  const out: (Line | null)[] = none;
  const side = (skip: string, keep: (sign: string) => boolean) => {
    const at = patch.flatMap((l, i) => (l[0] === skip || l[0] === "@" || l[0] === "\\" ? [] : [i]));
    if (!at.some((i) => keep(patch[i]![0] ?? " "))) return;
    const lines = read(hljs, grammar, at.map((i) => patch[i]!.slice(1)).join("\n"));
    at.forEach((i, n) => {
      if (keep(patch[i]![0] ?? " ")) out[i] = lines[n] ?? null;
    });
  };
  side("+", (sign) => sign === "-");
  side("-", (sign) => sign !== "-");
  return out;
}

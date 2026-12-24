import type { HLJSApi, Language } from "highlight.js";

// Languages highlight.js has no grammar for: enough of each to tell its words from its values.

const within = (hljs: HLJSApi) => ({
  className: "string",
  variants: [hljs.QUOTE_STRING_MODE, { begin: "`", end: "`" }, { begin: /<<-?(\w+)$/, end: /^\s*\w+$/ }],
});

function caddyfile(hljs: HLJSApi): Language {
  return {
    name: "Caddyfile",
    contains: [
      hljs.COMMENT(/(^|\s)#/, /$/),
      within(hljs),
      { className: "variable", begin: /\{[\w.$%-][^\s{}]*\}/ },
      { className: "symbol", begin: /@[\w-]+/ },
      { className: "section", begin: /^[^\s#{}@"][^{}\n]*(?=\s\{\s*$)/ },
      { className: "keyword", begin: /^\s+[a-z_][\w-]*/ },
      { className: "number", begin: /\b\d+[a-z]*\b/ },
    ],
  };
}

function hcl(hljs: HLJSApi): Language {
  return {
    name: "HCL",
    keywords: { literal: "true false null", keyword: "for in if else endif endfor" },
    contains: [
      hljs.HASH_COMMENT_MODE,
      hljs.C_LINE_COMMENT_MODE,
      hljs.C_BLOCK_COMMENT_MODE,
      within(hljs),
      hljs.NUMBER_MODE,
      { className: "attr", begin: /^\s*[\w-]+(?=\s*=[^=])/ },
      { className: "keyword", begin: /^\s*[a-z_]\w*(?=(\s+("[^"]*"|\w+))*\s*\{)/ },
      { className: "title function_", begin: /\b\w+(?=\()/ },
    ],
  };
}

function zig(hljs: HLJSApi): Language {
  return {
    name: "Zig",
    keywords: {
      keyword:
        "addrspace align allowzero and anyframe anytype asm break callconv catch comptime const continue defer else enum errdefer error export extern fn for if inline linksection noalias noinline nosuspend opaque or orelse packed pub resume return struct suspend switch test threadlocal try union unreachable usingnamespace var volatile while",
      literal: "true false null undefined",
      type: "bool void noreturn type anyerror anyopaque comptime_int comptime_float usize isize f16 f32 f64 f80 f128",
    },
    contains: [
      hljs.C_LINE_COMMENT_MODE,
      { className: "string", variants: [hljs.QUOTE_STRING_MODE, hljs.APOS_STRING_MODE, { begin: /\\\\/, end: /$/ }] },
      { className: "built_in", begin: /@\w+/ },
      { className: "type", begin: /\b[iu]\d+\b/ },
      { className: "number", begin: /\b\d[\w.]*\b/ },
      { className: "title function_", begin: /\b[a-z]\w*(?=\()/ },
    ],
  };
}

export const ours: Record<string, (hljs: HLJSApi) => Language> = { caddyfile, hcl, zig };

// Which grammar of highlight.js reads which file. A file that is not here stays plain: wrong colours are
// worse than none.

const ENDINGS: Record<string, string> = {
  ada: "ada adb ads",
  asciidoc: "adoc asciidoc",
  applescript: "applescript scpt",
  arduino: "ino",
  autohotkey: "ahk",
  awk: "awk",
  bash: "sh bash zsh ksh csh fish cmd bats envrc bashrc zshrc profile bash_profile zprofile",
  basic: "bas",
  c: "c",
  caddyfile: "caddy",
  clojure: "clj cljs cljc edn",
  cmake: "cmake",
  coffeescript: "coffee",
  cpp: "cpp cc cxx c++ h hh hpp hxx h++ ipp ixx inl tpp idl cu cuh",
  crystal: "cr",
  csharp: "cs csx",
  css: "css",
  d: "d",
  dart: "dart",
  delphi: "pas dpr",
  diff: "diff patch",
  django: "njk jinja jinja2 j2 liquid",
  dockerfile: "dockerfile containerfile",
  dos: "bat",
  elixir: "ex exs heex",
  elm: "elm",
  erb: "erb",
  erlang: "erl hrl",
  fortran: "f f90 f95 f03",
  fsharp: "fs fsi fsx",
  gherkin: "feature",
  glsl: "glsl vert frag wgsl",
  go: "go",
  gradle: "gradle",
  graphql: "graphql gql",
  groovy: "groovy jenkinsfile",
  haml: "haml",
  handlebars: "hbs handlebars mustache",
  haskell: "hs lhs",
  hcl: "tf tfvars hcl",
  html: "html htm xhtml astro",
  http: "http rest",
  ini: "toml ini cfg cnf conf env properties service timer socket mount target network netdev container volume desktop repo editorconfig gitconfig gitmodules npmrc",
  java: "java",
  javascript: "js jsx mjs cjs",
  json: "json jsonc json5 jsonl ndjson geojson webmanifest map ast typed ipynb har",
  julia: "jl",
  kotlin: "kt kts",
  latex: "tex sty cls",
  less: "less",
  lisp: "lisp el cl",
  llvm: "ll",
  lua: "lua luau",
  makefile: "mk mak make justfile",
  markdown: "md mdx markdown mdc",
  matlab: "matlab",
  nginx: "nginx",
  nim: "nim nims",
  nix: "nix",
  objectivec: "m mm",
  ocaml: "ml mli",
  perl: "pl pm",
  pgsql: "sql pgsql psql ddl",
  php: "php phtml",
  powershell: "ps1 psm1 psd1",
  protobuf: "proto",
  puppet: "pp",
  python: "py pyi pyw pyx bzl star",
  qml: "qml",
  r: "r rmd",
  reasonml: "re rei",
  ruby: "rb rake gemspec podspec ru",
  rust: "rs",
  scala: "scala sbt sc",
  scheme: "scm ss rkt",
  scss: "scss sass",
  stylus: "styl",
  svelte: "svelte",
  swift: "swift",
  tcl: "tcl",
  thrift: "thrift",
  twig: "twig",
  typescript: "ts tsx mts cts",
  vbnet: "vb",
  verilog: "v sv svh",
  vhdl: "vhd vhdl",
  vim: "vim vimrc",
  vue: "vue",
  wasm: "wat wast",
  x86asm: "s asm",
  xml: "xml svg plist xsd xsl xslt rss atom csproj props targets storyboard xib entitlements pom",
  yaml: "yaml yml clang-format clang-tidy cff",
  zig: "zig zon",
};

const NAMES: Record<string, string> = {
  bash: "pre-push pre-commit commit-msg post-merge post-checkout pkgbuild",
  caddyfile: "caddyfile",
  cmake: "cmakelists.txt",
  dockerfile: "dockerfile containerfile",
  groovy: "jenkinsfile",
  ini: "cargo.lock poetry.lock uv.lock pipfile os-release",
  json: "composer.lock .prettierrc .babelrc .swcrc deno.lock bun.lock",
  makefile: "makefile gnumakefile justfile",
  nginx: "nginx.conf",
  python: "sconstruct snakefile tiltfile build.bazel workspace",
  ruby: "gemfile rakefile podfile fastfile appfile brewfile vagrantfile",
  yaml: "yarn.lock .clang-format .clang-tidy .clangd pubspec.lock",
};

const turned = (table: Record<string, string>) =>
  new Map(Object.entries(table).flatMap(([grammar, words]) => words.split(" ").map((w) => [w, grammar] as const)));
const byEnding = turned(ENDINGS);
const byName = turned(NAMES);

/** What a grammar hands parts of a file to. */
export const WITHIN: Record<string, string[]> = {
  django: ["xml", "css", "javascript"],
  dockerfile: ["bash"],
  erb: ["xml", "ruby"],
  haml: ["ruby"],
  handlebars: ["xml"],
  html: ["xml", "css", "javascript"],
  javascript: ["xml", "css", "graphql"],
  markdown: ["xml"],
  php: ["xml"],
  svelte: ["xml", "css", "typescript"],
  twig: ["xml"],
  typescript: ["xml", "css", "graphql"],
  vue: ["xml", "css", "typescript"],
};

/** The grammar for a file by its name, or by what is in it where the name does not say; "" for none. */
export function grammarOf(file: string, patch = ""): string {
  const name = file.slice(file.lastIndexOf("/") + 1).toLowerCase();
  // (what a template makes is what it is: .env.example, unit.service.tmpl)
  const bare = name.replace(/\.(example|sample|template|tmpl|tpl|in|dist|bak|orig|golden)$/, "");
  const known = byName.get(bare) ?? (/^(docker|container)file\./.test(bare) ? "dockerfile" : /^\.env\b/.test(bare) ? "ini" : undefined);
  if (known) return known;
  const ending = bare.slice(bare.lastIndexOf(".") + 1);
  // One ending, two families: blocks with braces and semicolons, or keys with values.
  if (ending === "conf" && /^[ +-].*[{;]\s*$/m.test(patch)) return "nginx";
  if (bare.includes(".") && byEnding.has(ending)) return byEnding.get(ending)!;
  const first = /^@@ [^\n]*\+1(?:,\d+)? @@[^\n]*\n(?:-[^\n]*\n)*[ +]#!([^\n]*)/.exec(patch)?.[1] ?? "";
  return /python/.test(first)
    ? "python"
    : /\b(ba|z|k|da|a)?sh\b/.test(first)
      ? "bash"
      : /\b(node|deno|bun)\b/.test(first)
        ? "javascript"
        : /ruby/.test(first)
          ? "ruby"
          : /perl/.test(first)
            ? "perl"
            : "";
}

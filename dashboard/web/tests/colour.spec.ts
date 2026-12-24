import { expect, test } from "@playwright/test";
import type { LanguageFn } from "highlight.js";
import { createRequire } from "node:module";
import { type Line, colour } from "../src/colour/colour";
import { grammarOf } from "../src/colour/languages";

// What colours a change, without a page.

const need = createRequire(import.meta.url);
const load = (grammar: string) => Promise.resolve(need(`highlight.js/lib/languages/${grammar}`) as LanguageFn);
/** What of a line has a colour: "kind text". */
const said = (line: Line | null) => (line ?? []).flatMap((kind, i, all) => (i % 2 || !kind ? [] : [`${kind} ${all[i + 1]!.trim()}`]));
const read = async (file: string, patch: string) => (await colour(grammarOf(file, patch), patch.split("\n"), load)).map(said);

const files: [file: string, line: string, has: string][] = [
  ["src/main.rs", "let x = 1;", "word let"],
  ["cmd/main.go", 'import "fmt"', "word import"],
  ["src/app.ts", "const x: number = 1;", "word const"],
  ["src/app.tsx", 'return <p class="x">hi</p>;', "word p"],
  ["build.mjs", "export default 1;", "word export"],
  ["ci/plan.py", "def plan(x):", "name plan"],
  ["engine/book.cpp", "return nullptr;", "word return"],
  ["engine/book.hpp", "#include <vector>", "type #"],
  ["idl/order.idl", "struct Order {", "word struct"],
  ["src/routes/+page.svelte", "  let shown: boolean = $state(false);", "word let"],
  ["src/routes/+page.svelte", '<a href="/x">', "word a"],
  ["db/001.sql", "create table if not exists t (id bigint);", "word create"],
  ["install.sh", 'if [ -n "$x" ]; then', "word if"],
  ["templates/pre-push", "exec true", "word exec"],
  ["Dockerfile", "FROM alpine:3", "word FROM"],
  ["deploy/toolchain.Dockerfile", "FROM alpine:3", "word FROM"],
  ["Caddyfile", '\trespond "ok" 200', "word respond"],
  ["nginx.conf", "    listen 80;", "name listen"],
  ["Cargo.toml", 'name = "atlas"', "name name"],
  [".env.example", "PORT=8080", "name PORT"],
  ["unit/atlas.service", "[Unit]", "name [Unit]"],
  [".github/workflows/ci.yml", "name: CI", "name name:"],
  ["package.json", '  "private": true', "word true"],
  ["style.css", "  color: red;", "name color"],
  ["index.html", '<p id="x">', "word p"],
  ["page.njk", "{% if x %}", "word if"],
  ["CMakeLists.txt", "add_library(x)", "word add_library"],
  ["README.md", "# Atlas", "name # Atlas"],
  ["App.swift", "struct App {", "word struct"],
  ["Main.java", "public class Main {", "word public"],
  ["Main.kt", "fun main() {", "word fun"],
  ["Main.cs", "public class Main {", "word public"],
  ["main.rb", "def x", "word def"],
  ["main.php", "function x() {", "word function"],
  ["main.tf", 'resource "a" "b" {', "word resource"],
  ["main.zig", "const x = 1;", "word const"],
  ["main.lua", "local x = 1", "word local"],
  ["main.dart", "final x = 1;", "word final"],
  ["main.ex", "defmodule X do", "word defmodule"],
  ["main.hs", "import Data.List", "word import"],
  ["schema.graphql", "type Query {", "word type"],
  ["order.proto", "message Order {", "word message"],
];
for (const [file, line, has] of files)
  test(`${file} is read as what it is: ${line.trim()}`, async () => {
    const [, first] = await read(file, `@@ -4,1 +4,1 @@\n+${line}`);
    expect(first).toContain(has);
  });

test("a file nobody knows stays plain, one that says what runs it does not", () => {
  expect(grammarOf("data.bin")).toBe("");
  expect(grammarOf("LICENSE")).toBe("");
  expect(grammarOf("tools/run", "@@ -0,0 +1,2 @@\n+#!/usr/bin/env python3\n+import sys")).toBe("python");
  expect(grammarOf("sshd.conf", "@@ -1 +1 @@\n+Port=22")).toBe("ini");
});

test("what went and what came are read apart, and nothing of the text is lost", async () => {
  const patch = ["@@ -1,3 +1,3 @@", ' let a = "x', '-  went";', '+  came";', " let b = 1 < 2 && c;", "\\ No newline at end of file"];
  const lines = await colour("rust", patch, load);
  expect(said(lines[2]!)).toEqual(['text went"']);
  expect(said(lines[3]!)).toEqual(['text came"']);
  expect(said(lines[4]!)).toContain("word let");
  expect(lines[4]!.filter((_, i) => i % 2).join("")).toBe("let b = 1 < 2 && c;");
  expect([lines[0], lines[5]]).toEqual([null, null]);
});

test("a piece that begins inside something is read so", async () => {
  expect(await read("a.rs", "@@ -9 +9 @@\n  * said of it\n  */\n fn go() {}")).toEqual([
    [],
    ["note * said of it"],
    ["note */"],
    expect.arrayContaining(["word fn"]),
  ]);
  expect((await read("a.py", '@@ -9 +9 @@\n for what it is.\n """\n return 1'))[3]).toContain("word return");
  expect((await read("a.py", '@@ -9 +9 @@\n def go():\n     """Goes."""\n     return 1'))[3]).toContain("word return");
  expect((await read("a.svelte", "@@ -9 +9 @@\n   const x = 1;\n </script>\n <p>for</p>"))[1]).toContain("word const");
  const svelte = await read("a.svelte", "@@ -9 +9 @@\n  * - Enter: if it runs\n  */\n   import x from 'y';");
  expect(svelte.slice(1)).toEqual([["note * - Enter: if it runs"], ["note */"], expect.arrayContaining(["word import"])]);
  expect(await read("a.ts", '@@ -9 +9 @@\n const all = "**/*.ts";')).toEqual([[], expect.arrayContaining(["word const"])]);
});

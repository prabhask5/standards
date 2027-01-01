import { readFileSync } from "node:fs";
import { defineConfig, type Plugin, transformWithOxc } from "vite";

/** Makes sw.js of sw/worker.ts, with the list of every file there is: what is in it is there with no signal. */
const worker = (): Plugin => ({
  name: "worker",
  async generateBundle(_, bundle) {
    // (what the page begins with, its type and its look, and the parts it fetches later; not a colourist for each language)
    const files: [string, string][] = [];
    for (const [file, it] of Object.entries(bundle)) {
      const from = it.type === "chunk" ? `${it.facadeModuleId ?? ""} ` : `${it.originalFileNames.join()} `;
      const ours = it.type === "chunk" || /\.(css|woff2)$/.test(file);
      if (file !== "index.html") files.push([file, /\/demo\/|\/demo-/.test(from + file) ? "demo" : ours ? "all" : "rare"]);
    }
    for (const file of ["first.js", "icons/tab-day.svg", "icons/tab-night.svg", "icons/any-192.png", "badge.png"])
      files.push([file, "all"]);
    const { code } = await transformWithOxc(readFileSync("sw/worker.ts", "utf8"), "worker.ts");
    this.emitFile({
      type: "asset",
      fileName: "sw.js",
      source: `const FILES = ${JSON.stringify(files.sort())};\n${code.replace(/^export \{\};?$/m, "")}`,
    });
  },
});

// Built into the program: `go build` embeds ../dist. `npm run dev` talks to a dashboard on :8080.
export default defineConfig({
  base: "./", // it is served under / and under /demo: the program writes which into index.html
  oxc: { jsx: { runtime: "automatic", importSource: "preact" } },
  build: { outDir: "../dist", emptyOutDir: true, target: "es2022" },
  plugins: [worker()],
  worker: { format: "es" }, // (its grammars come one by one)
  server: { proxy: { "/api": "http://localhost:8080", "/setup/github": "http://localhost:8080" } },
});

import { defineConfig } from "vite";

// Built into the program: `go build` embeds ../dist. `npm run dev` talks to a dashboard on :8080.
export default defineConfig({
  base: "./", // it is served under / and under /demo: the program writes which into index.html
  oxc: { jsx: { runtime: "automatic", importSource: "preact" } },
  build: { outDir: "../dist", emptyOutDir: true, target: "es2022" },
  worker: { format: "es" }, // (its grammars come one by one)
  server: { proxy: { "/api": "http://localhost:8080", "/auth": "http://localhost:8080", "/setup/github": "http://localhost:8080" } },
});

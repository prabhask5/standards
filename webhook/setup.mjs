#!/usr/bin/env node
// Sets up the standards webhook (README "Set up new repositories at once"):
//   1. logs you in to Cloudflare if you aren't, and deploys worker.js with wrangler,
//   2. has you register the GitHub App from the Worker's /setup page (one click on GitHub),
//   3. exchanges the code GitHub gives back for the App's id, key and webhook secret, and stores
//      them as the Worker's secrets (they are never shown or written to disk),
//   4. tells you where to install the App, on all repositories.
//
//   node webhook/setup.mjs --owner <your GitHub login>     (or --org <organization>)
//   node webhook/setup.mjs --owner <login> --url <worker URL>   skip the deploy
//
// Needs Node 20+ and a Cloudflare account (the free plan is enough).
import { execFileSync, spawnSync } from "node:child_process";
import { createPrivateKey } from "node:crypto";
import { dirname } from "node:path";
import { createInterface } from "node:readline/promises";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const args = Object.fromEntries(
  process.argv.slice(2).reduce((pairs, a, i, all) => (a.startsWith("--") ? [...pairs, [a.slice(2), all[i + 1]]] : pairs), []),
);
if (!args.owner && !args.org) {
  console.error("usage: node webhook/setup.mjs --owner <your GitHub login> | --org <organization> [--url <worker URL>]");
  process.exit(2);
}
// An installed wrangler if there is one, otherwise npx (which downloads it into npm's cache).
const installed = spawnSync("wrangler", ["--version"], { stdio: "ignore" }).status === 0;
const [cmd, wrangler] = installed ? ["wrangler", (...a) => a] : ["npx", (...a) => ["--yes", "wrangler@4", ...a]];
const NPM_HINT = `If npm failed (for example "ECOMPROMISED: Lock compromised"), its cache is in a bad state:
  rm -rf ~/.npm/_npx && npm cache clean --force
or install wrangler once, which this script then uses:
  npm install -g wrangler@4`;

let url = args.url;
if (!url) {
  // Log in first, in this terminal: the deploy below captures wrangler's output (to find the
  // Worker's URL), and wrangler refuses to open a login from a command whose output is captured.
  const who = spawnSync(cmd, wrangler("whoami"), { cwd: here, encoding: "utf8", stdio: ["inherit", "pipe", "inherit"] });
  if (who.status !== 0) {
    console.error(`\nwrangler did not run (the error is above).\n${NPM_HINT}`);
    process.exit(1);
  }
  if (/not authenticated/i.test(who.stdout)) {
    console.log("Log in to Cloudflare in the browser window that opens…");
    if (spawnSync(cmd, wrangler("login"), { cwd: here, stdio: "inherit" }).status !== 0) {
      console.error("Logging in to Cloudflare failed. Run `npx wrangler login` yourself, then this script again.");
      process.exit(1);
    }
  }
  console.log("Deploying the Worker…");
  let out;
  try {
    out = execFileSync(cmd, wrangler("deploy"), { cwd: here, encoding: "utf8", stdio: ["inherit", "pipe", "inherit"] });
  } catch {
    console.error(`\nDeploying the Worker failed (the error is above).
If wrangler asks which account to use, set CLOUDFLARE_ACCOUNT_ID (\`npx wrangler whoami\` lists them).
${NPM_HINT}
Then run this script again.`);
    process.exit(1);
  }
  process.stdout.write(out);
  url = out.match(/https:\/\/[^\s]+\.workers\.dev/)?.[0];
  if (!url) {
    console.error("Could not find the Worker's URL in wrangler's output: run again with --url <it>.");
    process.exit(1);
  }
}
url = url.replace(/\/+$/, "");
const query = args.org ? `org=${encodeURIComponent(args.org)}` : `owner=${encodeURIComponent(args.owner)}`;

console.log(`\nOpen ${url}/setup?${query}\nand press "Create the App on GitHub", then confirm on GitHub.`);
const rl = createInterface({ input: process.stdin, output: process.stdout });
const code = (await rl.question("\nThe code the page shows afterwards: ")).trim();
rl.close();

const res = await fetch(`https://api.github.com/app-manifests/${encodeURIComponent(code)}/conversions`, {
  method: "POST",
  headers: { accept: "application/vnd.github+json", "user-agent": "standards-webhook-setup" },
});
if (res.status !== 201) {
  console.error(`GitHub refused the code (${res.status}): ${await res.text()}\nCodes expire after an hour; open /setup again.`);
  process.exit(1);
}
const app = await res.json();
// GitHub hands out PKCS#1; Web Crypto in the Worker reads PKCS#8.
const key = createPrivateKey(app.pem).export({ type: "pkcs8", format: "pem" });

for (const [name, value] of [["APP_ID", String(app.id)], ["APP_PRIVATE_KEY", key], ["WEBHOOK_SECRET", app.webhook_secret]]) {
  const r = spawnSync(cmd, wrangler("secret", "put", name), { cwd: here, input: value, stdio: ["pipe", "inherit", "inherit"] });
  if (r.status !== 0) {
    console.error(`Storing ${name} failed. Run \`npx wrangler secret put ${name}\` in webhook/ yourself.\n${NPM_HINT}`);
    process.exit(1);
  }
}

const install = args.org
  ? `https://github.com/organizations/${args.org}/settings/apps/${app.slug}/installations`
  : `https://github.com/apps/${app.slug}/installations/new`;
console.log(`
The App ${app.slug} is registered and the Worker has its secrets.
Last step: install it on ALL repositories (so it hears about new ones):
  ${install}
Then create a repository: the Reconcile workflow starts within seconds.`);

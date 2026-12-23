#!/usr/bin/env node
// Sets up the standards webhook in one command, from a clone of your standards repository
// (README "Set up new repositories at once"):
//
//   node webhook/setup.mjs
//
//   1. Logs you in to Cloudflare if you aren't, and deploys the Worker (worker.js).
//      The Worker also runs the reconciler's sweep (every six hours) and the nightly CI runs on Cloudflare's cron,
//      which keeps time where GitHub's scheduled workflows don't.
//   2. Opens your browser to create the GitHub App with everything it needs: the Repository and
//      Push events, and permission to run workflows and read files. GitHub sends the browser back
//      to this script, which stores the App's id, key and webhook secret as the Worker's secrets
//      (never shown, never written to disk), then sends you on to install the App. It waits until
//      you have, and checks that the App sees all repositories. A Worker whose App has everything
//      keeps it; one whose App lacks something (made by an older version of this script) gets a
//      new App, and you are told which old one to delete.
//   3. Keeps the Worker deployed: opens Cloudflare's token page with the permission filled in,
//      checks the token you paste, and stores it with your account id as secrets of this
//      repository (with gh). From then on CI deploys the Worker on every merge (webhook-deploy).
//
// Options: --new-app registers a new App even if the Worker's has everything; --no-auto-deploy skips
// step 3. Needs Node 20+, git and a Cloudflare account (the free plan is enough); gh for step 3
// (without it, the script says what to set by hand).
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createPrivateKey, createSign, randomBytes } from "node:crypto";
import { createServer } from "node:http";
import { dirname } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
// Overridable for the tests, which stand in for GitHub, Cloudflare and the Worker (STANDARDS_STATUS_URL).
const GITHUB_API = process.env.STANDARDS_GITHUB_API || "https://api.github.com";
const GITHUB_WEB = process.env.STANDARDS_GITHUB_WEB || "https://github.com";
const CLOUDFLARE_API = process.env.STANDARDS_CLOUDFLARE_API || "https://api.cloudflare.com/client/v4";

// owner/repository of a GitHub remote URL (https or ssh).
export function parseRemote(url) {
  const m = /github\.com[:/]([^/]+)\/([^/\s]+?)(?:\.git)?\/?$/.exec(url.trim());
  return m ? { owner: m[1], repo: m[2] } : null;
}

// Cloudflare account ids (32 hex digits) in `wrangler whoami` output, in order, without repeats.
export function accountIds(text) {
  return [...new Set(text.match(/\b[0-9a-f]{32}\b/g) ?? [])];
}

// The manifest GitHub creates the App from: the Repository events (a repository is created) and
// Push events (its default branch changed), permission to run workflows, and to read files (push
// events require it, and the nightly schedule reads each tests/ci.toml with it). worker.js NEEDS
// is the same list. Installed on all repositories, the App hears about new ones. App names are
// unique across GitHub: where this one is taken, GitHub's page says so and lets you change it.
export function manifest({ owner, workerUrl, redirectUrl }) {
  return {
    name: "Standards Reconciler",
    url: `${GITHUB_WEB}/${owner}`,
    hook_attributes: { url: `${workerUrl}/`, active: true },
    redirect_url: redirectUrl,
    public: false,
    default_permissions: { actions: "write", contents: "read", metadata: "read" },
    default_events: ["repository", "push"],
  };
}

// Cloudflare's page for a new API token, with the permissions to deploy a Worker filled in.
export function tokenPage(name) {
  const keys = encodeURIComponent(JSON.stringify([
    { key: "workers_scripts", type: "edit" },
    { key: "account_settings", type: "read" },
  ]));
  return `https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys=${keys}&accountId=*&zoneId=all&name=${encodeURIComponent(name)}`;
}

// The App's JWT (RS256), to ask GitHub about its installations.
export function appJwt(appId, pem, now = Math.floor(Date.now() / 1000)) {
  const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const unsigned = `${b64({ alg: "RS256", typ: "JWT" })}.${b64({ iat: now - 60, exp: now + 540, iss: String(appId) })}`;
  return `${unsigned}.${createSign("RSA-SHA256").update(unsigned).sign(pem).toString("base64url")}`;
}

const NPM_HINT = `If npm failed (for example "ECOMPROMISED: Lock compromised"), its cache is in a bad state:
  rm -rf ~/.npm/_npx && npm cache clean --force
or install wrangler once, which this script then uses:
  npm install -g wrangler@4`;

function fail(message) {
  console.error(`\n${message}`);
  process.exit(1);
}

function ask(question, { hidden = false } = {}) {
  const tty = Boolean(process.stdin.isTTY);
  return new Promise((resolve) => {
    const rl = createInterface({ input: process.stdin, output: process.stdout, terminal: tty });
    if (hidden && tty) rl._writeToOutput = (s) => { if (s.includes(question)) process.stdout.write(s); };
    rl.question(question, (answer) => {
      rl.close();
      if (hidden && tty) process.stdout.write("\n");
      resolve(answer.trim());
    });
  });
}

function openBrowser(url) {
  const [cmd, args] = process.env.BROWSER ? [process.env.BROWSER, [url]]
    : process.platform === "darwin" ? ["open", [url]]
    : process.platform === "win32" ? ["cmd", ["/c", "start", "", url]]
    : ["xdg-open", [url]];
  try {
    spawn(cmd, args, { stdio: "ignore", detached: true }).on("error", () => {}).unref();
  } catch {
    // The URL is printed too.
  }
}

async function github(path, init = {}) {
  const res = await fetch(`${GITHUB_API}${path}`, {
    ...init,
    headers: { accept: "application/vnd.github+json", "user-agent": "standards-webhook-setup", ...init.headers },
  });
  return { status: res.status, body: await res.json().catch(() => null) };
}

async function main() {
  const flags = new Set(process.argv.slice(2));

  // Which repository and account: this clone's origin.
  let remote = null;
  try {
    remote = parseRemote(execFileSync("git", ["-C", here, "remote", "get-url", "origin"], { encoding: "utf8" }));
  } catch {
    // Not a clone: said below.
  }
  if (!remote) fail("Run this in a clone of your standards repository (its origin must be on GitHub).");
  const { owner, repo } = remote;
  const isOrg = (await github(`/users/${owner}`)).body?.type === "Organization";
  console.log(`Setting up the webhook for ${owner}/${repo}.`);

  // An installed wrangler if there is one, otherwise npx (which downloads it into npm's cache).
  const installed = spawnSync("wrangler", ["--version"], { stdio: "ignore" }).status === 0;
  const [cmd, prefix] = installed ? ["wrangler", []] : ["npx", ["--yes", "wrangler@4"]];
  const env = { ...process.env };
  const wrangler = (args, opts = {}) => spawnSync(cmd, [...prefix, ...args], { cwd: here, env, encoding: "utf8", ...opts });

  // 1. Cloudflare. Log in first, in this terminal: the deploy below captures wrangler's output,
  // and wrangler refuses to open a login from a command whose output is captured.
  let who = wrangler(["whoami"], { stdio: ["ignore", "pipe", "inherit"] });
  if (who.status !== 0) fail(`wrangler did not run (the error is above).\n${NPM_HINT}`);
  if (/not authenticated/i.test(who.stdout)) {
    console.log("Log in to Cloudflare in the browser window that opens…");
    if (wrangler(["login"], { stdio: "inherit" }).status !== 0) fail("Logging in to Cloudflare failed. Run `npx wrangler login`, then this script again.");
    who = wrangler(["whoami"], { stdio: ["ignore", "pipe", "inherit"] });
  }
  let accountId = env.CLOUDFLARE_ACCOUNT_ID;
  if (!accountId) {
    const ids = accountIds(who.stdout ?? "");
    if (ids.length === 0) fail("wrangler shows no Cloudflare account. Set CLOUDFLARE_ACCOUNT_ID and run this again.");
    accountId = ids[0];
    if (ids.length > 1) {
      process.stdout.write(who.stdout);
      accountId = await ask(`Which account (${ids.join(" or ")})? `);
      if (!ids.includes(accountId)) fail("That is not one of the accounts listed.");
    }
  }
  env.CLOUDFLARE_ACCOUNT_ID = accountId;

  console.log("Deploying the Worker…");
  const deploy = wrangler(["deploy", "--var", `OWNER:${owner}`, "--var", `STANDARDS_REPO:${repo}`], { stdio: ["ignore", "pipe", "inherit"] });
  if (deploy.status !== 0) fail(`Deploying the Worker failed (the error is above).\n${NPM_HINT}`);
  const workerUrl = deploy.stdout.match(/https:\/\/[^\s]+\.workers\.dev/)?.[0]?.replace(/\/+$/, "");
  if (!workerUrl) fail(`Could not find the Worker's URL in wrangler's output:\n${deploy.stdout}`);
  console.log(`The Worker is at ${workerUrl}`);

  // 2. The GitHub App, unless the Worker's has everything it needs (the Worker checks with GitHub).
  const status = await fetch(process.env.STANDARDS_STATUS_URL || `${workerUrl}/`).then((r) => r.text(), () => "");
  const old = /the App (\S+) lacks (.+)/.exec(status);
  if (/: ready/.test(status) && !flags.has("--new-app")) {
    console.log(`The Worker's GitHub App has everything it needs (--new-app registers another). ${status.trim()}`);
  } else {
    if (old) {
      console.log(`The Worker's App ${old[1]} lacks ${old[2].trim()}, and GitHub lets no script add those to an existing App,
so this makes a new one with everything. Afterwards delete the old one:
  ${GITHUB_WEB}/${isOrg ? `organizations/${owner}/` : ""}settings/apps/${old[1]}/advanced`);
    }
    const app = await registerApp({ owner, isOrg, workerUrl, wrangler });
    await waitForInstallation(app);
  }

  // 3. Deploys from CI.
  if (!flags.has("--no-auto-deploy")) await autoDeploy({ owner, repo, accountId });

  console.log(`\nDone. Creating a repository, or pushing to the main branch of one, now runs Reconcile for it
within seconds (Actions → Reconcile in ${owner}/${repo}). The Worker also runs Reconcile every six hours (:17)
and the nightly CI runs (07:23 UTC) of every repository that has nightly stages.`);
}

// Serves the page that posts the manifest to GitHub, and receives GitHub's redirect with the code,
// so nothing is copied by hand. Listens on 127.0.0.1 only, and checks a random state.
async function registerApp({ owner, isOrg, workerUrl, wrangler }) {
  const state = randomBytes(16).toString("hex");
  let settle;
  const done = new Promise((resolve, reject) => (settle = { resolve, reject }));
  const server = createServer(async (req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    const base = `http://127.0.0.1:${server.address().port}`;
    if (url.pathname === "/") {
      const action = `${GITHUB_WEB}/${isOrg ? `organizations/${owner}/` : ""}settings/apps/new?state=${state}`;
      const json = JSON.stringify(manifest({ owner, workerUrl, redirectUrl: `${base}/done` }))
        .replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
      res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      res.end(`<!doctype html><meta charset="utf-8"><title>Create the Standards Reconciler App</title>
<body style="font:16px/1.5 system-ui;max-width:40em;margin:3em auto;padding:0 1em">
<h1>Create the GitHub App</h1><p>Taking you to GitHub…</p>
<form id="f" action="${action}" method="post"><input type="hidden" name="manifest" value="${json}">
<button>Continue to GitHub</button></form><script>document.getElementById("f").submit()</script></body>`);
      return;
    }
    if (url.pathname === "/done") {
      const code = url.searchParams.get("code");
      if (url.searchParams.get("state") !== state || !code || !/^[\w-]+$/.test(code)) {
        res.writeHead(400, { "content-type": "text/plain" });
        res.end("This is not GitHub's answer to the request this script made.\n");
        return;
      }
      try {
        const conv = await github(`/app-manifests/${encodeURIComponent(code)}/conversions`, { method: "POST" });
        if (conv.status !== 201) throw new Error(`GitHub refused the code (${conv.status}): ${JSON.stringify(conv.body)}`);
        const app = conv.body;
        // GitHub hands out PKCS#1; Web Crypto in the Worker reads PKCS#8.
        const key = createPrivateKey(app.pem).export({ type: "pkcs8", format: "pem" });
        for (const [name, value] of [["APP_ID", String(app.id)], ["APP_PRIVATE_KEY", key], ["WEBHOOK_SECRET", app.webhook_secret]]) {
          if (wrangler(["secret", "put", name], { input: value, stdio: ["pipe", "inherit", "inherit"] }).status !== 0) {
            throw new Error(`Storing ${name} in the Worker failed (the error is above). ${NPM_HINT}`);
          }
        }
        const install = `${GITHUB_WEB}/apps/${app.slug}/installations/new`;
        res.writeHead(302, { location: install });
        res.end();
        console.log(`The App ${app.slug} is registered and the Worker has its secrets.
Install it on ALL repositories, so it hears about new ones (the browser is there now):
  ${install}`);
        settle.resolve(app);
      } catch (e) {
        res.writeHead(500, { "content-type": "text/plain" });
        res.end(`${e.message}\n`);
        settle.reject(e);
      }
      return;
    }
    res.writeHead(404);
    res.end();
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const start = `http://127.0.0.1:${server.address().port}/`;
  console.log(`\nCreating the GitHub App: confirm it on GitHub in the browser window that opens.\n(If none opens, go to ${start})\nIf GitHub says the name is taken, change it there.`);
  openBrowser(start);
  try {
    return await done;
  } catch (e) {
    return fail(e.message);
  } finally {
    server.close();
  }
}

// Waits until the App is installed (its installation event reconciles every repository), and
// checks that it sees all repositories.
async function waitForInstallation(app) {
  const limit = Number(process.env.STANDARDS_INSTALL_WAIT_SECONDS || 900);
  const pause = Number(process.env.STANDARDS_POLL_MS || 5000);
  const started = Date.now();
  process.stdout.write("Waiting for you to install it…");
  while ((Date.now() - started) / 1000 < limit) {
    const got = await github("/app/installations", { headers: { authorization: `Bearer ${appJwt(app.id, app.pem)}` } });
    const inst = got.status === 200 && Array.isArray(got.body) ? got.body[0] : undefined;
    if (inst) {
      console.log(" installed.");
      if (inst.repository_selection !== "all") {
        console.log(`It sees only the repositories you picked, so it won't hear about new ones: choose
"All repositories" at ${inst.html_url}`);
      }
      return;
    }
    process.stdout.write(".");
    await new Promise((r) => setTimeout(r, pause));
  }
  console.log(`\nNot installed yet. Install it at ${GITHUB_WEB}/apps/${app.slug}/installations/new`);
}

async function autoDeploy({ owner, repo, accountId }) {
  const page = tokenPage(`${repo} webhook deploys`);
  console.log(`\nSo that CI deploys the Worker on every merge, create a Cloudflare API token on the page that opens:
the permission is filled in, so "Continue to summary", then "Create Token".
(If none opens, go to ${page})`);
  openBrowser(page);
  const token = await ask("Paste the token here (it is not shown): ", { hidden: true });
  if (!token) {
    console.log("No token: CI won't deploy the Worker. Run this again to add one (it keeps the App).");
    return;
  }
  const check = await fetch(`${CLOUDFLARE_API}/user/tokens/verify`, { headers: { authorization: `Bearer ${token}` } })
    .then((r) => r.json(), () => null).catch(() => null);
  if (!check?.success || check.result?.status !== "active") fail("Cloudflare does not accept that token. Run this script again.");
  if (spawnSync("gh", ["auth", "status"], { stdio: "ignore" }).status !== 0) {
    console.log(`\ngh is not installed or not logged in. Add these secrets to ${owner}/${repo} yourself
(${GITHUB_WEB}/${owner}/${repo}/settings/secrets/actions):
  CLOUDFLARE_API_TOKEN   the token you just created
  CLOUDFLARE_ACCOUNT_ID  ${accountId}`);
    return;
  }
  for (const [name, value] of [["CLOUDFLARE_API_TOKEN", token], ["CLOUDFLARE_ACCOUNT_ID", accountId]]) {
    if (spawnSync("gh", ["secret", "set", name, "-R", `${owner}/${repo}`], { input: value, stdio: ["pipe", "ignore", "inherit"] }).status !== 0) {
      fail(`Storing ${name} in ${owner}/${repo} failed (the error is above).`);
    }
  }
  console.log(`CI now deploys the Worker on every merge to main (Deployments → webhook in ${owner}/${repo}).`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();

// webhook/setup.mjs, run for real against stand-ins: a fake GitHub and Cloudflare API (an HTTP
// server here), and fake wrangler, gh and browser programs on PATH that record what they were
// given. Run: node --test tests/webhook-setup.test.mjs
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { generateKeyPairSync, verify as rsaVerify } from "node:crypto";
import { chmodSync, cpSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { accountIds, appJwt, manifest, parseRemote, tokenPage } from "../webhook/setup.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const ACCOUNT = "0123456789abcdef0123456789abcdef";

describe("helpers", () => {
  it("reads owner and repository from https and ssh remotes", () => {
    assert.deepEqual(parseRemote("https://github.com/someone/my-standards.git\n"), { owner: "someone", repo: "my-standards" });
    assert.deepEqual(parseRemote("git@github.com:someone/my-standards.git"), { owner: "someone", repo: "my-standards" });
    assert.deepEqual(parseRemote("https://github.com/someone/standards"), { owner: "someone", repo: "standards" });
    assert.equal(parseRemote("https://gitlab.com/someone/x.git"), null);
  });

  it("finds the Cloudflare accounts in wrangler whoami", () => {
    const out = `│ Account Name │ Account ID │\n│ Mine │ ${ACCOUNT} │\n│ Work │ ${"f".repeat(32)} │\n${ACCOUNT}`;
    assert.deepEqual(accountIds(out), [ACCOUNT, "f".repeat(32)]);
    assert.deepEqual(accountIds("You are not authenticated."), []);
  });

  it("the manifest gives the App everything it needs, and no more", () => {
    const m = manifest({ owner: "someone", workerUrl: "https://hook.example.com", redirectUrl: "http://127.0.0.1:1/done" });
    assert.equal(m.name, "Standards Reconciler");
    assert.deepEqual(m.default_events, ["repository", "push"]);
    assert.deepEqual(m.default_permissions, { actions: "write", contents: "read", metadata: "read" });
    assert.deepEqual(m.hook_attributes, { url: "https://hook.example.com/", active: true });
    assert.equal(m.redirect_url, "http://127.0.0.1:1/done");
    assert.equal(m.public, false);
  });

  it("the token page has the permission to deploy Workers filled in", () => {
    const url = new URL(tokenPage("standards webhook deploys"));
    assert.equal(url.origin + url.pathname, "https://dash.cloudflare.com/profile/api-tokens");
    assert.deepEqual(JSON.parse(url.searchParams.get("permissionGroupKeys")),
      [{ key: "workers_scripts", type: "edit" }, { key: "account_settings", type: "read" }]);
    assert.equal(url.searchParams.get("name"), "standards webhook deploys");
  });
});

describe("one run, end to end", () => {
  const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const PKCS1 = privateKey.export({ type: "pkcs1", format: "pem" });
  let api, base, dir, log, installationPolls, jwtOk, conversions;
  let workerStatus = "";

  before(async () => {
    installationPolls = 0;
    conversions = 0;
    jwtOk = true;
    api = createServer((req, res) => {
      const send = (status, body) => { res.writeHead(status, { "content-type": "application/json" }); res.end(JSON.stringify(body)); };
      if (req.url === "/users/someone") return send(200, { login: "someone", type: "User" });
      if (req.url === "/worker-status") { res.writeHead(200); return res.end(workerStatus); }
      if (req.method === "POST" && req.url === "/app-manifests/FAKE-code/conversions") {
        conversions++;
        return send(201, { id: 7, slug: "standards-reconciler", pem: PKCS1, webhook_secret: "FAKE-whsec" });
      }
      if (req.url === "/app/installations") {
        const [h, c, s] = (req.headers.authorization ?? "").replace("Bearer ", "").split(".");
        jwtOk &&= JSON.parse(Buffer.from(c, "base64url")).iss === "7" &&
          rsaVerify("sha256", Buffer.from(`${h}.${c}`), publicKey, Buffer.from(s, "base64url"));
        installationPolls++;
        return send(200, installationPolls < 2 ? [] : [{ id: 1, repository_selection: "all", html_url: "https://github.example.com/i/1" }]);
      }
      if (req.url === "/user/tokens/verify") {
        const ok = req.headers.authorization === "Bearer FAKE-cf-token";
        return send(200, { success: ok, result: ok ? { status: "active" } : null });
      }
      send(404, {});
    });
    await new Promise((r) => api.listen(0, "127.0.0.1", r));
    base = `http://127.0.0.1:${api.address().port}`;

    // A clone of a standards repository called my-standards, owned by "someone".
    dir = mkdtempSync(join(tmpdir(), "webhook-setup-"));
    cpSync(join(ROOT, "webhook"), join(dir, "webhook"), { recursive: true });
    await run("git", ["init", "-q", dir]);
    await run("git", ["-C", dir, "remote", "add", "origin", "https://github.com/someone/my-standards.git"]);

    log = join(dir, "calls.jsonl");
    const bin = join(dir, "bin");
    const record = `const fs = require("fs"); const input = process.argv.includes("secret") ? fs.readFileSync(0, "utf8") : "";
fs.appendFileSync(process.env.FAKE_LOG, JSON.stringify({ prog: PROG, args: process.argv.slice(2), input, account: process.env.CLOUDFLARE_ACCOUNT_ID }) + "\\n");`;
    mkdirSync(bin);
    const fake = (name, body) => {
      writeFileSync(join(bin, name), `#!/usr/bin/env node\nconst PROG = ${JSON.stringify(name)};\n${body}\n`);
      chmodSync(join(bin, name), 0o755);
    };
    fake("wrangler", `const a = process.argv.slice(2);
if (a[0] === "--version") process.exit(0);
${record}
if (a[0] === "whoami") console.log("You are logged in.\\n| Account | ${ACCOUNT} |");
if (a[0] === "deploy") console.log("Uploaded standards-webhook\\n  https://standards-webhook.someone.workers.dev");`);
    fake("gh", `const a = process.argv.slice(2);
if (a[0] === "auth") process.exit(0);
${record}`);
    // The browser: the App page is followed the way a person confirming on GitHub would end up,
    // with GitHub's redirect back to the script; the token page is only noted.
    fake("browser", `const url = process.argv[2];
const fs = require("fs");
(async () => {
  if (!url.startsWith("http://127.0.0.1")) { fs.appendFileSync(process.env.FAKE_LOG, JSON.stringify({ prog: "browser", url }) + "\\n"); return; }
  const page = await (await fetch(url)).text();
  const action = page.match(/action="([^"]+)"/)[1];
  const json = page.match(/name="manifest" value="([^"]+)"/)[1].replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&amp;/g, "&");
  const state = new URL(action).searchParams.get("state");
  const m = JSON.parse(json);
  const wrong = await fetch(m.redirect_url + "?code=FAKE-code&state=forged");
  const done = await fetch(m.redirect_url + "?code=FAKE-code&state=" + state, { redirect: "manual" });
  fs.appendFileSync(process.env.FAKE_LOG, JSON.stringify({ prog: "browser", url, action, manifest: m, forged: wrong.status, status: done.status, location: done.headers.get("location") }) + "\\n");
})();`);
  });

  after(() => api.close());

  function run(cmd, args, opts = {}) {
    return new Promise((resolve) => {
      const p = spawn(cmd, args, { ...opts });
      let out = "";
      p.stdout?.on("data", (d) => (out += d));
      p.stderr?.on("data", (d) => (out += d));
      if (opts.input !== undefined) { p.stdin.write(opts.input); p.stdin.end(); }
      p.on("close", (code) => resolve({ code, out }));
    });
  }

  const environment = () => {
    const env = {
      ...process.env,
      PATH: `${join(dir, "bin")}:${process.env.PATH}`,
      BROWSER: join(dir, "bin", "browser"),
      FAKE_LOG: log,
      STANDARDS_GITHUB_API: base,
      STANDARDS_GITHUB_WEB: "https://github.example.com",
      STANDARDS_CLOUDFLARE_API: base,
      STANDARDS_STATUS_URL: `${base}/worker-status`,
      STANDARDS_POLL_MS: "50",
      STANDARDS_INSTALL_WAIT_SECONDS: "20",
    };
    delete env.CLOUDFLARE_ACCOUNT_ID;
    return env;
  };

  it("replaces an App that lacks something: deploys, creates and installs the new one, stores the deploy token, with nothing typed but the token", async () => {
    workerStatus = "standards webhook: the App old-standards lacks the push event, contents: read\n";
    const env = environment();
    const { code, out } = await run("node", [join(dir, "webhook", "setup.mjs")], { env, input: "FAKE-cf-token\n", stdio: ["pipe", "pipe", "pipe"] });
    assert.equal(code, 0, out);
    assert.match(out, /old-standards lacks the push event, contents: read/);
    assert.match(out, /delete the old one:\n  https:\/\/github\.example\.com\/settings\/apps\/old-standards\/advanced/);
    assert.match(out, /Setting up the webhook for someone\/my-standards/);
    assert.match(out, /installed\./);
    assert.match(out, /Done\./);

    const calls = readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l));
    const wrangler = calls.filter((c) => c.prog === "wrangler");
    const deploy = wrangler.find((c) => c.args[0] === "deploy");
    assert.deepEqual(deploy.args, ["deploy", "--var", "OWNER:someone", "--var", "STANDARDS_REPO:my-standards"]);
    assert.equal(deploy.account, ACCOUNT);

    const secrets = Object.fromEntries(wrangler.filter((c) => c.args[0] === "secret").map((c) => [c.args[2], c.input]));
    assert.equal(secrets.APP_ID, "7");
    assert.equal(secrets.WEBHOOK_SECRET, "FAKE-whsec");
    assert.match(secrets.APP_PRIVATE_KEY, /^-----BEGIN PRIVATE KEY-----/); // PKCS#8, for Web Crypto

    const app = calls.find((c) => c.prog === "browser" && c.manifest);
    assert.match(app.action, /^https:\/\/github\.example\.com\/settings\/apps\/new\?state=[0-9a-f]{32}$/);
    assert.deepEqual(app.manifest.default_events, ["repository", "push"]);
    assert.equal(app.manifest.hook_attributes.url, "https://standards-webhook.someone.workers.dev/");
    assert.equal(app.forged, 400, "a redirect with another state is refused");
    assert.equal(app.status, 302);
    assert.equal(app.location, "https://github.example.com/apps/standards-reconciler/installations/new");

    assert.ok(installationPolls >= 2);
    assert.ok(jwtOk, "the installations were asked for with the App's own JWT");
    assert.ok(calls.some((c) => c.prog === "browser" && c.url?.startsWith("https://dash.cloudflare.com/profile/api-tokens?")));

    const gh = Object.fromEntries(calls.filter((c) => c.prog === "gh").map((c) => [c.args[2], { repo: c.args[4], value: c.input }]));
    assert.deepEqual(gh.CLOUDFLARE_API_TOKEN, { repo: "someone/my-standards", value: "FAKE-cf-token" });
    assert.deepEqual(gh.CLOUDFLARE_ACCOUNT_ID, { repo: "someone/my-standards", value: ACCOUNT });
  });

  it("keeps an App that has everything: deploys again and adds nothing", async () => {
    workerStatus = "standards webhook: ready (App standards-reconciler)\n";
    const before = conversions;
    writeFileSync(log, "");
    const { code, out } = await run("node", [join(dir, "webhook", "setup.mjs"), "--no-auto-deploy"], { env: environment(), stdio: ["pipe", "pipe", "pipe"] });
    assert.equal(code, 0, out);
    assert.match(out, /has everything it needs/);
    assert.equal(conversions, before, "no new App");
    const calls = readFileSync(log, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l));
    assert.ok(calls.some((c) => c.prog === "wrangler" && c.args[0] === "deploy"));
    assert.ok(!calls.some((c) => c.prog === "browser" || c.prog === "gh"));
  });

  it("the JWT it asks with is the App's", () => {
    const [h, c, s] = appJwt("7", PKCS1, 1_800_000_000).split(".");
    assert.deepEqual(JSON.parse(Buffer.from(c, "base64url")), { iat: 1_800_000_000 - 60, exp: 1_800_000_000 + 540, iss: "7" });
    assert.ok(rsaVerify("sha256", Buffer.from(`${h}.${c}`), publicKey, Buffer.from(s, "base64url")));
  });
});

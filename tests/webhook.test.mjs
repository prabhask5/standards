// webhook/worker.js in Node (the same Web Crypto, fetch and Response as a Worker), with GitHub's
// API replaced by a stub. Run: node --test tests/webhook.test.mjs
import assert from "node:assert/strict";
import { createHmac, generateKeyPairSync, verify as rsaVerify } from "node:crypto";
import { afterEach, beforeEach, describe, it } from "node:test";
import worker, { appJwt, manifest, target, verify } from "../webhook/worker.js";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const PEM = privateKey.export({ type: "pkcs8", format: "pem" });
const ENV = { APP_ID: "123", APP_PRIVATE_KEY: PEM, WEBHOOK_SECRET: "FAKE-secret", STANDARDS_REPO: "standards", WORKFLOW: "reconcile.yml", REF: "main" };

const sign = (body, secret = ENV.WEBHOOK_SECRET) => `sha256=${createHmac("sha256", secret).update(body).digest("hex")}`;
function deliver(event, payload, { env = ENV, signature } = {}) {
  const body = JSON.stringify(payload);
  return worker.fetch(
    new Request("https://hook.example.com/", {
      method: "POST",
      body,
      headers: { "x-github-event": event, "x-hub-signature-256": signature ?? sign(body) },
    }),
    env,
  );
}
const created = (name) => ({
  action: "created",
  repository: { name, owner: { login: "someone" } },
  installation: { id: 42, account: { login: "someone" } },
});

let calls;
beforeEach(() => {
  calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init, body: init?.body ? JSON.parse(init.body) : undefined });
    if (String(url).endsWith("/access_tokens")) return new Response(JSON.stringify({ token: "FAKE-installation-token" }), { status: 201 });
    if (String(url).endsWith("/dispatches")) return new Response(null, { status: 204 });
    return new Response("unexpected", { status: 500 });
  };
});
afterEach(() => delete globalThis.fetch);

describe("which events reconcile what", () => {
  it("a created, transferred or unarchived repository: that one", () => {
    for (const action of ["created", "transferred", "unarchived"]) assert.equal(target("repository", { ...created("new"), action }), "new");
  });
  it("other repository events: nothing", () => {
    for (const action of ["deleted", "edited", "renamed", "archived", "privatized"]) assert.equal(target("repository", { ...created("x"), action }), null);
  });
  it("repositories added to the installation: the one, or all of them", () => {
    assert.equal(target("installation_repositories", { action: "added", repositories_added: [{ name: "a" }] }), "a");
    assert.equal(target("installation_repositories", { action: "added", repositories_added: [{ name: "a" }, { name: "b" }] }), "");
    assert.equal(target("installation_repositories", { action: "removed", repositories_removed: [{ name: "a" }] }), null);
  });
  it("a push to the default branch: that repository; any other push: nothing", () => {
    const push = (ref, extra = {}) => ({ ref, repository: { name: "app", default_branch: "main" }, ...extra });
    assert.equal(target("push", push("refs/heads/main")), "app");
    assert.equal(target("push", push("refs/heads/feature")), null);
    assert.equal(target("push", push("refs/tags/v1.0.0")), null);
    assert.equal(target("push", push("refs/heads/main", { deleted: true })), null);
  });
  it("a new installation: every repository", () => {
    assert.equal(target("installation", { action: "created" }), "");
    assert.equal(target("installation", { action: "deleted" }), null);
  });
});

describe("deliveries", () => {
  it("a new repository runs the reconciler for it, with a token for the standards repository only", async () => {
    const res = await deliver("repository", created("fresh"));
    assert.equal(res.status, 202);
    assert.equal(await res.text(), "reconciling fresh\n");
    assert.equal(calls.length, 2);
    const [token, dispatch] = calls;
    assert.equal(token.url, "https://api.github.com/app/installations/42/access_tokens");
    assert.match(token.init.headers.authorization, /^Bearer [\w-]+\.[\w-]+\.[\w-]+$/);
    assert.deepEqual(token.body, { repositories: ["standards"], permissions: { actions: "write" } });
    assert.equal(dispatch.url, "https://api.github.com/repos/someone/standards/actions/workflows/reconcile.yml/dispatches");
    assert.equal(dispatch.init.headers.authorization, "token FAKE-installation-token");
    assert.deepEqual(dispatch.body, { ref: "main", inputs: { repo: "fresh", dry_run: false } });
  });

  it("a push to main runs the reconciler for that repository", async () => {
    const res = await deliver("push", {
      ref: "refs/heads/main",
      repository: { name: "app", default_branch: "main", owner: { login: "someone" } },
      installation: { id: 42 },
    });
    assert.equal(res.status, 202);
    assert.deepEqual(calls[1].body, { ref: "main", inputs: { repo: "app", dry_run: false } });
  });

  it("refuses a delivery whose signature does not match, and calls nothing", async () => {
    const body = JSON.stringify(created("x"));
    assert.equal((await deliver("repository", created("x"), { signature: sign(body, "FAKE-other") })).status, 401);
    assert.equal((await deliver("repository", created("x"), { signature: "sha1=abc" })).status, 401);
    assert.equal(calls.length, 0);
  });

  it("answers GitHub's ping and ignores events it does not act on", async () => {
    assert.equal(await (await deliver("ping", { zen: "hi" })).text(), "pong\n");
    assert.equal(await (await deliver("push", { action: undefined })).text(), "ignored push.\n");
    assert.equal(await (await deliver("repository", { ...created("x"), action: "deleted" })).text(), "ignored repository.deleted\n");
    assert.equal(calls.length, 0);
  });

  it("leaves the standards repository itself alone", async () => {
    const res = await deliver("repository", created("standards"));
    assert.match(await res.text(), /ignored: the standards repository/);
    assert.equal(calls.length, 0);
  });

  it("is unavailable until it has its secrets", async () => {
    assert.equal((await deliver("repository", created("x"), { env: { ...ENV, APP_ID: "" } })).status, 503);
  });

  it("reports a dispatch GitHub refused", async () => {
    globalThis.fetch = async (url) =>
      String(url).endsWith("/access_tokens")
        ? new Response(JSON.stringify({ token: "FAKE-t" }), { status: 201 })
        : new Response('{"message":"Workflow does not have workflow_dispatch"}', { status: 422 });
    const res = await deliver("repository", created("x"));
    assert.equal(res.status, 502);
    assert.match(await res.text(), /422/);
  });
});

describe("crypto", () => {
  it("the App's JWT is RS256, signed by its key, issued by the App, valid under ten minutes", async () => {
    const now = 1_800_000_000;
    const [h, c, s] = (await appJwt("123", PEM, now)).split(".");
    const json = (part) => JSON.parse(Buffer.from(part, "base64url").toString());
    assert.deepEqual(json(h), { alg: "RS256", typ: "JWT" });
    assert.deepEqual(json(c), { iat: now - 60, exp: now + 540, iss: "123" });
    assert.ok(json(c).exp - json(c).iat <= 600);
    assert.ok(rsaVerify("sha256", Buffer.from(`${h}.${c}`), publicKey, Buffer.from(s, "base64url")));
  });

  it("checks GitHub's signature exactly", async () => {
    assert.equal(await verify("k", "body", sign("body", "k")), true);
    assert.equal(await verify("k", "body!", sign("body", "k")), false);
    assert.equal(await verify("k", "body", undefined), false);
  });
});

describe("setup", () => {
  const get = (path, env = {}) => worker.fetch(new Request(`https://hook.example.com${path}`), env);

  it("the manifest asks for the Repository and Push events, and only the permission to run a workflow", () => {
    const m = manifest("https://hook.example.com", "someone");
    assert.equal(m.name, "someone-standards");
    assert.deepEqual(m.default_permissions, { actions: "write", contents: "read", metadata: "read" });
    assert.deepEqual(m.default_events, ["repository", "push"]);
    assert.equal(m.hook_attributes.url, "https://hook.example.com/");
    assert.equal(m.redirect_url, "https://hook.example.com/setup/done");
    assert.equal(m.public, false);
  });

  it("the setup page posts the manifest to GitHub, for an account or an organization", async () => {
    const page = await (await get("/setup?owner=someone")).text();
    assert.match(page, /action="https:\/\/github.com\/settings\/apps\/new"/);
    assert.match(page, /&quot;name&quot;:&quot;someone-standards&quot;/);
    const org = await (await get("/setup?org=acme")).text();
    assert.match(org, /action="https:\/\/github.com\/organizations\/acme\/settings\/apps\/new"/);
  });

  it("shows the code GitHub sends back, and nothing once set up", async () => {
    assert.match(await (await get("/setup/done?code=abc123")).text(), /\nabc123\n/);
    assert.equal((await get("/setup/done?code=<script>")).status, 400);
    assert.equal((await get("/setup", ENV)).status, 404);
    assert.equal((await get("/setup/done?code=abc", ENV)).status, 404);
  });

  it("says whether it is set up", async () => {
    assert.equal(await (await get("/")).text(), "standards webhook: not set up yet, open /setup\n");
    assert.equal(await (await get("/", ENV)).text(), "standards webhook: ready\n");
  });
});

// webhook/worker.js in Node (the same Web Crypto, fetch and Response as a Worker), with GitHub's
// API replaced by a stub. Run: node --test tests/webhook.test.mjs
import assert from "node:assert/strict";
import { createHmac, generateKeyPairSync, verify as rsaVerify } from "node:crypto";
import { afterEach, beforeEach, describe, it } from "node:test";
import worker, { SWEEP, NIGHTLY, appJwt, callsStandards, lacking, schedule, signing, status, target, verify } from "../webhook/worker.js";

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

let calls, routes;
beforeEach(() => {
  calls = [];
  routes = {}; // path (without the API's origin or query) → [status, JSON body]
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init, body: init?.body ? JSON.parse(init.body) : undefined });
    const path = new URL(String(url)).pathname;
    if (routes[path]) return new Response(JSON.stringify(routes[path][1]), { status: routes[path][0] });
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

  it("a tag of an iPhone app's version starts the signing, which is not told whose", async () => {
    const push = (ref, extra = {}) => ({ ref, repository: { name: "secret", default_branch: "main" }, installation: { id: 42, account: { login: "someone" } }, ...extra });
    const env = { ...ENV, OWNER: "someone" };
    const res = await deliver("push", push("refs/tags/iphone-v1.5.0"), { env });
    assert.equal(res.status, 202);
    assert.deepEqual([calls[1].url, calls[1].body], ["https://api.github.com/repos/someone/standards/actions/workflows/iphone.yml/dispatches", { ref: "main", inputs: {} }]);
    assert.ok(!(await res.text()).includes("secret"));
    calls.length = 0;
    for (const [ref, extra] of [["refs/tags/iphone-v1.5.0", { deleted: true }], ["refs/tags/v1.5.0"], ["refs/heads/iphone-v1"]]) await deliver("push", push(ref, extra), { env });
    assert.deepEqual(calls, []);
  });
  it("the page of the apps starts it too, in the owner's installation", async () => {
    routes["/app/installations"] = [200, [{ id: 7, account: { login: "other" } }, { id: 9, account: { login: "Someone" } }]];
    assert.equal(await signing({ ...ENV, OWNER: "someone" }), "signing: started");
    assert.match(calls[1].url, /installations\/9\/access_tokens$/);
    assert.equal(await signing({}), "signing: not set up");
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

describe("status", () => {
  const get = (path, env = {}) => worker.fetch(new Request(`https://hook.example.com${path}`), env);
  const FULL = { slug: "someone-standards", events: ["push", "repository"], permissions: { actions: "write", contents: "read", metadata: "read" } };

  it("says it is not set up, and has no other pages", async () => {
    assert.equal(await (await get("/")).text(), "standards webhook: not set up yet, run node webhook/setup.mjs\n");
    assert.equal((await get("/setup")).status, 404);
  });

  it("asks GitHub whether its App has every event and permission, with the App's JWT", async () => {
    routes["/app"] = [200, FULL];
    assert.equal(await status(ENV, 1e12), "standards webhook: ready (App someone-standards)\n");
    assert.match(calls[0].init.headers.authorization, /^Bearer [\w-]+\.[\w-]+\.[\w-]+$/);
  });

  it("names what an older App lacks, and keeps an answer for five minutes", async () => {
    routes["/app"] = [200, { slug: "old-standards", events: ["repository"], permissions: { actions: "write", metadata: "read" } }];
    const line = await status(ENV, 2e12);
    assert.equal(line, "standards webhook: the App old-standards lacks the push event, contents: read\n");
    assert.equal(await status(ENV, 2e12 + 60_000), line);
    assert.equal(calls.length, 1);
  });

  it("counts write as covering read, and nothing else", () => {
    assert.deepEqual(lacking({ events: ["repository", "push"], permissions: { actions: "write", contents: "write" } }), []);
    assert.deepEqual(lacking({ events: [], permissions: { actions: "read" } }),
      ["the repository event", "the push event", "actions: write", "contents: read"]);
  });
});

describe("schedules", () => {
  const INSTALLS = [
    { id: 7, account: { login: "someone-else" } },
    { id: 42, account: { login: "Someone" } },
  ];
  const repoNode = (name, toml, extra = {}) => ({ name, isArchived: false, defaultBranchRef: { name: "main" }, ci: toml === null ? null : { text: toml }, ...extra });

  const CALLS = "jobs:\n  ci:\n    uses: someone/standards/.github/workflows/standards.yml@v2\n";

  it("knows a ci.yml that calls standards", () => {
    assert.equal(callsStandards(CALLS), true);
    assert.equal(callsStandards("jobs:\n  ci:\n    uses: ./.github/workflows/standards.yml\n"), true); // the standards repository's own
    assert.equal(callsStandards("jobs:\n  ci:\n    # uses: someone/standards/.github/workflows/standards.yml@v2\n"), false);
    assert.equal(callsStandards("jobs:\n  ci:\n    runs-on: ubuntu-24.04\n"), false);
    assert.equal(callsStandards(undefined), false);
  });

  it("sweep: the reconciler for every repository, in the owner's installation", async () => {
    routes["/app/installations"] = [200, INSTALLS];
    const line = await schedule(SWEEP, { ...ENV, OWNER: "someone" });
    assert.equal(line, "sweep: reconcile started");
    const token = calls.find((c) => c.url.endsWith("/access_tokens"));
    assert.equal(token.url, "https://api.github.com/app/installations/42/access_tokens");
    assert.deepEqual(token.body, { repositories: ["standards"], permissions: { actions: "write" } });
    const d = calls.find((c) => c.url.endsWith("/dispatches"));
    assert.equal(d.url, "https://api.github.com/repos/Someone/standards/actions/workflows/reconcile.yml/dispatches");
    assert.deepEqual(d.body, { ref: "main", inputs: { repo: "", dry_run: false } });
  });

  it("nightly: CI in nightly mode in each repository that calls standards, read in one request", async () => {
    routes["/app/installations"] = [200, INSTALLS];
    routes["/graphql"] = [200, { data: { repositoryOwner: { repositories: {
      pageInfo: { hasNextPage: false, endCursor: null },
      nodes: [
        repoNode("devbox", CALLS),
        repoNode("feed", "jobs: {}\n"),
        repoNode("old", CALLS, { isArchived: true }),
        repoNode("empty", null, { defaultBranchRef: null }),
        repoNode("moi", CALLS, { defaultBranchRef: { name: "trunk" } }),
      ] } } } }];
    const line = await schedule(NIGHTLY, { ...ENV, OWNER: "someone" });
    assert.equal(line, "nightly: devbox started, moi started");
    const token = calls.find((c) => c.url.endsWith("/access_tokens"));
    assert.deepEqual(token.body, { permissions: { actions: "write", contents: "read" } });
    assert.equal(calls.filter((c) => c.url.endsWith("/graphql")).length, 1);
    assert.equal(calls.find((c) => c.url.endsWith("/graphql")).body.variables.owner, "Someone");
    const d = calls.filter((c) => c.url.endsWith("/dispatches"));
    assert.deepEqual(d.map((c) => [c.url.split("/repos/")[1], c.body]), [
      ["Someone/devbox/actions/workflows/ci.yml/dispatches", { ref: "main", inputs: { mode: "nightly" } }],
      ["Someone/moi/actions/workflows/ci.yml/dispatches", { ref: "trunk", inputs: { mode: "nightly" } }],
    ]);
  });

  it("says when there is nothing to do or nothing set up", async () => {
    assert.equal(await schedule(SWEEP, {}), "schedule: not set up");
    routes["/app/installations"] = [200, []];
    assert.equal(await schedule(SWEEP, ENV), "schedule: the App is not installed");
  });

  it("the Worker's scheduled handler runs the schedule in the background", async () => {
    routes["/app/installations"] = [200, INSTALLS];
    let waited;
    await worker.scheduled({ cron: SWEEP }, { ...ENV, OWNER: "someone" }, { waitUntil: (p) => (waited = p) });
    await waited;
    assert.ok(calls.some((c) => c.url.endsWith("/reconcile.yml/dispatches")));
  });
});

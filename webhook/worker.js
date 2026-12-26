// The standards webhook: a Cloudflare Worker for a GitHub App. It runs the reconciler for a
// repository the moment it is created or its default branch changes, and it keeps the schedules
// GitHub's own cron does not keep reliably: the reconciler's sweep and the nightly CI runs.
// README "Set up new repositories at once" says how to set it up; ARCHITECTURE.md "The webhook"
// how it works. No dependencies: Web Crypto signs the App's token and checks GitHub's signature.
//
// Routes:
//   POST /   GitHub's webhook deliveries (signed with WEBHOOK_SECRET)
//   GET  /   whether it is set up, and whether its App has every event and permission it needs
// Schedules (wrangler.jsonc "triggers"):
//   SWEEP    the reconciler, for every repository, every six hours (events reach one repository at once)
//   NIGHTLY  ci.yml in nightly mode, in every repository that calls standards
// The App is created by setup.mjs, which also deploys this Worker and stores its secrets.
//
// Secrets (set by setup.mjs): APP_ID, APP_PRIVATE_KEY (PKCS#8 PEM), WEBHOOK_SECRET.
// Variables (wrangler.jsonc, and --var at deploy): OWNER (the account of the standards
// repository), STANDARDS_REPO ("standards"), WORKFLOW ("reconcile.yml"), REF ("main").

const API = "https://api.github.com";
export const SWEEP = "17 */6 * * *";
export const NIGHTLY = "23 7 * * *";

// What the App must have, as setup.mjs's manifest gives it: the Repository and Push events, and
// permission to run workflows and to read files (push events need it; the nightly schedule reads
// ci.yml with it).
export const NEEDS = { events: ["repository", "push"], permissions: { actions: "write", contents: "read" } };

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/") return delivery(request, env);
    if (request.method === "GET" && url.pathname === "/") return text(await status(env));
    return text("not found\n", 404);
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(schedule(event.cron, env).then((line) => console.log(line)));
  },
};

// What the App lacks of NEEDS, as words ([] when nothing).
export function lacking(app) {
  const out = NEEDS.events.filter((e) => !(app.events ?? []).includes(e)).map((e) => `the ${e} event`);
  for (const [name, level] of Object.entries(NEEDS.permissions)) {
    const has = app.permissions?.[name];
    if (has !== level && !(level === "read" && has === "write")) out.push(`${name}: ${level}`);
  }
  return out;
}

// GET /: setup.mjs reads it to decide whether the Worker's App will do. Asking GitHub costs one
// request, so the answer is kept for five minutes.
let statusCache = { at: 0, text: "" };
export async function status(env, now = Date.now()) {
  if (!configured(env)) return "standards webhook: not set up yet, run node webhook/setup.mjs\n";
  if (now - statusCache.at < 300_000 && statusCache.text) return statusCache.text;
  const res = await fetch(`${API}/app`, { headers: headers(`Bearer ${await appJwt(env.APP_ID, env.APP_PRIVATE_KEY)}`) });
  if (res.status !== 200) return `standards webhook: GitHub refused the App (${res.status})\n`;
  const app = await res.json();
  const missing = lacking(app);
  const line = missing.length
    ? `standards webhook: the App ${app.slug} lacks ${missing.join(", ")}\n`
    : `standards webhook: ready (App ${app.slug})\n`;
  statusCache = { at: now, text: line };
  return line;
}

const configured = (env) => Boolean(env.APP_ID && env.APP_PRIVATE_KEY && env.WEBHOOK_SECRET);

function text(body, status = 200, headers = {}) {
  return new Response(body, {
    status,
    headers: { "content-type": "text/plain; charset=utf-8", "x-content-type-options": "nosniff", ...headers },
  });
}

// What to reconcile for an event: a repository name, "" for every repository, or null for nothing.
export function target(event, payload) {
  if (event === "repository" && ["created", "transferred", "unarchived"].includes(payload.action)) {
    return payload.repository?.name ?? null;
  }
  if (event === "installation_repositories" && payload.action === "added") {
    const added = payload.repositories_added ?? [];
    return added.length === 1 ? added[0].name : added.length ? "" : null;
  }
  if (event === "installation" && payload.action === "created") return "";
  // A push to the default branch: the files may now be there, so the standards issue and the
  // reconciler's pull request can close at once rather than at the next scheduled run.
  if (event === "push" && !payload.deleted && payload.repository?.default_branch &&
      payload.ref === `refs/heads/${payload.repository.default_branch}`) {
    return payload.repository.name ?? null;
  }
  return null;
}

async function delivery(request, env) {
  if (!configured(env)) return text("not set up\n", 503);
  const body = await request.text();
  if (!(await verify(env.WEBHOOK_SECRET, body, request.headers.get("x-hub-signature-256")))) {
    return text("bad signature\n", 401);
  }
  const event = request.headers.get("x-github-event") ?? "";
  if (event === "ping") return text("pong\n");
  let payload;
  try {
    payload = JSON.parse(body);
  } catch {
    return text("bad payload\n", 400);
  }
  // A version of an iPhone app was tagged: its own run signs it (.github/workflows/iphone.yml).
  if (event === "push" && !payload.deleted && /^refs\/tags\/iphone-v\d/.test(payload.ref ?? "") && payload.installation?.id)
    return text(`${await signing(env, payload.installation.id)}\n`, 202);
  const repo = target(event, payload);
  if (repo === null) return text(`ignored ${event}.${payload.action ?? ""}\n`);
  const owner = payload.installation?.account?.login ?? payload.repository?.owner?.login;
  if (!owner || !payload.installation?.id) return text("no installation in the payload\n", 400);
  if (repo === (env.STANDARDS_REPO || "standards")) return text("ignored: the standards repository itself\n");

  const token = await installationToken(env, payload.installation.id);
  const workflow = env.WORKFLOW || "reconcile.yml";
  const res = await fetch(`${API}/repos/${owner}/${env.STANDARDS_REPO || "standards"}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: headers(`token ${token}`),
    body: JSON.stringify({ ref: env.REF || "main", inputs: { repo, dry_run: false } }),
  });
  if (res.status !== 204) {
    return text(`dispatch failed: ${res.status} ${await res.text()}\n`, 502);
  }
  return text(`reconciling ${repo || "every repository"}\n`, 202);
}

function headers(authorization) {
  return {
    authorization,
    accept: "application/vnd.github+json",
    "content-type": "application/json",
    "user-agent": "standards-webhook",
    "x-github-api-version": "2022-11-28",
  };
}

// GitHub signs each delivery: X-Hub-Signature-256: sha256=<hex HMAC of the body>.
export async function verify(secret, body, signature) {
  if (!signature?.startsWith("sha256=")) return false;
  const key = await crypto.subtle.importKey("raw", enc(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = hex(await crypto.subtle.sign("HMAC", key, enc(body)));
  const given = signature.slice(7);
  if (given.length !== mac.length) return false;
  let diff = 0;
  for (let i = 0; i < mac.length; i++) diff |= mac.charCodeAt(i) ^ given.charCodeAt(i);
  return diff === 0;
}

// A token for one installation: the App's JWT (RS256, ten minutes at most) exchanged at GitHub.
// By default it may only run the reconciler's workflow in the standards repository; the nightly
// schedule asks for more (`scope`).
async function installationToken(env, installationId, scope) {
  const jwt = await appJwt(env.APP_ID, env.APP_PRIVATE_KEY);
  const res = await fetch(`${API}/app/installations/${installationId}/access_tokens`, {
    method: "POST",
    headers: headers(`Bearer ${jwt}`),
    body: JSON.stringify(scope ?? { repositories: [env.STANDARDS_REPO || "standards"], permissions: { actions: "write" } }),
  });
  if (res.status !== 201) throw new Error(`installation token: ${res.status} ${await res.text()}`);
  return (await res.json()).token;
}

// Whether a repository's ci.yml calls this pipeline: each that does has something to do at night (the
// whole history's secrets, advisories, long tests, every system).
export function callsStandards(workflow) {
  return /^\s*uses:\s*\S*\/\.github\/workflows\/standards\.yml(@|\s|$)/m.test(workflow ?? "");
}

// Where the App is installed for the owner; a number when GitHub refuses to say.
async function installed(env) {
  const jwt = await appJwt(env.APP_ID, env.APP_PRIVATE_KEY);
  const res = await fetch(`${API}/app/installations?per_page=100`, { headers: headers(`Bearer ${jwt}`) });
  if (res.status !== 200) return res.status;
  const installs = await res.json();
  const owner = (env.OWNER || "").toLowerCase();
  return installs.find((i) => i.account?.login?.toLowerCase() === owner) ?? installs[0];
}

// A scheduled run. Returns a line for the Worker's log.
export async function schedule(cron, env) {
  if (!configured(env)) return "schedule: not set up";
  const inst = await installed(env);
  if (typeof inst === "number") return `schedule: installations ${inst}`;
  if (!inst) return "schedule: the App is not installed";
  const account = inst.account.login;
  const standards = env.STANDARDS_REPO || "standards";

  if (cron === SWEEP) {
    const token = await installationToken(env, inst.id);
    const r = await dispatch(token, account, standards, env.WORKFLOW || "reconcile.yml", env.REF || "main", { repo: "", dry_run: false });
    return `sweep: reconcile ${r}`;
  }
  if (cron === NIGHTLY) {
    // One GraphQL request per hundred repositories reads every ci.yml, so the run stays far
    // below a Worker's limit on outgoing requests (50 on the free plan).
    const token = await installationToken(env, inst.id, { permissions: { actions: "write", contents: "read" } });
    const started = [];
    for (const r of await nightlyRepositories(token, account)) {
      started.push(`${r.name} ${await dispatch(token, account, r.name, "ci.yml", r.branch, { mode: "nightly" })}`);
    }
    return `nightly: ${started.length ? started.join(", ") : "no repository calls standards"}`;
  }
  return `schedule: unknown cron ${cron}`;
}

/** Starts the run that signs what is due. It is never told what: anybody may read a public repository's runs. */
export async function signing(env, installation) {
  if (!configured(env)) return "signing: not set up";
  const found = installation ? { id: installation } : await installed(env);
  if (!found?.id) return "signing: the App is not installed";
  const token = await installationToken(env, found.id);
  return `signing: ${await dispatch(token, env.OWNER, env.STANDARDS_REPO || "standards", "iphone.yml", env.REF || "main", {})}`;
}

async function nightlyRepositories(token, owner) {
  const found = [];
  let after = null;
  for (let page = 0; page < 10; page++) {
    const res = await fetch(`${API}/graphql`, {
      method: "POST",
      headers: headers(`bearer ${token}`),
      body: JSON.stringify({
        query: `query($owner: String!, $after: String) { repositoryOwner(login: $owner) {
          repositories(first: 100, after: $after, ownerAffiliations: OWNER) {
            pageInfo { hasNextPage endCursor }
            nodes { name isArchived defaultBranchRef { name } ci: object(expression: "HEAD:.github/workflows/ci.yml") { ... on Blob { text } } } } } }`,
        variables: { owner, after },
      }),
    });
    const data = (await res.json())?.data?.repositoryOwner?.repositories;
    if (!data) break;
    for (const n of data.nodes) {
      if (!n.isArchived && n.defaultBranchRef && callsStandards(n.ci?.text)) found.push({ name: n.name, branch: n.defaultBranchRef.name });
    }
    if (!data.pageInfo.hasNextPage) break;
    after = data.pageInfo.endCursor;
  }
  return found;
}

async function dispatch(token, owner, repo, workflow, ref, inputs) {
  const res = await fetch(`${API}/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: headers(`token ${token}`),
    body: JSON.stringify({ ref, inputs }),
  });
  return res.status === 204 ? "started" : `refused (${res.status})`;
}

export async function appJwt(appId, pem, now = Math.floor(Date.now() / 1000)) {
  const der = Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----/g, "").replace(/\s+/g, "")), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  // Issued a minute in the past, for clock drift; GitHub allows ten minutes in all.
  const claims = { iat: now - 60, exp: now + 540, iss: String(appId) };
  const unsigned = `${b64url(enc(JSON.stringify({ alg: "RS256", typ: "JWT" })))}.${b64url(enc(JSON.stringify(claims)))}`;
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, enc(unsigned));
  return `${unsigned}.${b64url(new Uint8Array(signature))}`;
}

const enc = (s) => new TextEncoder().encode(s);
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
function b64url(bytes) {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

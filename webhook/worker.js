// The standards webhook: a Cloudflare Worker that receives a GitHub App's events and runs the
// reconciler for a repository the moment it is created, instead of at the next hourly run.
// README "Set up new repositories at once" says how to set it up; ARCHITECTURE.md "The webhook"
// how it works. No dependencies: Web Crypto signs the App's token and checks GitHub's signature.
//
// Routes:
//   POST /   GitHub's webhook deliveries (signed with WEBHOOK_SECRET)
//   GET  /   a line saying what this is, and whether it is set up
// The App is created by setup.mjs, which also deploys this Worker and stores its secrets.
//
// Secrets (set by setup.mjs): APP_ID, APP_PRIVATE_KEY (PKCS#8 PEM), WEBHOOK_SECRET.
// Variables (wrangler.jsonc): STANDARDS_REPO (default "standards"), WORKFLOW ("reconcile.yml"),
// REF ("main").

const API = "https://api.github.com";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/") return delivery(request, env);
    if (request.method === "GET" && url.pathname === "/") {
      return text(configured(env) ? "standards webhook: ready\n" : "standards webhook: not set up yet, run node webhook/setup.mjs\n");
    }
    return text("not found\n", 404);
  },
};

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

// A token for one installation, limited to running the reconciler's workflow in the standards
// repository: the App's JWT (RS256, ten minutes at most) exchanged at GitHub.
async function installationToken(env, installationId) {
  const jwt = await appJwt(env.APP_ID, env.APP_PRIVATE_KEY);
  const res = await fetch(`${API}/app/installations/${installationId}/access_tokens`, {
    method: "POST",
    headers: headers(`Bearer ${jwt}`),
    body: JSON.stringify({ repositories: [env.STANDARDS_REPO || "standards"], permissions: { actions: "write" } }),
  });
  if (res.status !== 201) throw new Error(`installation token: ${res.status} ${await res.text()}`);
  return (await res.json()).token;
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

"""What the workflow has to know about a job to prepare its runner (actions/job): which toolchain files
to read, what to cache and under which key, which tools to install. All worked out here from the
repository; a repository says none of it."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from .providers import CCACHE, CMAKE, GO, NODE, RUST, cargo_project

SHORT_S = {1: 60, 2: 120}      # by tier: a suite that takes no longer shares a runner
PACK_S = {1: 150.0, 2: 300.0}  # and the ones that share take no longer together
SHARED = {1: "quick", 2: "short"}  # the names of such a runner
MAC = ("iphone-build", "iphone-unit", "iphone-ui", "iphone-look", "iphone-budgets")  # in this order
MAC_MINUTES = 75
FIRST_GUESS = {"hygiene": 15, "sync": 5, "secrets": 45, "ruff": 10}
TOOLS = {"nextest": "cargo-nextest@0.9.154", "cargo-deny": "cargo-deny@0.22.1", "rust-lint": "cargo-machete@0.10.1"}
PACKAGERS = {"deb": "cargo-deb", "rpm": "cargo-generate-rpm"}
PART = re.compile(r"-\d+of\d+$")
NODE_FILES = (".node-version", ".nvmrc", ".tool-versions")
LOCKS = {"node": ("package-lock.json", "pnpm-lock.yaml"), "rust": ("Cargo.lock", "Cargo.toml", "rust-toolchain.toml", "rust-toolchain"), "go": ("go.sum", "go.mod")}
PATHS = {"node": ["~/.npm", "~/.local/share/pnpm/store"], "go": ["~/go/pkg/mod", "~/.cache/go-build"],
         "rust": ["~/.cargo/registry/index", "~/.cargo/registry/cache", "~/.cargo/git/db"]}


def _rel(root: Path, folder: str, names: tuple[str, ...]) -> str:
    """The first of these files in the project's folder, else at the repository's root."""
    for d in (folder, "."):
        for n in names:
            if (root / d / n).is_file():
                return n if d == "." else f"{d}/{n}"
    return ""


def language(root: Path, job: dict) -> str:
    runner = job["runner"]
    if runner in NODE:
        return "node"
    if runner in RUST:
        return "rust"
    if runner in GO:
        return "go"
    if runner in ("generated", "command", "bench"):  # the repository's own tooling: whatever its manifests show
        return next((lang for lang, f in (("node", "package.json"), ("rust", "Cargo.toml"), ("go", "go.mod")) if (root / job["dir"] / f).is_file()), "")
    return ""


def on_a_mac(job: dict) -> bool:
    """A suite of an iPhone app that needs Xcode."""
    return job["runner"] in MAC


def cached_as(job: dict) -> str:
    """The name of a job's cache: the parts of a split suite share one, because they build and fetch the same."""
    return PART.sub("", job["id"]) if job["shard"][1] > 1 else job["id"]


def shares(job: dict, took: float | None) -> bool:
    """Whether a job may run on a machine beside others, one after another. What measures, needs a device or a
    release's files, or makes machines of its own has one to itself."""
    if job["tier"] not in SHORT_S or took is None or took > SHORT_S[job["tier"]] or job["machines"] or job["shard"][1] > 1:
        return False
    return job["tier"] == 1 or not (job["runner"] == "bench" or job.get("devices") or job.get("release") is not None)


def together(jobs: list[dict], seconds: dict[str, float]) -> list[list[dict]]:
    """The jobs by runner: quick ones share one, because a runner takes longer to come than they take to
    run. `seconds` is what each suite took lately; before anything is known, only what cannot be long shares."""
    alone, shared = [], {}
    apple = sorted((j for j in jobs if on_a_mac(j)), key=lambda j: MAC.index(j["runner"]))  # one Mac, one build for all
    for j in jobs:
        if on_a_mac(j):
            continue
        took = seconds.get(j["suite"], FIRST_GUESS.get(j["runner"]))
        if shares(j, took):
            shared.setdefault((j["tier"], json.dumps(j["runs_on"])), []).append((took, j))
        else:
            alone.append([j])
    packs = []
    for (tier, _), some in shared.items():
        room = 0.0
        # An image first: it is built from the checkout, which is to be as it came.
        for took, j in sorted(some, key=lambda x: (x[1]["runner"] != "image", x[0], x[1]["id"])):
            if room < took:
                packs.append([])
                room = PACK_S[tier]
            packs[-1].append(j)
            room -= took
    return sorted(packs + alone, key=lambda p: p[0]["tier"]) + ([apple] if apple else [])


def minutes(limit: float) -> int:
    """When GitHub ends the machine: after everything of ours had its time. The tests have their limit
    twice, because what failed runs once more, and the rest is setting up."""
    return min(int(limit * 2 // 60) + 15, 350)


def matrix(root: Path, jobs: list[dict], seconds: dict[str, float] | None = None, today: date | None = None, second: bool = False) -> list[dict]:
    """The workflow's matrix: one entry for each runner, with the jobs it runs one after another. What several share
    has another name in the second round, so that its results do not take the place of the first one's."""
    out, count = [], {}
    packs = together(jobs, seconds or {})
    of_tier = [p[0]["tier"] for p in packs if len(p) > 1 and not on_a_mac(p[0])]
    for pack in packs:
        parts = [entry(root, j, today) for j in pack]
        one = parts[0]
        if on_a_mac(pack[0]):
            one = {**one, "id": "iphone", "minutes": MAC_MINUTES}
        elif len(parts) > 1:
            tier = pack[0]["tier"]
            count[tier] = count.get(tier, 0) + 1
            name = SHARED[tier] + (f"-{count[tier]}" if of_tier.count(tier) > 1 else "")
            keys = "".join(p["cache"] for p in parts)
            one = {**one, "id": name, "cache_of": name, "node": next((p["node"] for p in parts if p["node"]), ""),
                   "go": next((p["go"] for p in parts if p["go"]), ""), "tools": ",".join(sorted({t for p in parts for t in p["tools"].split(",")} - {""})),
                   "docker": any(p["docker"] for p in parts), "cache": f"{hashlib.sha256(keys.encode()).hexdigest()[:16]}" if keys else "",
                   "cache_paths": "\n".join(dict.fromkeys(x for p in parts for x in p["cache_paths"].splitlines())),
                   "minutes": minutes(sum(min(j["limit_s"], 300 * tier) for j in pack))}
        if second and len(pack) > 1 or second and on_a_mac(pack[0]):
            one = {**one, "id": "again-" + one["id"]}
        out.append({**one, "jobs": " ".join(j["id"] for j in pack), **({"again": "{}"} if second else {})})
    return out


def doubtful(root: Path, jobs: list[dict], tests: dict[str, list[str]], today: date | None = None) -> list[dict]:
    """The second round's entries of the jobs whose failures may be the machine's: each on one of its own, which
    runs only those tests. Its results lie beside the first ones, and the report brings the two together."""
    macs = [j for j in jobs if on_a_mac(j)]
    out = []
    for pack in [[j] for j in jobs if not on_a_mac(j)] + ([macs] if macs else []):
        one = matrix(root, pack, today=today, second=True)[0]
        out.append({**one, "id": f"again-{one['id'].removeprefix('again-')}", "cache_of": one["cache_of"],
                    "again": json.dumps({j["id"]: tests[j["id"]] for j in pack})})
    return out


def entry(root: Path, job: dict, today: date | None = None) -> dict:
    """What one job needs of its runner."""
    lang, folder = language(root, job), job["dir"]
    node = (_rel(root, folder, NODE_FILES) or _rel(root, folder, ("package.json",))) if lang == "node" else ""
    go = _rel(root, folder, ("go.mod",)) if lang == "go" else ""
    if not go and any("go run" in p.read_text(errors="replace") for p in (root / folder).glob("playwright*.config.*")):  # the server under test
        go = next((str(p.relative_to(root)) for d in (root / folder, *(root / folder).parents) if d.is_relative_to(root) and (p := d / "go.mod").is_file()), "")
    paths = list(PATHS.get(lang, []))
    if lang == "rust":
        paths.append("target" if folder == "." else f"{folder}/target")
    if job["runner"] == "playwright":
        paths.append("~/.cache/ms-playwright")
    if job["runner"] == "secrets":
        paths = PATHS["go"]
    builds = [p for b in job.get("builds", []) if (p := cargo_project(root, b))]
    for project in builds:
        paths += [x for x in (*PATHS["rust"], str(project.relative_to(root) / "target").removeprefix("./")) if x not in paths]
    if job.get("builds") and lang == "node":  # what an unchanged package was built into
        paths += [".turbo/cache", "apps/*/.next/cache", ".next/cache"]
    if job["runner"] in CMAKE or job.get("container"):
        paths.append(CCACHE)
    h = hashlib.sha256()
    for project in builds:
        h.update((project / "Cargo.lock").read_bytes() if (project / "Cargo.lock").is_file() else b"-")
    for n in LOCKS.get(lang, ()):
        f = root / folder / n
        h.update(f.read_bytes() if f.is_file() else b"-")
    # By the week too: compiled code goes stale while its lockfile stays the same.
    week = "w".join(str(x) for x in (today or date.today()).isocalendar()[:2])
    if CCACHE in paths:  # a compiler cache is worth what it knows: each day's
        week = (today or date.today()).isoformat()
    tools = [t for t in (TOOLS.get(job["runner"], ""), *[PACKAGERS[p] for p in job.get("release") or []]) if t]
    return {"id": job["id"], "cache_of": cached_as(job), "tier": job["tier"], "runs_on": job["runs_on"], "node": node, "go": go,
            "tools": ",".join(tools), "machines": isinstance(job["machines"], str), "docker": job["runner"] == "image" or bool(job.get("container")) or bool(job["services"]) or bool(job["machines"]) or job.get("release") is not None,
            "cache": f"{h.hexdigest()[:16]}-{week}" if paths else "", "cache_paths": "\n".join(paths), "minutes": minutes(job["limit_s"])}

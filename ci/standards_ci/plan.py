"""A run's plan: the jobs of each tier, where each runs and how long it may take (ARCHITECTURE.md § The plan).

    plan(root, mode, history=…, backends=…, trusted=…, changed=…) -> dict

`history` maps a test (`suite::test`) to its `optimize.TestHistory`. `backends` is standard.toml's
`[ci.backends]`; `trusted` is false for a fork's or a stranger's pull request, whose jobs never leave
GitHub-hosted runners. `changed` is the files a pull request changes, or None when everything is to
run. The plan is JSON, read by the workflow's matrix and by `standards run`.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from . import backends as backends_
from . import config
from . import discover
from . import optimize
from .config import Suite

PLAN_VERSION = 2
MODES = ("pr", "main", "nightly", "release", "one", "canary")
# one: a suite somebody asked for by its name; canary: what main runs, by a version that is tried
TIERS = {1: 5 * 60, 2: 15 * 60, 3: 30 * 60}  # target seconds; standards' settings (standard.toml)
MAX_JOBS_PER_SUITE = 8
QUICK = {"hygiene", "secrets", "sync", "rust-lint", "cargo-deny", "go-lint", "package-scripts", "ruff", "generated", "cmake-lint", "go-vuln", "iphone-lint"}
SHARDED = {"go", "node-test", "vitest", "jest", "playwright", "nextest"}  # runners whose suites can be split
UNKNOWN_LIMIT_S = {1: 25 * 60, 2: 30 * 60, 3: 60 * 60}  # a job whose suite has no history yet
COMPILED = {"nextest", "go-fuzz", "ctest", "fuzz", "bench", "cmake-lint", "rust-lint", "image"}
PROSE = re.compile(r"(^|/)(docs/|LICENSE|[^/]*\.(md|txt)$)")
EVERYTHING = re.compile(r"^(tests/ci\.toml|\.github/workflows/ci\.yml)$")
ADVISORY = re.compile(r"(^|/)(Cargo\.(toml|lock)|deny\.toml|go\.(mod|sum))$")


def tier(s: Suite) -> int:
    """1: lint and unit; 2: services, devices, browsers, benches, images; 3: virtual machines."""
    if s.runner in QUICK:
        return 1
    if s.machines:
        return 3
    if s.services or s.devices or s.budgets or "release" in s.needs or s.runner in ("playwright", "image"):
        return 2
    return 1


def runs_in(s: Suite, mode: str, before_merge: bool = False) -> bool:
    """`nightly = true` keeps a suite off pull requests, `nightly = "only"` off main as well. With `before_merge`
    (standard.toml, [ci]) a pull request runs what main would."""
    if mode == "one":
        return True
    if mode == "pr" and before_merge:
        mode = "main"
    if isinstance(s.nightly, dict):
        first = s.nightly.get("first", "pr")
        return mode in ("nightly", "release") or first == "pr" or first == "main" and mode != "pr"
    return mode in ("nightly", "release") or s.nightly != "only" and not (s.nightly is True and mode == "pr")


def systems(s: Suite, mode: str) -> list[str | None]:
    """The systems a suite runs on: all of them at night and for a release, else the first."""
    if isinstance(s.nightly, dict) and s.nightly.get("systems"):
        all_ = list(s.nightly["systems"])
        return all_ if mode in ("nightly", "release") else all_[:1]
    return [None]


def platforms(root: Path, s: Suite, mode: str) -> list[str | None]:
    """The architectures an image is tested on: the runner's own, and outside pull requests the others
    that tests/image.toml names."""
    try:
        more = tomllib.loads((root / s.dir / (discover.image_file(root / s.dir) or "tests/image.toml")).read_text()).get("platforms", [])
    except (OSError, tomllib.TOMLDecodeError):
        more = []
    return [None, *(["arm64"] if "arm64" in more and mode != "pr" else [])]


def first_guess(root: Path, s: Suite) -> int:
    """How many jobs a browser suite gets before it has a history: one for each project of its
    configuration, since each runs every spec again."""
    if s.runner != "playwright":
        return 1
    words = "".join(p.read_text(errors="replace") for p in (root / s.dir).glob("**/playwright.config.*") if "node_modules" not in p.parts)
    return min(MAX_JOBS_PER_SUITE, max(1, len(s.projects) or len(re.findall(r"^\s+name: ", words, re.M))))


def touched(s: Suite, changed: list[str] | None, folders: set[str], iphone=None) -> bool:
    """Whether a change can matter to a suite. Doubt runs it: only what is certain is left out."""
    if changed is None or any(EVERYTHING.search(f) for f in changed):
        return True
    if s.runner in ("hygiene", "secrets", "sync", "package-scripts"):
        return True  # quick, and prose can break them (a link, a format)
    if (s.runner or "").startswith("iphone-"):
        return any(f.startswith("ios/") or f.startswith(iphone.icon + "/") for f in changed)
    if iphone:  # an app is a program of its own, whatever else the repository holds
        changed = [f for f in changed if not f.startswith("ios/")]
    if s.runner in ("cargo-deny", "go-vuln"):
        return any(ADVISORY.search(f) for f in changed)
    code = [f for f in changed if not PROSE.search(f)]
    # A file inside another project's folder is that project's alone, for a suite of the root's.
    others = [d for d in folders if d not in (".", s.dir) and s.dir == "."]
    if s.runner == "image" or s.declared:
        return bool(code)  # may use anything
    if s.dir != ".":
        return any(f.startswith((s.dir + "/", "tests/")) for f in code)  # its tests may be the repository's
    return any(not any(f.startswith(d + "/") for d in others) for f in code)


def _on_a_mac(s: Suite) -> bool:
    return (s.runner or "").startswith("iphone-") and "mac" in s.devices


def limit(s: Suite, t: int, known: float) -> int:
    """Seconds a job may take: three times what it took lately. Compiled code gets no less than a build
    without a cache may need, whatever the last ones took with one."""
    unknown = UNKNOWN_LIMIT_S[t] * (2 if s.runner in ("ctest", "fuzz", "bench") or "mac" in s.devices else 1)
    if not known or s.runner in COMPILED:
        return round(max(unknown, known))
    return round(max(optimize.JOB_FLOOR_S * t, known))


def plan(root: Path, mode: str, history: dict[str, optimize.TestHistory] | None = None,
         backends: dict | None = None, trusted: bool = True, changed: list[str] | None = None, seconds: dict[str, float] | None = None,
         one: str | None = None, only: list[str] | None = None, before_merge: bool = False, works: dict[str, float] | None = None, nothing: bool = False) -> dict:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    where = backends_.load(backends)
    cfg = config.load(root)
    history = history or {}
    suites = discover.suites(root, cfg)
    folders = {s.dir for s in suites.values()}
    wanted: dict[str, list[str]] = {}  # the suites asked for, each with the systems it is wanted on (none: its first)
    for each in filter(None, (x.strip() for x in (one or "").split(","))):
        asked, _, on = each.partition("@")
        if asked not in suites:
            raise config.ConfigError([f"no suite is named {asked}; there are {', '.join(sorted(suites))}"])
        if on and on not in (systems(suites[asked], "nightly") if suites[asked].runner != "image" else platforms(root, suites[asked], "nightly")):
            raise config.ConfigError([f"{asked} does not run on {on}"])
        wanted.setdefault(asked, []).extend([on] if on else [])
    if wanted:
        suites = {n: s for n, s in suites.items() if n in wanted}
    without = cfg.release.get("without", [])
    if gone := [n for n in without if not wanted and n not in suites]:
        raise config.ConfigError([f"release.without: no suite is named {n}" for n in gone])
    if mode == "release":  # (GitHub may have no Mac for hours: what needs one is the night's, and no release waits for it)
        suites = {n: s for n, s in suites.items() if "mac" not in s.devices and n not in without}
    seconds = seconds or {}  # what a job of each suite took lately, its build with it
    jobs: list[dict] = []
    skipped: list[str] = []
    for name in sorted(suites):
        s = suites[name]
        if not runs_in(s, mode, before_merge):
            continue
        if nothing and not touched(s, [], folders, cfg.iphone):  # the change is standards' own
            skipped.append(name)
            continue
        if changed is not None and (mode == "pr" or _on_a_mac(s) and mode == "main") and not touched(s, changed, folders, cfg.iphone):
            skipped.append(name)
            continue
        t = tier(s)
        own = {k.removeprefix(f"{name}::"): v for k, v in history.items() if k.startswith(f"{name}::")}
        n = optimize.shards(own, TIERS[t], MAX_JOBS_PER_SUITE, work=(works or {}).get(name, 0)) if s.runner in SHARDED else 1
        known = sum(optimize.percentile(h.durations, 90) for h in own.values() if h.durations)
        lately = seconds.get(name, 0) if known or not own else 0  # (one that never passed says nothing of how long it takes)
        if s.runner in SHARDED and not known:
            n = first_guess(root, s)
        if only:
            n = 1
        for system in wanted.get(name) or (systems(s, mode) if s.runner != "image" else platforms(root, s, mode)):
            for i in range(1, n + 1):
                job = {
                    "id": name + (f"-{system}" if system else "") + (f"-{i}of{n}" if n > 1 else ""),
                    "suite": name, "runner": s.runner, "dir": s.dir, "tier": t, "system": system, "shard": [i, n],
                    "limit_s": limit(s, t, 3 * max(known / n, lately)),
                    "needs": s.needs, "services": s.services, "machines": s.machines, "devices": s.devices,
                    "run": s.run, "release": (s.release or {}).get("packages", []) if s.release else None, "container": bool(s.container or s.builds and s.builds_in), "builds": [b.get("script", "") for b in s.builds.values()],
                }
                if only:
                    job["only"] = only
                job["backend"] = backends_.choose(job, where, trusted)
                job["runs_on"] = backends_.runs_on(job, job["backend"], where)
                job["fallback"] = backends_.fallback(job)
                jobs.append(job)
    # Tier 1 first: when runners are few, what fails fast starts first.
    jobs.sort(key=lambda j: (j["tier"], j["id"]))
    return {
        "version": PLAN_VERSION,
        "mode": mode,
        "builds": cfg.builds,
        "jobs": jobs,
        "not_touched": skipped,
        "targets_s": {str(t): s for t, s in TIERS.items()},
        "never_quarantine": sorted({f"{n}::{x}" for n, s in suites.items() for x in s.never_quarantine}),
        "capacity": {"self-hosted": where.self_hosted.jobs} if where.self_hosted else {},
    }

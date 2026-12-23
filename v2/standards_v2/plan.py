"""A run's plan: tiers of jobs, each with the tests it runs and its time limit (docs/v2/spec.md § 5, § 6).

    plan(root, mode, tests=…, history=…, backends=…, trusted=…) -> dict

`tests` maps a suite to its test names, as its runner's adapter lists them (Phase 1); a suite
without a list is one job that runs everything. `history` maps a test (`suite::name`) to its
`optimize.TestHistory`. `backends` is standard.toml's `[ci.backends]`; `trusted` is false for a
fork's or a stranger's pull request, whose jobs never leave GitHub-hosted runners. The plan is JSON, read by the workflow's matrices and by `standards run`.
"""

from __future__ import annotations

from pathlib import Path

from . import backends as backends_
from . import config
from . import discover
from . import optimize
from .config import Suite

PLAN_VERSION = 1
MODES = ("pr", "main", "nightly", "release")
TIERS = {1: 5 * 60, 2: 15 * 60, 3: 30 * 60}  # target seconds; standards' settings (standard.toml)
MAX_JOBS_PER_SUITE = 8
QUICK = {"hygiene", "secrets", "sync", "rust-lint", "rust-deny", "go-lint", "js-lint", "python-lint"}


def tier(s: Suite) -> int:
    """1: lint and unit; 2: services, devices, browsers, benches; 3: machines and scenarios."""
    if s.machines or s.scenario:
        return 3
    if s.services or s.devices or s.budgets or s.runner == "playwright" or s.name == "image":
        return 2
    return 1


def runs_in(s: Suite, mode: str) -> bool:
    """A suite marked nightly-only (`nightly = true`) runs on main and nightly, not on a PR."""
    return not (s.nightly is True and mode == "pr")


def systems(s: Suite, mode: str) -> list[str | None]:
    """The systems a suite runs on: its matrix outside PRs, the first system on a PR."""
    if isinstance(s.nightly, dict) and s.nightly.get("systems"):
        all_ = list(s.nightly["systems"])
        return all_ if mode != "pr" else all_[:1]
    return [None]


def plan(root: Path, mode: str, tests: dict[str, list[str]] | None = None,
         history: dict[str, optimize.TestHistory] | None = None,
         backends: dict | None = None, trusted: bool = True) -> dict:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    where = backends_.load(backends)
    cfg = config.load(root)
    tests = tests or {}
    history = history or {}
    suites = discover.suites(root, cfg)
    tiers: dict[int, list[dict]] = {t: [] for t in TIERS}
    for name in sorted(suites):
        s = suites[name]
        if not runs_in(s, mode):
            continue
        t = 1 if name in QUICK else tier(s)
        target = TIERS[t]
        for system in systems(s, mode):
            suffix = f"-{system}" if system else ""
            listed = tests.get(name)
            if listed:
                h = {x.removeprefix(f"{name}::"): v for x, v in history.items() if x.startswith(f"{name}::")}
                groups = optimize.split(listed, h, target, MAX_JOBS_PER_SUITE)
            else:
                groups, h = [[]], {}
            for i, group in enumerate(groups):
                part = f"-{i + 1}of{len(groups)}" if len(groups) > 1 else ""
                tiers[t].append({
                    "id": f"{name}{suffix}{part}",
                    "suite": name,
                    "runner": s.runner,
                    "system": system,
                    "tests": group,
                    "limit_s": round(optimize.job_limit(group, h)) if group else TIERS[t] * 2,
                    "test_limits_s": {x: round(optimize.test_limit(x, h)) for x in group},
                    "needs": s.needs,
                    "services": s.services,
                    "machines": s.machines,
                    "devices": s.devices,
                    "scenario": s.scenario,
                    "run": s.run,
                    "quarantine_exempt": s.never_quarantine,
                })
                job = tiers[t][-1]
                job["backend"] = backends_.choose(job, where, trusted)
                job["runs_on"] = backends_.runs_on(job, job["backend"], where)
                job["fallback"] = backends_.fallback(job)
    return {
        "version": PLAN_VERSION,
        "mode": mode,
        "builds": cfg.builds,
        "capacity": {"self-hosted": where.self_hosted.jobs} if where.self_hosted else {},
        "tiers": [{"tier": t, "target_s": TIERS[t], "jobs": jobs} for t, jobs in tiers.items() if jobs],
        "release": cfg.release if mode == "release" else {},
        "deploy": cfg.deploy if mode == "main" else {},
    }

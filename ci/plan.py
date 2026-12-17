#!/usr/bin/env python3
"""Plan a pipeline run from tests/ci.toml (or from what the repository looks like).

Reads the repository in the current directory and prints, as JSON, the jobs a run must start:
stages grouped into dependency levels, the release to publish, the deployments to make.
The format of tests/ci.toml is documented in README.md (section "tests/ci.toml").

    plan.py --mode ci|nightly|release|deploy [--ref REF] [--changed FILE] [--out FILE]

It also checks that the tests and the configuration agree (the "sync" check) and exits 1 with
GitHub annotations when they do not, so a test that CI would never run fails the build.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

CONFIG = Path("tests/ci.toml")
MAX_LEVELS = 5
MODES = ("ci", "nightly", "release", "deploy")
TRIGGERS = ("pr", "main", "nightly", "release", "deploy")
SETUPS = ("go", "rust", "node", "pnpm", "python", "zig", "qemu", "buildx", "docker", "ghcr")
DEFAULT_RUNNER = "ubuntu-24.04"

# What counts as a test file when tests/ci.toml does not say ([sync] test-files).
TEST_FILE_PATTERNS = [
    "**/*.test.*", "**/*.spec.*", "**/*_test.go", "**/test_*.py", "**/*_test.py",
    "**/*.bats", "tests/*.rs", "tests/**/tests/*.rs",
    # a test binary of several files (tests/suite/main.rs and its modules: one link instead of one
    # per file); its modules are covered with it
    "tests/*/main.rs",
]
# Never test files, wherever they are.
NOT_TEST_FILES = ["**/fixtures/**", "**/testdata/**", "**/node_modules/**", "**/__snapshots__/**"]


class PlanError(Exception):
    """A problem with tests/ci.toml. Each one becomes an annotation."""


# ---------------------------------------------------------------------------------------------
# Globs

def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """`**` crosses directories, `*` and `?` do not, `{a,b}` alternates."""
    i, out = 0, []
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "{":
            end = pattern.index("}", i)
            out.append("(?:" + "|".join(re.escape(p) for p in pattern[i + 1:end].split(",")) + ")")
            i = end + 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(path: str, patterns: list[str]) -> bool:
    return any(glob_to_regex(p).match(path) for p in patterns)


def tracked_files(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
        return [line for line in out.stdout.splitlines() if line]
    except (OSError, subprocess.CalledProcessError):
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts)


# ---------------------------------------------------------------------------------------------
# Autodetection: the stages a repository gets without tests/ci.toml

def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def node_runner(root: Path) -> str:
    if (root / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (root / "yarn.lock").exists():
        return "yarn"
    return "npm"


def detect(root: Path, files: list[str]) -> dict:
    """A configuration for a repository that has none, from its manifests."""
    stages: list[dict] = []
    quick: list[str] = []
    static_run: list[str] = []
    static_setup: set[str] = set()
    static_before: list[str] = []

    if (root / "Cargo.toml").exists():
        static_setup.add("rust")
        static_run += ["cargo fmt --all --check", "cargo clippy --workspace --all-targets --locked -- -D warnings"]
        quick += ["cargo fmt --all --check", "cargo clippy --workspace --all-targets -- -D warnings"]
        stages.append({"name": "rust", "setup": ["rust"], "run": "cargo test --workspace --locked",
                       "covers": ["tests/**/*.rs"]})
    if (root / "go.mod").exists():
        static_setup.add("go")
        static_run += ['test -z "$(gofmt -l .)" || { gofmt -l .; exit 1; }', "go vet ./..."]
        quick += ['test -z "$(gofmt -l .)"', "go vet ./..."]
        stages.append({"name": "go", "setup": ["go"], "run": "go test ./...",
                       "covers": ["**/*_test.go"]})
    pkg = read_json(root / "package.json")
    if pkg:
        runner = node_runner(root)
        static_setup |= {"node", runner} if runner == "pnpm" else {"node"}
        scripts = pkg.get("scripts", {})
        install = {"pnpm": "pnpm install --frozen-lockfile", "yarn": "yarn install --frozen-lockfile",
                   "npm": "npm ci"}[runner]
        run = "npm run" if runner == "npm" else runner
        checks = [f"{run} {s}" for s in ("format:check", "lint", "typecheck", "check") if s in scripts]
        static_before.append(install)  # setup, not a finding: keep-going does not run past it
        static_run += checks
        quick += checks
        if "test" in scripts:
            stages.append({"name": "test", "setup": sorted({"node", runner} - {"npm", "yarn"}),
                           "run": [install, f"{run} test"],
                           "covers": ["tests/**/*.{test,spec}.*"]})
    if (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
        static_setup.add("python")
        stages.append({"name": "python", "setup": ["python"],
                       "run": ["python3 -m pip install -q -e . pytest 2>/dev/null || python3 -m pip install -q -r requirements.txt pytest",
                               "python3 -m pytest tests"],
                       "covers": ["tests/**/test_*.py", "tests/**/*_test.py"]})
    if (root / "tests/run.sh").exists() and not any(s.get("covers") for s in stages):
        stages.append({"name": "test", "run": "tests/run.sh", "covers": ["tests/**"]})
    if (root / "Dockerfile").exists():
        stages.append({"name": "docker", "setup": ["buildx"], "run": "docker buildx build --load -t ci-image .",
                       "retry": 0})
    if static_run:
        stages.insert(0, {"name": "static", "setup": sorted(static_setup), "before": static_before, "run": static_run,
                          "retry": 0, "keep-going": True})
    return {"version": 1, "quick": {"run": quick}, "stage": stages, "autodetected": True}


# ---------------------------------------------------------------------------------------------
# Configuration

def as_list(value, where: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    raise PlanError(f"{where}: expected a string or a list")


def load(root: Path, files: list[str]) -> dict:
    path = root / CONFIG
    if not path.exists():
        return detect(root, files)
    try:
        cfg = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise PlanError(f"{CONFIG}: {e}") from e
    if cfg.get("version", 1) != 1:
        raise PlanError(f"{CONFIG}: version must be 1")
    return cfg


STAGE_KEYS = {
    "name", "run", "setup", "tools", "apt", "env", "secrets", "runs-on", "timeout", "retry", "needs",
    "covers", "on", "paths", "matrix", "matrix-from", "upload", "download", "on-failure", "before",
    "environment", "url", "working-directory", "node-version-file", "package-json", "go-version-file",
    "fetch-depth", "reset", "keep-going", "cache", "services",
}


def normalize_stage(raw: dict, defaults: dict, idx: int) -> dict:
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name or ""):
        raise PlanError(f"stage #{idx + 1}: name must be lower-case letters, digits, '.', '_' or '-'")
    unknown = set(raw) - STAGE_KEYS
    if unknown:
        raise PlanError(f"stage {name}: unknown key(s) {', '.join(sorted(unknown))}")
    merged = {**defaults, **raw}
    stage = {
        "name": name,
        "run": as_list(merged.get("run"), f"stage {name}.run"),
        "before": as_list(merged.get("before"), f"stage {name}.before"),
        "on-failure": as_list(merged.get("on-failure"), f"stage {name}.on-failure"),
        # Run first in the reset before a retry, for state the pipeline cannot see (run_stage.Slate).
        "reset": as_list(merged.get("reset"), f"stage {name}.reset"),
        "setup": sorted(set(as_list(merged.get("setup"), f"stage {name}.setup"))),
        "tools": as_list(merged.get("tools"), f"stage {name}.tools"),
        "apt": as_list(merged.get("apt"), f"stage {name}.apt"),
        "env": {str(k): str(v) for k, v in (merged.get("env") or {}).items()},
        "secrets": as_list(merged.get("secrets"), f"stage {name}.secrets"),
        "runs-on": merged.get("runs-on", DEFAULT_RUNNER),
        "timeout": int(merged.get("timeout", 20)),
        # Commits to check out: 1 (the default) is the commit under test, 0 is the whole history.
        "fetch-depth": int(merged.get("fetch-depth", 1)),
        "retry": int(merged.get("retry", 1)),
        # Every command of `run` runs, and each that failed is named (run_stage.attempt).
        "keep-going": bool(merged.get("keep-going", False)),
        # Paths kept between runs (a compiler cache, a downloaded browser): restored before the
        # stage, saved after it on the default branch, and left alone by the reset before a retry.
        "cache": as_list(merged.get("cache"), f"stage {name}.cache"),
        # Compose files whose services run beside the stage: started after `before`, their logs
        # said when it fails (run_stage.services_up).
        "services": as_list(merged.get("services"), f"stage {name}.services"),
        "needs": as_list(raw.get("needs"), f"stage {name}.needs"),
        "covers": as_list(raw.get("covers"), f"stage {name}.covers"),
        "on": as_list(merged.get("on", ["pr", "main"]), f"stage {name}.on"),
        "paths": as_list(raw.get("paths"), f"stage {name}.paths"),
        "upload": raw.get("upload", []),
        "download": as_list(raw.get("download"), f"stage {name}.download"),
        "environment": raw.get("environment", ""),
        "url": raw.get("url", ""),
        "working-directory": merged.get("working-directory", "."),
        "node-version-file": merged.get("node-version-file", ""),
        "package-json": merged.get("package-json", ""),
        "go-version-file": merged.get("go-version-file", "go.mod"),
        "matrix": raw.get("matrix"),
        "matrix-from": raw.get("matrix-from"),
    }
    if not stage["run"]:
        raise PlanError(f"stage {name}: run is empty")
    for s in stage["setup"]:
        if s not in SETUPS:
            raise PlanError(f"stage {name}: unknown setup '{s}' (one of {', '.join(SETUPS)})")
    for t in stage["on"]:
        if t not in TRIGGERS:
            raise PlanError(f"stage {name}: unknown trigger '{t}' in on (one of {', '.join(TRIGGERS)})")
    if not 0 <= stage["retry"] <= 2:
        raise PlanError(f"stage {name}: retry must be 0, 1 or 2")
    if stage["reset"] and stage["retry"] == 0 and "reset" in raw:
        raise PlanError(f"stage {name}: reset runs only before a retry, and retry is 0")
    if isinstance(stage["upload"], dict):
        stage["upload"] = [stage["upload"]]
    for u in stage["upload"]:
        if not isinstance(u, dict) or "name" not in u or "path" not in u:
            raise PlanError(f"stage {name}: each upload needs name and path")
        u["path"] = as_list(u["path"], f"stage {name}.upload.path")
        u["path_text"] = "\n".join(u["path"])  # what actions/upload-artifact takes
        u.setdefault("when", "success")
        u.setdefault("retention", 7)
        if u["when"] not in ("success", "failure", "always"):
            raise PlanError(f"stage {name}: upload.when is success, failure or always")
    if len(stage["upload"]) > 3 or len(stage["download"]) > 3:
        raise PlanError(f"stage {name}: at most 3 uploads and 3 downloads")
    stage["cache_text"] = "\n".join(stage["cache"])
    for c in stage["cache"]:
        if c.startswith("/") or ".." in Path(c).parts:
            raise PlanError(f"stage {name}: cache paths are inside the checkout ({c})")
    for f in stage["services"]:
        if f.startswith("/") or ".." in Path(f).parts:
            raise PlanError(f"stage {name}: services are compose files inside the checkout ({f})")
    if "deploy" in stage["on"] and not stage["environment"]:
        raise PlanError(f"stage {name}: a deploy stage needs an environment")
    return stage


def resolve_toolchain_files(stage: dict, root: Path) -> None:
    """Fill in where each toolchain's version is pinned, so setup steps need no logic."""
    wd = root / stage["working-directory"]
    if "rust" in stage["setup"]:
        stage["cargo-workspaces"] = cargo_workspaces(root)
    if "node" in stage["setup"] and not stage["node-version-file"]:
        for cand in (".node-version", ".nvmrc", ".tool-versions"):
            for base in (wd, root):
                if (base / cand).exists():
                    stage["node-version-file"] = str((base / cand).relative_to(root))
                    break
            if stage["node-version-file"]:
                break
        else:
            stage["node-version-file"] = "package.json"
    if "pnpm" in stage["setup"] and not stage["package-json"]:
        for cand in (wd / "package.json", root / "package.json", root / "web/package.json"):
            if cand.exists() and "pnpm" in read_json(cand).get("packageManager", "pnpm"):
                stage["package-json"] = str(cand.relative_to(root))
                break
        else:
            stage["package-json"] = "package.json"
    if "pnpm" in stage["setup"]:
        lock = Path(stage["package-json"]).parent / "pnpm-lock.yaml"
        stage["pnpm-lock"] = str(lock) if (root / lock).exists() else "pnpm-lock.yaml"


def cargo_workspaces(root: Path) -> str:
    """rust-cache's `workspaces`: every directory with a Cargo.lock, as `dir -> target`. Its
    default is the repository's root only, which cached nothing for a repository whose Rust
    lives in a directory (compiler-ui's typed-python-compiler/ and wasm/: 1 KB caches, every
    build from cold)."""
    dirs = sorted({str(Path(f).parent) for f in tracked_files(root) if Path(f).name == "Cargo.lock"
                   and not any(part in ("vendor", "node_modules", "reference") for part in Path(f).parts)})
    return "\n".join(f"{d} -> target" for d in dirs) or ". -> target"


def expand_matrix(stage: dict, root: Path) -> list[dict]:
    """One job per matrix entry. `{matrix.x}` in strings is replaced; MATRIX_X is exported too."""
    entries: list[dict] = []
    m = stage.get("matrix")
    if m:
        if isinstance(m, dict) and "include" in m:
            entries = list(m["include"])
        elif isinstance(m, dict):
            entries = [{}]
            for key, values in m.items():
                entries = [{**e, key: v} for e in entries for v in as_list(values, f"matrix.{key}")]
        else:
            raise PlanError(f"stage {stage['name']}: matrix is a table of lists or {{ include = [...] }}")
    mf = stage.get("matrix-from")
    if mf:
        try:
            text = (root / mf["file"]).read_text()
        except (OSError, KeyError, TypeError) as e:
            raise PlanError(f"stage {stage['name']}: matrix-from needs a readable file ({e})") from e
        if mf.get("after"):
            pos = text.find(mf["after"])
            text = text[pos:] if pos >= 0 else ""
        found = list(dict.fromkeys(re.findall(mf.get("regex", r"name:\s*[\"']([^\"']+)"), text)))
        if not found:
            raise PlanError(f"stage {stage['name']}: matrix-from found nothing in {mf['file']}")
        entries = [{**e, mf.get("key", "value"): v} for e in (entries or [{}]) for v in found]
    if not entries:
        return [dict(stage, id=stage["name"], label=stage["name"], vars={})]

    def sub(value, vars_):
        if isinstance(value, str):
            return re.sub(r"\{matrix\.([A-Za-z0-9_-]+)\}", lambda mo: str(vars_.get(mo.group(1), "")), value)
        if isinstance(value, list):
            return [sub(v, vars_) for v in value]
        if isinstance(value, dict):
            return {k: sub(v, vars_) for k, v in value.items()}
        return value

    jobs = []
    for e in entries:
        vars_ = {str(k): str(v) for k, v in e.items()}
        job = sub({k: v for k, v in stage.items() if k not in ("matrix", "matrix-from")}, vars_)
        label = f"{stage['name']} ({', '.join(vars_.values())})"
        job.update(id=re.sub(r"[^a-z0-9._-]+", "-", label.lower()).strip("-"), label=label, vars=vars_)
        job["env"] = {**job["env"], **{f"MATRIX_{k.upper().replace('-', '_')}": v for k, v in vars_.items()}}
        jobs.append(job)
    return jobs


# ---------------------------------------------------------------------------------------------
# The sync check: tests/ and tests/ci.toml agree

def sync_problems(cfg: dict, stages: list[dict], files: list[str]) -> list[tuple[str, str]]:
    """(file, message) pairs. An empty list means every test is run and every glob finds tests."""
    if cfg.get("autodetected"):
        return []
    sync = cfg.get("sync", {})
    test_patterns = as_list(sync.get("test-files"), "sync.test-files") or TEST_FILE_PATTERNS
    ignore = NOT_TEST_FILES + as_list(sync.get("ignore"), "sync.ignore")
    allowed_outside = as_list(sync.get("allow-outside"), "sync.allow-outside")
    covers = [(s["name"], c) for s in stages for c in s["covers"]]
    problems = []

    tests = [f for f in files if matches(f, test_patterns) and not matches(f, ignore)]
    for f in tests:
        if not f.startswith("tests/") and not matches(f, allowed_outside):
            problems.append((f, "Test file outside tests/: move it into tests/, or list it in [sync] allow-outside."))
        elif f.startswith("tests/") and not any(matches(f, [c]) for _, c in covers):
            problems.append((f, "No CI stage runs this test: add a glob that matches it to a stage's covers in tests/ci.toml."))
    for name, c in covers:
        if not any(matches(f, [c]) for f in files):
            problems.append((str(CONFIG), f"Stage {name} covers '{c}', which matches no file: remove it or fix the glob."))
    if not covers and tests:
        problems.append((str(CONFIG), "No stage declares covers, so CI cannot show that the tests in tests/ are run."))
    return problems


# ---------------------------------------------------------------------------------------------
# Levels and the plan

def levels_of(jobs: list[dict], stage_names: set[str]) -> list[list[dict]]:
    by_stage: dict[str, list[dict]] = {}
    for j in jobs:
        by_stage.setdefault(j["name"], []).append(j)
    level: dict[str, int] = {}

    def depth(name: str, seen: tuple[str, ...]) -> int:
        if name in seen:
            raise PlanError(f"stage {name}: needs form a cycle ({' -> '.join(seen + (name,))})")
        if name in level:
            return level[name]
        needs = by_stage[name][0]["needs"]
        d = 0
        for n in needs:
            if n not in by_stage:
                if n in stage_names:
                    continue  # needs a stage this mode does not run: not a dependency here
                raise PlanError(f"stage {name}: needs unknown stage '{n}'")
            d = max(d, depth(n, seen + (name,)) + 1)
        level[name] = d
        return d

    for name in by_stage:
        depth(name, ())
    if level and max(level.values()) >= MAX_LEVELS:
        raise PlanError(f"needs are {max(level.values()) + 1} deep; at most {MAX_LEVELS} levels are supported")
    out: list[list[dict]] = [[] for _ in range(MAX_LEVELS)]
    for j in jobs:
        out[level[j["name"]]].append(j)
    return out


def selected(stage: dict, trigger: str, changed: list[str] | None) -> bool:
    if trigger not in stage["on"]:
        # A stage limited by paths also runs on a pull request that touches them.
        return trigger == "pr" and bool(stage["paths"]) and changed is not None and \
            any(matches(f, stage["paths"]) for f in changed)
    return True


def release_channel(cfg: dict, ref: str) -> dict | None:
    tag = ref.removeprefix("refs/tags/")
    for ch in cfg.get("release", []):
        if fnmatch.fnmatchcase(tag, ch.get("tag", "v*")):
            return {**ch, "tag-name": tag}
    return None


def version_of(root: Path, source: str) -> str:
    """The version a release tag must equal: Cargo.toml, package.json, or a command's output."""
    if source.endswith("Cargo.toml"):
        data = tomllib.loads((root / source).read_text())
        v = data.get("package", {}).get("version") or data.get("workspace", {}).get("package", {}).get("version")
        return str(v or "")
    if source.endswith("package.json"):
        return str(read_json(root / source).get("version", ""))
    return subprocess.run(source, shell=True, cwd=root, capture_output=True, text=True).stdout.strip()


def plan(root: Path, mode: str, ref: str = "", changed: list[str] | None = None, event: str = "") -> dict:
    files = tracked_files(root)
    cfg = load(root, files)
    defaults = cfg.get("defaults", {})
    raw_stages = cfg.get("stage", [])
    names = [s.get("name") for s in raw_stages]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise PlanError(f"duplicate stage name(s): {', '.join(sorted(dupes))}")
    stages = [normalize_stage(s, defaults, i) for i, s in enumerate(raw_stages)]
    for s in stages:
        resolve_toolchain_files(s, root)
        wd = root / (s.get("working-directory") or ".")
        for f in s["services"]:
            if not (wd / f).is_file():
                raise PlanError(f"stage {s['name']}: services file {f} is not in the repository")

    trigger = {"ci": "pr" if event == "pull_request" else "main"}.get(mode, mode)
    channel = None
    if mode == "release":
        channel = release_channel(cfg, ref)
        if channel is None:
            return {"mode": mode, "skip": f"no [[release]] in tests/ci.toml matches {ref}", **empty_plan()}
        wanted = set(as_list(channel.get("stages"), "release.stages"))
        after = set(as_list(channel.get("after"), "release.after"))
        unknown = (wanted | after) - {s["name"] for s in stages}
        if unknown:
            raise PlanError(f"release {channel['tag']}: unknown stage(s) {', '.join(sorted(unknown))}")
        chosen = [s for s in stages if s["name"] in wanted]
        post = [s for s in stages if s["name"] in after]
        vsrc = channel.get("version-from")
        if vsrc:
            want = re.sub(r"^[a-z-]*v", "", channel["tag-name"])  # v1.2.3, crates-v1.2.3 -> 1.2.3
            have = version_of(root, vsrc)
            if have != want and have != want.split("-")[0]:
                raise PlanError(f"tag {channel['tag-name']} does not match version {have} in {vsrc}")
    else:
        chosen = [s for s in stages if selected(s, trigger, changed) and "deploy" not in s["on"]]
        post = [s for s in stages if "deploy" in s["on"]] if mode in ("ci", "deploy") and event == "push" else []

    jobs = [j for s in chosen for j in expand_matrix(s, root)]
    post_jobs = [j for s in post for j in expand_matrix(s, root)]
    lv = levels_of(jobs, {s["name"] for s in stages})
    problems = sync_problems(cfg, stages, files) if mode == "ci" else []

    result = {
        "mode": mode,
        "skip": "" if jobs or post_jobs or channel else f"no stage runs on {trigger}",
        "autodetected": bool(cfg.get("autodetected")),
        "levels": [{"include": lvl} for lvl in lv],
        "has": [bool(lvl) for lvl in lv],
        "post": {"include": post_jobs},
        "has_post": bool(post_jobs),
        "stages": [j["id"] for j in jobs + post_jobs],
        "level_stages": [j["id"] for j in jobs],
        "sync": [{"file": f, "message": m} for f, m in problems],
        "quick": as_list(cfg.get("quick", {}).get("run"), "quick.run"),
        "release": None,
    }
    if channel:
        prerelease = "-" in re.sub(r"^[a-z-]*v", "", channel["tag-name"])
        version = re.sub(r"^[a-z-]*v", "", channel["tag-name"])
        images = []
        for img in channel.get("images", []):
            args = {k: str(v).replace("{tag}", channel["tag-name"]).replace("{version}", version)
                    for k, v in img.get("build-args", {}).items()}
            images.append({**img, "build-args": args})
        result["release"] = {
            "tag": channel["tag-name"],
            "version": version,
            "title": channel.get("title", "{repo} {tag}"),
            "github-release": bool(channel.get("github-release", True)),
            "assets": as_list(channel.get("assets"), "release.assets"),
            "artifacts": as_list(channel.get("artifacts"), "release.artifacts"),
            "notes": channel.get("notes", "generate"),
            "prerelease": prerelease,
            "latest": bool(channel.get("latest", True)) and not prerelease,
            "attest": bool(channel.get("attest", True)),
            "images": images,
            "draft": bool(channel.get("draft", False)),
        }
        result["skip"] = ""
    return result


def empty_plan() -> dict:
    return {"levels": [{"include": []}] * MAX_LEVELS, "has": [False] * MAX_LEVELS, "post": {"include": []},
            "has_post": False, "stages": [], "level_stages": [], "sync": [], "quick": [], "release": None, "autodetected": False}


def annotate(file: str, message: str, level: str = "error", title: str = "CI sync") -> None:
    print(f"::{level} file={file},title={title}::{message}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=MODES, default="ci")
    ap.add_argument("--ref", default=os.environ.get("GITHUB_REF", ""))
    ap.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    ap.add_argument("--changed", help="file listing the paths a pull request changed, one per line")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", help="write GitHub outputs here (default: $GITHUB_OUTPUT)")
    ap.add_argument("--check", action="store_true", help="only validate tests/ci.toml and the sync check")
    ap.add_argument("--sync-ok", action="store_true", help="exit 0 on sync problems (the gate reports them)")
    args = ap.parse_args(argv)

    changed = Path(args.changed).read_text().splitlines() if args.changed else None
    try:
        p = plan(Path(args.root), args.mode, args.ref, changed, args.event)
    except PlanError as e:
        annotate(str(CONFIG), str(e), title="tests/ci.toml")
        return 1

    for s in p["sync"]:
        annotate(s["file"], s["message"])
    if args.check:
        print(json.dumps({"stages": p["stages"], "sync": p["sync"]}, indent=2))
        return 1 if p["sync"] else 0

    out_path = args.out or os.environ.get("GITHUB_OUTPUT")
    lines = [f"plan={json.dumps(p, separators=(',', ':'))}", f"skip={p['skip']}", f"has_post={str(p['has_post']).lower()}"]
    lines += [f"l{i}={json.dumps(lvl, separators=(',', ':'))}" for i, lvl in enumerate(p["levels"])]
    lines += [f"has_l{i}={str(h).lower()}" for i, h in enumerate(p["has"])]
    lines += [f"post={json.dumps(p['post'], separators=(',', ':'))}"]
    lines += [f"release={json.dumps(p['release'] or {}, separators=(',', ':'))}", f"has_release={str(bool(p['release'])).lower()}"]
    if out_path:
        with open(out_path, "a") as fh:
            fh.write("\n".join(lines) + "\n")
    else:
        print(json.dumps(p, indent=2))

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            src = "autodetected (no tests/ci.toml)" if p["autodetected"] else "tests/ci.toml"
            fh.write(f"### Plan ({p['mode']}, from {src})\n\n")
            for i, lvl in enumerate(p["levels"]):
                if lvl["include"]:
                    fh.write(f"- level {i}: " + ", ".join(f"`{j['label']}`" for j in lvl["include"]) + "\n")
            if p["post"]["include"]:
                fh.write("- after: " + ", ".join(f"`{j['label']}`" for j in p["post"]["include"]) + "\n")
            if p["skip"]:
                fh.write(f"\nNothing to run: {p['skip']}.\n")
            if p["sync"]:
                fh.write("\n#### ❌ tests/ and tests/ci.toml disagree\n\n")
                fh.write("".join(f"- `{s['file']}`: {s['message']}\n" for s in p["sync"]))
    return 1 if p["sync"] and not args.sync_ok else 0


if __name__ == "__main__":
    sys.exit(main())

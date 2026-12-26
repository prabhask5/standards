"""The suites a repository has without saying so, found from its manifests (ARCHITECTURE.md § What it finds by itself).

A repository can hold several projects, each a folder with a manifest and a lockfile of its own (a
browser extension beside the app, a compiler beside its web page). Each is found by itself: the
root's suites have the plain names (`js-unit`), another's carry its folder (`js-unit-extension`).

A suite written in tests/ci.toml with the name of one found here adds to it: its keys win, and what
it leaves out (the runner above all) comes from what was found.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path

from .config import Config, Suite

# Suites every repository gets (ARCHITECTURE.md § What it finds by itself).
ALWAYS = ("hygiene", "secrets", "sync")
CONTAINED = {"ctest", "cmake-lint", "fuzz", "pytest", "command", "bench", "generated"}  # what runs in the repository's own image, where it has one
MANIFESTS = {"Cargo.lock": "Cargo.toml", "package-lock.json": "package.json", "pnpm-lock.yaml": "package.json", "go.mod": "go.mod",
             "pyproject.toml": "pyproject.toml", "CMakeLists.txt": "CMakeLists.txt", "Cargo.toml": "Cargo.toml", "package.json": "package.json"}
# Folders whose manifests are test data or somebody else's code, not projects of the repository.
NOT_OURS = re.compile(r"(^|/)(node_modules|fixtures|testdata|examples|templates|tests|vendor|third_party|reference|target|dist|build)(/|$)")


IMAGE_FILES = ("tests/image.toml", "image.toml")  # what to ask of an image; the second beside a Dockerfile in a folder of its own


def image_file(folder: Path) -> str | None:
    return next((f for f in IMAGE_FILES if (folder / f).is_file()), None)


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _files(root: Path) -> list[str]:
    got = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True)
    names = [x for x in got.stdout.split("\0") if x]
    return names or [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


def projects(root: Path) -> list[tuple[str, str]]:
    """(folder, manifest) of every project: the root's manifests, and any folder with a lockfile (or a
    go.mod) of its own."""
    out: list[tuple[str, str]] = []
    for f in sorted(_files(root), key=lambda x: (x.count("/"), x)):
        folder, _, name = f.rpartition("/")
        manifest = MANIFESTS.get(name)
        if not manifest or NOT_OURS.search(folder):
            continue
        locked = name in ("Cargo.lock", "package-lock.json", "pnpm-lock.yaml", "go.mod")
        entry = (folder or ".", manifest)
        if (folder == "" or locked) and entry not in out and (root / folder / manifest).is_file():
            out.append(entry)
    return out


def _slug(folder: str) -> str:
    return "" if folder == "." else "-" + re.sub(r"[^a-z0-9]+", "-", folder.lower()).strip("-")


def found(root: Path) -> list[Suite]:
    """Every suite the manifests show, in a stable order."""
    out: list[Suite] = [Suite(name=n, runner=n, declared=False) for n in ALWAYS]

    def add(name: str, runner: str, folder: str = ".", **kw) -> None:
        out.append(Suite(name=(name + _slug(folder))[:40].rstrip("-"), runner=runner, declared=False, dir=folder, **kw))

    here = projects(root)
    for folder, manifest in here:
        at = root / folder
        if manifest == "Cargo.toml":
            add("rust-lint", "rust-lint", folder)
            add("rust-deny", "cargo-deny", folder)
            add("rust-unit", "nextest", folder)
        elif manifest == "go.mod":
            add("go-lint", "go-lint", folder)
            add("go-unit", "go", folder)
            if (at / "go.sum").is_file():
                add("go-vuln", "go-vuln", folder)
        elif manifest == "package.json":
            pkg = _json(at / "package.json")
            scripts = pkg.get("scripts", {})
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if any(k in scripts for k in ("lint", "format:check", "typecheck", "check", "build")):
                add("js-lint", "package-scripts", folder)
            tests = scripts.get("test", "") + " " + scripts.get("test:unit", "")
            if "vitest" in deps:
                add("js-unit", "vitest", folder)
            elif "jest" in deps:
                add("js-unit", "jest", folder)
            elif "node --test" in tests:
                add("js-unit", "node-test", folder)
            if "@playwright/test" in deps or any((at / n).is_file() for n in ("playwright.config.ts", "playwright.config.js", "tests/playwright.config.ts")):
                add("e2e", "playwright", folder)
        elif manifest == "pyproject.toml":
            add("python-lint", "ruff", folder)
            text = (at / "pyproject.toml").read_text()
            add("python-unit", "pytest" if "pytest" in text or (at / "tests" / "conftest.py").is_file() else "unittest", folder)
        elif manifest == "CMakeLists.txt":
            add("cmake-lint", "cmake-lint", folder)
            add("cmake-unit", "ctest", folder)
    if (root / "tests").is_dir() and any((root / "tests").glob("test_*.py")) and not any(s.name == "python-unit" for s in out):
        pytest = any("import pytest" in p.read_text(errors="replace") for p in (root / "tests").glob("*.py"))
        add("python-unit", "pytest" if pytest else "unittest")
    # Tests of plain Node scripts, in a repository with no package.json to say so.
    if not (root / "package.json").is_file() and any((root / "tests").glob("*.test.*js")):
        add("js-unit", "node-test")
    # The root's Dockerfile, and any in a folder that is a project of its own or says what to ask of it.
    for f in sorted(_files(root), key=lambda x: (x.count("/"), x)):
        folder, _, name = f.rpartition("/")
        if name == "Dockerfile" and not NOT_OURS.search(folder) and (not folder or image_file(root / folder) or any(d == folder for d, _ in here)):
            add("image", "image", folder or ".")
    return out


def _iphone(app) -> list[Suite]:
    """Those of an iPhone app, by the folders it has. What has no screen is tried on Linux; the rest shares a Mac."""
    has = lambda folder: any((app.ios / folder).rglob("*.swift"))
    names = ["iphone-lint", *(["iphone-core"] if app.core else []), "iphone-build", *(["iphone-unit"] if has("Tests/App") else []),
             *(["iphone-ui"] if has("Tests/Screens") else []), "iphone-look", "iphone-budgets"]
    return [Suite(name=n, runner=n, declared=False, devices=[] if n in ("iphone-lint", "iphone-core") else ["mac"]) for n in names]


FIELDS = ("tests", "services", "machines", "devices", "needs", "never_quarantine", "projects")


def suites(root: Path, cfg: Config) -> dict[str, Suite]:
    """The repository's suites: what was found, with what tests/ci.toml says on top."""
    result = {s.name: s for s in found(root)}
    if cfg.iphone:
        result.update((s.name, s) for s in _iphone(cfg.iphone))
    if cfg.generated:
        result["generated"] = Suite(name="generated", runner="generated", generated=cfg.generated, dir=cfg.generated_in)
    for name, declared in cfg.suites.items():
        base = result.get(name)
        if base is None:
            runner = declared.runner or ("scenario" if isinstance(declared.machines, str) else "bench" if declared.budgets else "command" if declared.run else _runner_for(root, declared, result))
            result[name] = replace(declared, runner=runner)
            continue
        merged = replace(base, declared=True)
        for f in FIELDS:
            if getattr(declared, f):
                setattr(merged, f, getattr(declared, f))
        for f in ("budgets", "run", "runner", "script", "preset"):
            if getattr(declared, f):
                setattr(merged, f, getattr(declared, f))
        if declared.container is not None:
            merged.container = declared.container
        if declared.nightly:
            merged.nightly = declared.nightly
        result[name] = merged
    for s in result.values():
        if cfg.container and s.container is None and s.runner in CONTAINED:
            s.container = cfg.container
        s.builds_in = cfg.container
        s.builds = {n.removeprefix("build:"): cfg.builds[n.removeprefix("build:")] for n in s.needs if n != "release"}
        s.release = cfg.release if "release" in s.needs else None
    return result


def _runner_for(root: Path, suite: Suite, others: dict[str, Suite]) -> str | None:
    """The runner of a declared suite: the one its script starts, else the language's own."""
    if suite.script:
        text = _json(root / suite.dir / "package.json").get("scripts", {}).get(suite.script, "")
        for word, runner in (("playwright", "playwright"), ("vitest", "vitest"), ("jest", "jest"), ("node --test", "node-test")):
            if word in text:
                return runner
    for key in ("rust-unit", "go-unit", "js-unit", "python-unit", "cmake-unit"):
        if key in others:
            return others[key].runner
    return None

"""The suites a repository has without saying so, found from its manifests (docs/v2/spec.md § 3.4).

A suite written in tests/ci.toml with the same name as one found here adds to it: its keys win,
and what it leaves out (the runner above all) comes from what was found.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import replace
from pathlib import Path

from .config import Config, Suite

# Suites every repository gets (docs/v2/spec.md § 3.4, last paragraph).
ALWAYS = ("hygiene", "secrets", "sync")


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _first(root: Path, names: list[str]) -> bool:
    return any((root / n).exists() for n in names)


def found(root: Path) -> list[Suite]:
    """Every suite the manifests show, in a stable order."""
    out: list[Suite] = [Suite(name=n, runner=n, declared=False) for n in ALWAYS]

    def add(name: str, runner: str, **kw) -> None:
        out.append(Suite(name=name, runner=runner, declared=False, **kw))

    if (root / "Cargo.toml").is_file():
        add("rust-lint", "rust-lint")
        add("rust-deny", "cargo-deny")
        add("rust-unit", "nextest")
    if (root / "go.mod").is_file():
        add("go-lint", "go-lint")
        add("go-unit", "go")
    pkg = root / "package.json"
    if pkg.is_file():
        scripts = _json(pkg).get("scripts", {})
        deps = {**_json(pkg).get("dependencies", {}), **_json(pkg).get("devDependencies", {})}
        if any(k in scripts for k in ("lint", "format:check", "typecheck", "check")):
            add("js-lint", "package-scripts")
        if "vitest" in deps:
            add("js-unit", "vitest")
        elif "jest" in deps:
            add("js-unit", "jest")
        elif scripts.get("test", "").startswith("node --test"):
            add("js-unit", "node-test")
        if "@playwright/test" in deps or _first(root, ["playwright.config.ts", "playwright.config.js", "tests/playwright.config.ts"]):
            add("e2e", "playwright", devices=["browser:chromium"])
    py = root / "pyproject.toml"
    if py.is_file():
        add("python-lint", "ruff")
        if "pytest" in json.dumps(_toml(py)) or (root / "tests" / "conftest.py").is_file():
            add("python-unit", "pytest")
        else:
            add("python-unit", "unittest")
    elif any((root / "tests").glob("test_*.py")):
        add("python-unit", "unittest")
    if (root / "CMakeLists.txt").is_file():
        add("cmake-unit", "ctest")
    if (root / "Dockerfile").is_file():
        add("image", "image")
    return out


def suites(root: Path, cfg: Config) -> dict[str, Suite]:
    """The repository's suites: what was found, with what tests/ci.toml says on top."""
    result = {s.name: s for s in found(root)}
    for name, declared in cfg.suites.items():
        base = result.get(name)
        if base is None:
            if not (declared.scenario or declared.run):
                # a declared suite with neither needs a runner: the runner of the suite of its language
                declared = replace(declared, runner=declared.runner or _runner_for(declared, result))
            result[name] = declared
            continue
        merged = replace(base, declared=True)
        for f in ("tests", "services", "machines", "devices", "needs", "never_quarantine"):
            if getattr(declared, f):
                setattr(merged, f, getattr(declared, f))
        for f in ("scenario", "budgets", "run", "runner"):
            if getattr(declared, f):
                setattr(merged, f, getattr(declared, f))
        if declared.nightly:
            merged.nightly = declared.nightly
        result[name] = merged
    return result


def _runner_for(suite: Suite, found_suites: dict[str, Suite]) -> str | None:
    """A declared suite of tests runs with the unit runner of the repository's language."""
    for key in ("rust-unit", "go-unit", "js-unit", "python-unit", "cmake-unit"):
        if key in found_suites:
            return found_suites[key].runner
    return None

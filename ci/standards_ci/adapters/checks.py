"""Checks: lint, format, types, advisories and the ones every repository gets. Each check is one
"test" with a name, so a run reports all of them and not only the first that fails."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import builtin, shell
from . import Context, Outcome, Test, cmake

CLI = Path(__file__).resolve().parents[2] / "standards.py"
SUITES = ("hygiene", "secrets", "sync", "rust-lint", "cargo-deny", "go-lint", "package-scripts", "ruff", "generated", "command", "cmake-lint", "go-vuln")


@dataclass
class Check:
    name: str
    command: str | None = None
    function: Callable[[Path], list[builtin.Finding]] | None = None
    empty: bool = False   # it fails when it prints something (gofmt -l)


def metadata(ctx: Context) -> dict:
    done = shell.run(["cargo", "metadata", "--no-deps", "--format-version", "1"], cwd=ctx.dir, limit=120, keep=50_000_000)
    try:
        return json.loads(done.output[done.output.index("{"):])
    except ValueError:
        return {}


def rust(ctx: Context) -> list[Check]:
    locked = " --locked" if (ctx.dir / "Cargo.lock").is_file() else ""
    out = [Check("rustfmt", "cargo fmt --all -- --check"),
           Check("clippy", f"cargo clippy --workspace --all-targets --all-features{locked} -- -D warnings")]
    by: dict[str, list[str]] = {}
    for p in metadata(ctx).get("packages", []):
        if p.get("rust_version"):
            by.setdefault(p["rust_version"], []).append(p["name"])
    for oldest, names in sorted(by.items()):
        # Its own target directory, so the two compilers do not rebuild each other's work.
        some = "--workspace" if len(by) == 1 else " ".join(f"-p {n}" for n in sorted(names))
        out.append(Check(f"builds with Rust {oldest}, the oldest it names",
                         f"RUSTFLAGS= CARGO_TARGET_DIR=target/oldest cargo +{oldest} check {some}{locked}"))
    out.append(Check("no unused dependency", "cargo machete --with-metadata"))  # the names of a crate that is not called like its library
    if _released_crates(ctx):
        out.append(Check("the crates can be published", "standards release rehearse"))
    return out


def tags(ctx: Context) -> str:
    """The build tags of the repository's Go suites: what only they use is not dead."""
    from .. import config
    try:
        suites = config.load(ctx.root).suites.values()
    except config.ConfigError:
        return ""
    named = sorted({t for s in suites if s.runner == "go" and s.dir == ctx.suite.dir for w in s.tests if w.startswith("-tags=") for t in w[6:].split(",")})
    return f"-tags={','.join(named)} " if named else ""


def _released_crates(ctx: Context) -> list[str]:
    from .. import config
    try:
        return config.load(ctx.root).release.get("crates", []) if ctx.dir == ctx.root else []
    except config.ConfigError:
        return []


def scripts(ctx: Context) -> list[Check]:
    package = json.loads((ctx.dir / "package.json").read_text())
    have = package.get("scripts", {})
    manager = "pnpm" if any((d / "pnpm-lock.yaml").is_file() for d in (ctx.dir, ctx.root)) else "npm"
    out = [Check(name, f"{manager} run {name}") for name in ("format:check", "lint", "typecheck", "check", "knip", "dead-code") if name in have]
    ran = " ".join(have.get(c.name, "") for c in out)
    deps = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    if "knip" in deps and "knip" not in ran:
        out.append(Check("knip", "npx --no-install knip"))
    # What a Dockerfile builds is built by the image suite; without one, nothing else would build it.
    if "build" in have and not (ctx.dir / "Dockerfile").is_file():
        out.append(Check("build", f"{manager} run build"))
    if (ctx.dir / "wrangler.jsonc").is_file() or (ctx.dir / "wrangler.toml").is_file():
        out.append(Check("wrangler accepts the Worker", "npx --yes wrangler@4 deploy --dry-run --outdir \"$(mktemp -d)\""))
    return out


def main_branch() -> str:
    """The default branch of the repository a run is of, as the checkout knows it; empty on it."""
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            default = json.load(f)["repository"]["default_branch"]
    except (KeyError, OSError, ValueError):
        return ""
    return "" if os.environ.get("GITHUB_REF_NAME") == default else f"origin/{default}"


def new_commits(ctx: Context) -> str:
    """What the secret scan reads: a change's own commits. The whole history is read at night and
    before a release, so that an old finding never holds up a change that has nothing to do with it."""
    if getattr(ctx.suite, "whole_history", False):
        return ""
    # Where a branch left main; what main was before a push; and for a branch that is new, main.
    for since in (os.environ.get("STANDARDS_BASE", ""), os.environ.get("STANDARDS_PUSHED", ""), main_branch()):
        if since.strip("0") and subprocess.run(["git", "merge-base", "--is-ancestor", since, "HEAD"], cwd=ctx.root, capture_output=True).returncode == 0:
            return f" --log-opts={since}..HEAD"
    return " --log-opts=HEAD"


def checks(ctx: Context) -> list[Check]:
    runner = ctx.suite.runner
    if runner == "hygiene":
        return [Check(n, function=f) for n, f in builtin.HYGIENE.items()] + (
            [Check("workflows are valid", "actionlint -shellcheck=")] if (ctx.root / ".github/workflows").is_dir() else []) + (
            [Check("shell scripts", "{ git grep -lzE '^#!.*sh' -- '*.sh' ':!:**/fixtures/**' ':!:reference/**' || true; } | xargs -0 -r shellcheck -x -S warning -e SC1010,SC2024,SC2034,SC2043,SC2100,SC2124,SC2336 -f gcc")] if shutil.which("shellcheck") else [])
    if runner == "secrets":
        config = next((c for c in (".gitleaks.toml", ".github/gitleaks.toml") if (ctx.root / c).is_file()), None)
        extra = f" --config {config}" if config else ""
        return [Check("no secret in the commits", f"gitleaks git{extra}{new_commits(ctx)} --redact --no-banner --verbose .")]
    if runner == "sync":
        return [Check("every test file is run by a suite", function=builtin.sync)]
    if runner == "rust-lint":
        return rust(ctx)
    if runner == "cargo-deny":
        return [Check("cargo deny", "cargo deny --offline --all-features check")] if (ctx.dir / "deny.toml").is_file() else \
               [Check("no crate with a known vulnerability", "cargo deny --offline check advisories")]
    if runner == "go-lint":
        own = any((ctx.dir / f".golangci.{e}").is_file() for e in ("yml", "yaml", "toml", "json"))
        return [Check("gofmt", "gofmt -l $(git ls-files '*.go')", empty=True), Check("go vet", f"go vet {tags(ctx)}./..."), Check("go.mod is tidy", "go mod tidy -diff"),
                *([Check("golangci-lint", "golangci-lint run")] if own else []),
                # Programs only: a library's own functions are for whoever imports it.
                *([Check("no dead code", f"deadcode {tags(ctx)}-test ./...", empty=True)] if (ctx.dir / "cmd").is_dir() else [])]
    if runner == "go-vuln":
        return [Check("no module with a known vulnerability", "govulncheck ./...")]
    if runner == "cmake-lint":
        return cmake.lint(ctx)
    if runner == "package-scripts":
        return scripts(ctx)
    if runner == "ruff":
        return [Check("ruff", "python3 -m ruff check .")]
    if runner == "generated":
        return [Check(f"`{c}` changes nothing", f"{c} && git diff --exit-code") for c in ctx.suite.generated]
    return [Check(ctx.suite.run, ctx.suite.run)]


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    out = Outcome()
    for c in checks(ctx):
        if only is not None and c.name not in only:
            continue
        if c.function:
            started = time.monotonic()
            found = c.function(ctx.root)
            if not found:
                out.tests.append(Test(id=c.name, name=c.name, seconds=time.monotonic() - started, command="standards check"))
            for i, f in enumerate(found):  # each finding by itself, with its place
                out.tests.append(Test(id=c.name, name=c.name if len(found) == 1 else f"{c.name} ({i + 1} of {len(found)})", verdict="failed",
                                      file=f.file, line=f.line, message=f.message, command="standards check"))
            continue
        # (standards' own words are not on a runner's PATH)
        done = ctx.shell(re.sub(r"^standards ", f"{sys.executable} {CLI} ", c.command))
        ok = done.ok and not (c.empty and done.output.strip())
        t = Test(id=c.name, name=c.name, seconds=done.seconds, verdict="passed" if ok else "timed-out" if done.timed_out else "failed",
                 command=ctx.where() + c.command)
        if not ok:
            t.output = shell.tail(done.output, 80, 8000)
            t.file, t.line, t.message = where(ctx, done.output) if not done.timed_out else (None, None, "ran out of time")
            if "cargo deny" in c.command:
                t.message = advisories(done.output) or t.message
            if c.command.startswith("gitleaks"):
                t.file, t.line, t.message = leaks(done.output) or (t.file, t.line, t.message)
        out.tests.append(t)
    return out


def advisories(output: str) -> str:
    """cargo deny's findings, one line each: what is wrong, with which crate, and what helps."""
    out = []
    for part in re.split(r"(?m)^(?=error\[)", shell.clean(output))[1:]:
        crate = re.search(r"│ (\S+ \d\S*) registry\+", part)
        help_ = re.search(r"Solution: (.+)", part)
        out.append(re.match(r"error\[\S+\]: (.+)", part).group(1).strip() + (f" ({crate.group(1)})" if crate else "") + (f". {help_.group(1).strip()}" if help_ else ""))
    return "\n".join(dict.fromkeys(out))[:1500]


def leaks(output: str) -> tuple[str, int, str] | None:
    """What gitleaks found: where each is and by which rule, never the thing itself."""
    text = shell.clean(output)
    found = list(zip(*(re.findall(rf"(?m)^{word}:\s+(\S.*)$", text) for word in ("RuleID", "File", "Line", "Commit"))))
    if not found:
        return None
    said = [f"{rule} in {file}:{line}, commit {commit[:7]}" for rule, file, line, commit in dict.fromkeys(found)]
    return found[0][1], int(found[0][2]), "\n".join(said[:20]) + "\nA real one is changed where it is used, first of all. A made-up value goes into .gitleaks.toml's allowlist."


PLACES = [
    re.compile(r"^(?P<message>(?:error|warning)(?:\[\w+\])?: .+)\n\s*--> (?P<file>[^\s:]+):(?P<line>\d+)", re.M),      # rustc, clippy
    re.compile(r"^(?P<file>[\w./@-]+\.\w+):(?P<line>\d+)(?::\d+)?:? (?P<message>.+)$", re.M),                             # go vet, actionlint
    re.compile(r"^(?P<file>[\w./@-]+\.\w+)\((?P<line>\d+),\d+\): (?P<message>error .+)$", re.M),                          # tsc
    re.compile(r"^(?P<file>/?[\w./@-]+\.\w+)\n\s+(?P<line>\d+):\d+\s+error\s+(?P<message>.+)$", re.M),                   # eslint
    re.compile(r"^\[warn\] (?P<file>[\w./@-]+\.\w+)$", re.M),                                                              # prettier
    re.compile(r"^Diff in (?P<file>[^\s:]+):(?P<line>\d+)", re.M),                                                         # rustfmt
]


def where(ctx: Context, output: str) -> tuple[str | None, int | None, str]:
    """The first place an output names, so the failure can stand on its line."""
    text = shell.clean(output)
    for pattern in PLACES:
        m = pattern.search(text)
        if m:
            g = m.groupdict()
            message = re.sub(r"\s{2,}", " ", g.get("message") or "is not formatted").strip()
            return ctx.rel(g["file"]), int(g["line"]) if g.get("line") else None, message[:300]
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    said = next((x for x in lines if re.search(r"\berror\b", x, re.I)), lines[-1] if lines else "failed")
    return None, None, said[:300]


def deny_table(root: Path) -> dict:
    try:
        return tomllib.loads((root / "tests" / "ci.toml").read_text()).get("hygiene", {})
    except (OSError, tomllib.TOMLDecodeError):
        return {}

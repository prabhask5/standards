"""tests/ci.toml: read it and refuse what a repository may not say (docs/ci-toml.md).

A repository declares suites and what they need; it never says how to set anything up. So this
module refuses unknown keys, commands that install, start or download something, and keys
for what standards decides by itself (timeouts, retries, shards, tiers, caches, setup).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import iphone, scenario

VERSION = 2

# A key a repository may have written stays for as long as VERSION does: tests/keys.json has every one there ever was.
SUITE_KEYS = {"tests", "services", "machines", "devices", "needs", "nightly", "budgets", "run", "never-quarantine", "runner", "script", "projects", "dir", "preset", "container"}
BUILD_KEYS = {"script", "fetch", "files"}
TOP_KEYS = {"version", "suite", "build", "release", "hygiene", "generated", "container", "iphone"}
HYGIENE_KEYS = {"forbid", "allow", "not-tests"}
FORBID_KEYS = {"match", "why", "in", "not-in", "unless"}
RELEASE_KEYS = {"when", "crates", "binaries", "packages", "installer", "files", "include", "mac", "images", "run", "version", "without"}
NIGHTLY_KEYS = {"systems", "first"}
NIGHTLY_FIRST = ("pr", "main", "night")
RELEASE_WHEN = ("asked", "merge")
IMAGE_NAME = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*")  # as registries take them
PACKAGES = ("deb", "rpm")

# Keys that other CI systems have and standards decides by itself, with the reason given.
DECIDED = {
    "setup": "toolchains come from the repository's own files (rust-toolchain.toml, .node-version, go.mod)",
    "before": "a suite declares what it needs (services, machines); standards sets it up",
    "timeout": "time limits come from each test's history",
    "timeout-minutes": "time limits come from each test's history",
    "retry": "standards retries framework failures and reruns a failed test once",
    "shards": "standards splits suites by measured duration",
    "matrix": "standards splits suites by measured duration; a matrix of systems is `nightly`",
    "tier": "standards puts a suite in a tier by what it needs",
    "level": "standards puts a suite in a tier by what it needs",
    "cache": "cache keys come from lockfiles and toolchain versions",
    "paths": "standards selects affected tests from the dependency graph",
    "covers": "the sync check finds test files by itself",
    "env": "an environment variable a test needs is set by the test or by the provider that owns it",
}

KNOWN_SERVICES = ("postgres", "mysql", "redis", "mongo")  # a suite may name one instead of a compose file
DEVICES = re.compile(r"^(mac|android|browser:(chromium|firefox|webkit))$")
NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

# A command in `run` that sets something up. Matched as whole words anywhere in the command.
FORBIDDEN = [
    (re.compile(r"\b(apt|apt-get|dnf|yum|zypper|pacman|apk|brew|snap)\b"), "installs packages"),
    (re.compile(r"\b(curl|wget)\b"), "downloads"),
    (re.compile(r"\bpip3?\s+install\b|\bpython3?\s+-m\s+pip\b|\buv\s+pip\b"), "installs packages"),
    (re.compile(r"\b(npm|pnpm|yarn)\s+(install|i|add|ci)\b|\bnpx\b"), "installs packages"),
    (re.compile(r"\bcargo\s+(install|binstall)\b|\bgo\s+install\b|\brustup\b"), "installs tools"),
    (re.compile(r"\bdocker\s+(run|compose|pull|start|build)\b|\bdocker-compose\b|\bpodman\b"), "starts containers"),
    (re.compile(r"\b(systemctl|service|incus|lxc|qemu-system-\S+|virsh)\b"), "starts services or machines"),
    (re.compile(r"\bsudo\b"), "needs root"),
    (re.compile(r"(^|[\s;&|(])(bash|sh)\s+\S+\.sh\b|(^|[\s;&|(])\.?/?scripts/\S+"), "runs a script"),
]


class ConfigError(Exception):
    """One or more mistakes in tests/ci.toml; `problems` lists each as 'where: what'."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Suite:
    name: str
    tests: list[str] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    machines: bool | str = False  # a scenario's file, or true for a program that makes virtual machines itself
    devices: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    nightly: dict | bool = False
    budgets: str | None = None
    run: str | None = None
    never_quarantine: list[str] = field(default_factory=list)
    script: str | None = None    # the package.json script its runner's words come from
    projects: list[str] = field(default_factory=list)  # Playwright's or Vitest's, all of them when empty
    dir: str = "."               # the project it belongs to, from the repository's root
    generated: list[str] = field(default_factory=list)  # the commands of [generated], for that suite
    builds: dict[str, dict] = field(default_factory=dict)  # what `needs` names, from [build]
    builds_in: str | None = None  # the image its builds run in, also when the suite itself does not
    release: dict | None = None  # [release], for a suite that needs its files
    whole_history: bool = False  # the secret scan of a nightly run and of a release
    preset: str | None = None    # CMake's, for a suite that is built with one
    container: str | bool | None = None  # the image its commands run in; false for one that runs beside it
    runner: str | None = None  # set by discovery: nextest, go, playwright, vitest, jest, pytest, ctest, …
    declared: bool = True  # written in tests/ci.toml, rather than found


@dataclass
class Config:
    suites: dict[str, Suite] = field(default_factory=dict)
    builds: dict[str, dict] = field(default_factory=dict)
    generated: list[str] = field(default_factory=list)
    generated_in: str = "."
    container: str | None = None  # the image the repository builds and tests in, or the file that names it
    release: dict = field(default_factory=dict)
    iphone: iphone.App | None = None  # the iPhone app the repository has in ios/


def forbidden(command: str) -> str | None:
    """Why a `run` command is not allowed, or None."""
    for pattern, why in FORBIDDEN:
        if pattern.search(command):
            return why
    return None


def _strings(value, where: str, problems: list[str]) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    problems.append(f"{where}: must be a string or a list of strings")
    return []


def _unknown(table: dict, allowed: set[str], where: str, problems: list[str]) -> None:
    for key in table:
        if key in allowed:
            continue
        if key in DECIDED:
            problems.append(f"{where}.{key}: not a key; {DECIDED[key]}")
        else:
            problems.append(f"{where}.{key}: unknown key (allowed: {', '.join(sorted(allowed))})")


def _forbid(value, problems: list[str]) -> None:
    """[hygiene] forbid: expressions, or tables that say where one counts, why, and what makes a line fine."""
    for i, w in enumerate(value if isinstance(value, list) else [value], 1):
        where = f"hygiene.forbid[{i}]"
        if isinstance(w, dict):
            _unknown(w, FORBID_KEYS, where, problems)
            if not isinstance(w.get("match"), str) or not isinstance(w.get("why"), str):
                problems.append(f"{where}: needs `match`, an expression, and `why`, what is said about a line that has it")
            for key in ("in", "not-in"):
                if key in w:
                    _strings(w[key], f"{where}.{key}", problems)
        for text in ([w.get("match"), w.get("unless")] if isinstance(w, dict) else [w]):
            try:
                re.compile(text or "")
            except (re.error, TypeError) as e:
                problems.append(f"{where}: {text!r} is not a regular expression: {e}")


def _release(table: dict, problems: list[str], root: Path | None) -> dict:
    """[release] with its lists as lists and `when` filled in (docs/ci-toml.md § Releases)."""
    out = {**table, "when": table.get("when", "asked")}
    if out["when"] not in RELEASE_WHEN:
        problems.append(f"release.when: {out['when']!r} is not one of {', '.join(RELEASE_WHEN)}")
    for key in ("crates", "binaries", "packages", "include", "mac", "without"):
        if key in table:
            out[key] = _strings(table[key], f"release.{key}", problems)
    for kind in out.get("packages", []):
        if kind not in PACKAGES:
            problems.append(f"release.packages: {kind!r} is not one of {', '.join(PACKAGES)}")
    for extra in out.get("include", []):
        if root is not None and not (root / extra).exists():
            problems.append(f"release.include: {extra} does not exist")
    for name in out.get("mac", []):
        if name not in out.get("binaries", []):
            problems.append(f"release.mac: {name!r} is not in release.binaries")
        elif root is not None and not (root / "cmd" / name).is_dir():
            problems.append(f"release.mac: {name!r} is not a Go program in cmd/, which is what can be built for a Mac without one")
    installer = table.get("installer")
    if installer is not None:
        if not isinstance(installer, str):
            problems.append("release.installer: must be a string")
        elif root is not None and not (root / installer).is_file():
            problems.append(f"release: {installer} does not exist")
    for key in ("run", "version"):
        if key in table and not isinstance(table[key], str):
            problems.append(f"release.{key}: must be a string")
    if isinstance(table.get("version"), str) and not re.fullmatch(r"\d+\.\d+\.\d+", table["version"]):
        problems.append(f"release.version: {table['version']!r} is no version such as \"1.0.0\"")
    files = table.get("files", {})
    if not isinstance(files, dict):
        problems.append("release.files: must be a table of file name = binary")
        files = {}
    for name, binary in files.items():
        if binary not in out.get("binaries", []):
            problems.append(f"release.files: {name!r} is made of {binary!r}, which is not in release.binaries")
    images = table.get("images", {})
    if not isinstance(images, dict) or not all(isinstance(f, str) for f in images.values()):
        problems.append("release.images: must be a table of image name = the folder of its Dockerfile")
        images = {}
    for name, folder in images.items():
        if not IMAGE_NAME.fullmatch(name):
            problems.append(f"release.images: {name!r} is not a name an image can have")
        if root is not None and not (root / folder / "Dockerfile").is_file():
            problems.append(f"release.images: there is no {folder}/Dockerfile")
    return out


def parse(text: str, root: Path | None = None) -> Config:
    """Read the text of tests/ci.toml. `root` (the repository) lets files it names be checked."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError([f"tests/ci.toml: not valid TOML: {e}"]) from None
    problems: list[str] = []
    if data.get("version") != VERSION:
        problems.append(f"version: must be {VERSION} (found {data.get('version')!r})")
    _unknown(data, TOP_KEYS, "tests/ci.toml", problems)
    cfg = Config()

    builds = data.get("build", {})
    if not isinstance(builds, dict):
        problems.append("build: must be a table of builds")
        builds = {}
    for name, b in builds.items():
        where = f"build.{name}"
        if not NAME.match(name):
            problems.append(f"{where}: a name is lower case letters, digits and dashes")
        if not isinstance(b, dict):
            problems.append(f"{where}: must be a table")
            continue
        _unknown(b, BUILD_KEYS, where, problems)
        cfg.builds[name] = b

    suites = data.get("suite", {})
    if not isinstance(suites, dict):
        problems.append("suite: must be a table of suites")
        suites = {}
    for name, s in suites.items():
        where = f"suite.{name}"
        if not NAME.match(name):
            problems.append(f"{where}: a name is lower case letters, digits and dashes")
        if not isinstance(s, dict):
            problems.append(f"{where}: must be a table")
            continue
        _unknown(s, SUITE_KEYS, where, problems)
        suite = Suite(name=name)
        suite.tests = _strings(s.get("tests", []), f"{where}.tests", problems)
        suite.services = _strings(s.get("services", []), f"{where}.services", problems)
        suite.devices = _strings(s.get("devices", []), f"{where}.devices", problems)
        suite.needs = _strings(s.get("needs", []), f"{where}.needs", problems)
        suite.never_quarantine = _strings(s.get("never-quarantine", []), f"{where}.never-quarantine", problems)
        for d in suite.devices:
            if not DEVICES.match(d):
                problems.append(f"{where}.devices: {d!r} is not a device (mac, android, browser:<chromium|firefox|webkit>)")
        suite.projects = _strings(s.get("projects", []), f"{where}.projects", problems)
        suite.machines = s.get("machines", False)
        if isinstance(suite.machines, str):
            if s.get("run") or s.get("tests"):
                problems.append(f"{where}: a scenario is the whole suite: `machines` names its file, without `run` or `tests`")
            if root is not None:
                try:
                    steps = scenario.load(root, suite.machines)
                    for program in steps.install:
                        if program not in data.get("release", {}).get("binaries", []):
                            problems.append(f"{suite.machines}: install: {program!r} is not in [release] binaries")
                    if steps.install and "release" not in suite.needs:
                        problems.append(f"{where}.needs: must have \"release\": the scenario installs {', '.join(steps.install)}")
                except scenario.Wrong as e:
                    problems += str(e).splitlines()
        elif not isinstance(suite.machines, bool):
            problems.append(f"{where}.machines: the file of a scenario, or true for a program that makes virtual machines itself")
        for need in suite.needs:
            b = need.removeprefix("build:")
            if need == "release" and data.get("release"):
                continue
            if not need.startswith("build:") or b not in builds:
                problems.append(f"{where}.needs: {need!r} names no build (write build:<name> of a [build.<name>], or release for the files of [release])")
        nightly = s.get("nightly", False)
        if isinstance(nightly, dict):
            _unknown(nightly, NIGHTLY_KEYS, f"{where}.nightly", problems)
            if nightly.get("first", "pr") not in NIGHTLY_FIRST:
                problems.append(f"{where}.nightly.first: \"pr\" or \"main\", where the first system runs besides at night, or \"night\", nowhere else")
            for system in nightly.get("systems", []):
                if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", str(system)):
                    problems.append(f"{where}.nightly.systems: {system!r} is not a system")
        elif not isinstance(nightly, bool) and nightly != "only":
            problems.append(f"{where}.nightly: must be true (not on pull requests), \"only\" (not on main either) or a table of systems")
        suite.nightly = nightly
        suite.container = s.get("container")
        if suite.container not in (None, False):
            problems.append(f"{where}.container: only `false`, for a suite that runs beside the container and not in it")
        for key in ("budgets", "run", "runner", "script", "dir", "preset"):
            v = s.get(key)
            if v is not None and not isinstance(v, str):
                problems.append(f"{where}.{key}: must be a string")
                v = None
            if v is not None or key != "dir":
                setattr(suite, key, v)
        if suite.run:
            why = forbidden(suite.run)
            if why:
                problems.append(f"{where}.run: {suite.run!r} {why}; declare what the suite needs instead, standards sets it up")
        if root is not None:
            for f in suite.services:
                if f.partition(":")[0] not in KNOWN_SERVICES and not (root / f).is_file():
                    problems.append(f"{where}.services: {f} is neither a file of the repository nor one of {', '.join(KNOWN_SERVICES)}")
            if suite.budgets and not (root / suite.budgets).is_file():
                problems.append(f"{where}: {suite.budgets} does not exist")
        cfg.suites[name] = suite

    hygiene = data.get("hygiene", {})
    if isinstance(hygiene, dict):
        _unknown(hygiene, HYGIENE_KEYS, "hygiene", problems)
        for key in HYGIENE_KEYS & set(hygiene):
            if key == "forbid":
                _forbid(hygiene[key], problems)
            else:
                _strings(hygiene[key], f"hygiene.{key}", problems)
    else:
        problems.append("hygiene: must be a table")

    container = data.get("container")
    if container is not None and not isinstance(container, str):
        problems.append("container: must be an image, or the file of the repository that names it")
    elif container and root is not None and (root / container).is_file():
        cfg.container = (root / container).read_text().strip()
    else:
        cfg.container = container

    generated = data.get("generated", {})
    if isinstance(generated, dict):
        _unknown(generated, {"run", "dir"}, "generated", problems)
        cfg.generated_in = generated.get("dir", ".")
        cfg.generated = _strings(generated.get("run", []), "generated.run", problems)
        for command in cfg.generated:  # (a generator is the repository's own, also when it is a script)
            why = forbidden(re.sub(r"(^|\s)(\./)?scripts/", r"\1", command))
            if why:
                problems.append(f"generated.run: {command!r} {why}")
    else:
        problems.append("generated: must be a table")

    table = data.get("release", {})
    if isinstance(table, dict):
        _unknown(table, RELEASE_KEYS, "release", problems)
        cfg.release = _release(table, problems, root) if table else {}
    else:
        problems.append("release: must be a table")

    if "iphone" in data:
        cfg.iphone = iphone.read(data["iphone"], root, problems)

    if problems:
        raise ConfigError(problems)
    return cfg


def load(root: Path) -> Config:
    """tests/ci.toml of a repository; an absent file is an empty configuration (everything found)."""
    path = root / "tests" / "ci.toml"
    if not path.is_file():
        return Config()
    return parse(path.read_text(), root)

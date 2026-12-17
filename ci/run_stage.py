#!/usr/bin/env python3
"""Run one stage of a pipeline: its commands, a retry when they fail, and a result to report.

Reads the stage (one entry of the plan, see plan.py) from $STAGE_JSON and writes
$RUNNER_TEMP/ci-results/<id>.json (outside the checkout), which the `required` job turns into the summary and the notification.

A stage that fails and then passes on its retry is *flaky*: it does not fail the build, but it
is reported as flaky everywhere (annotation, job summary, notification), with the first
attempt's errors, so it gets fixed instead of hidden.

A retry starts from a clean slate: a test never has to know it is being retried. Before `before`
runs, the runner notes what is there (Docker's containers, networks and volumes, the checkout's
files); before each retry it removes what the attempt added, puts back what it changed, and runs
`before` and `run` again, each attempt with a temporary directory of its own (see `Slate`).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import failures

# Outside the checkout, so a formatter or linter run by a stage never sees these files.
RESULTS = Path(os.environ.get("CI_RESULTS_DIR") or Path(os.environ.get("RUNNER_TEMP", ".")) / "ci-results")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z\s+")
# Lines that usually say what went wrong, across the toolchains these repositories use.
ERROR_LINE = re.compile(
    r"(^error(\[E\d+\])?:|\berror:|^Error:|\bERROR\b|^FAIL\b|\bFAILED\b|--- FAIL:|panicked at|"
    r"AssertionError|assert(ion)? failed|Traceback \(most recent|^\s*[✗✘×]\s|"
    r"npm ERR!|ERR_[A-Z_]+|::error|Expected:|Received:|thread '.*' panicked|"
    r"\d+ (failed|failing)\b|exit (code|status) [1-9])",
    re.IGNORECASE,
)
NOISE = re.compile(r"(0 failed|0 failing|warning:|--no-error|error_on_|ignoring error)", re.IGNORECASE)
MAX_ERRORS = 12
MAX_LINE = 300


def clean(line: str) -> str:
    return TIMESTAMP.sub("", ANSI.sub("", line)).rstrip()


def error_lines(log: list[str]) -> list[str]:
    """The lines worth showing someone who did not open the log: error-looking lines first,
    otherwise the end of the output."""
    seen, out = set(), []
    for raw in log:
        line = clean(raw)
        if line and ERROR_LINE.search(line) and not NOISE.search(line):
            key = line.strip()
            if key not in seen:
                seen.add(key)
                out.append(line.strip()[:MAX_LINE])
        if len(out) >= MAX_ERRORS:
            break
    if out and all(BARE_EXIT.search(line) for line in out):
        # Only "exit status 1" said anything: the cause is in the lines before it (a linter's own
        # message, seen with golangci-lint's nolintlint in devbox), so show those with it.
        first = next(i for i, raw in enumerate(log) if BARE_EXIT.search(clean(raw).strip()))
        before = [clean(l).strip()[:MAX_LINE] for l in log[max(0, first - 15):first] if clean(l).strip()]
        out = (before + out)[-MAX_ERRORS:]
    if not out:
        out = [clean(l).strip()[:MAX_LINE] for l in log[-15:] if clean(l).strip()]
    return out


# A line that says only that something failed, not what: "exit status 1", "exit code 2",
# "make: *** [x] Error 1" style endings are not here; those name what ran.
BARE_EXIT = re.compile(r"^(?:\S+: )?(?:exit (?:status|code) \d+|.*\bexited with (?:exit )?(?:code|status) \d+\.?)$",
                       re.IGNORECASE)


FLAKY_COUNT = re.compile(r"^\s*(\d+) flaky\b", re.IGNORECASE)          # Playwright, Vitest
FLAKY_LINE = re.compile(r"^\s*(FLAKY|\[flaky\]|.*\bflaky\b.*›)", re.IGNORECASE)  # nextest, Playwright list


def reported_flaky(log: list[str]) -> list[str]:
    """Tests a passing run says needed their own retry (the test runner retried them itself)."""
    lines = [clean(l) for l in log]
    out: list[str] = []
    for i, line in enumerate(lines):
        if FLAKY_COUNT.match(line):
            # Playwright lists the flaky tests on the lines after "N flaky".
            for nxt in lines[i + 1:i + 1 + 10]:
                if not nxt.strip() or re.match(r"^\s*\d+ (passed|skipped|failed)", nxt):
                    break
                out.append(nxt.strip()[:MAX_LINE])
            if not out:
                out.append(line.strip())
        elif FLAKY_LINE.match(line) and "0 flaky" not in line:
            out.append(line.strip()[:MAX_LINE])
    return list(dict.fromkeys(out))[:MAX_ERRORS]


# Outages: a failure caused by a service outside the repository (an image registry, a Linux
# package mirror), not by its code. Seen on one moi run (2026-12-16): Docker Hub answered every
# anonymous pull with "unauthorized: incorrect username or password" for two minutes (8 jobs), Arch's
# mirror timed out, and Ubuntu's security mirror served a package list mid-sync. Such an attempt is
# tried again after a wait, from the same clean slate, without using the stage's `retry` (a stage
# with `retry = 0`, and a failure in `before`, get it too), and a stage that still fails says so.
# Only the end of the attempt's output is read: the cause of a failure is printed last, and an
# earlier line (a test of how a program handles a mirror that fails) is not the reason it failed.
OUTAGE_TAIL = 400
OUTAGE_WAITS = tuple(int(w) for w in (os.environ.get("CI_OUTAGE_WAITS") or "30,90").split(",") if w.strip())
DOCKER_HUB = ("registry-1.docker.io", "index.docker.io", "auth.docker.io", "docker.io",
              "production.cloudflare.docker.com")
REGISTRY = re.compile(
    r"(?:Error response from daemon|failed to (?:resolve|do request|fetch|copy|authorize)|error pulling image)"
    # `/registry-v2/`: Docker Hub's layers, from its CDN (`failed to copy: httpReadSeeker: failed open:
    # failed to do request: Get "https://production.cloudfront.docker.com/registry-v2/…"`, 9 times in
    # moi's month of runs)
    r".*?https?://([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?/(?:v2/|token|registry-v2/)", re.IGNORECASE)
PULL_LIMIT = re.compile(r"toomanyrequests|reached your pull rate limit", re.IGNORECASE)
MIRROR_REASON = (r"unexpected size|Hash Sum mismatch|Mirror sync|timed? ?out|timeout|Could not connect|"
                 r"Unable to connect|Could not resolve|Temporary failure resolving|Connection (?:failed|reset|refused)|"
                 r"\b50[0234]\b")
MIRRORS = (
    # apt: `E: Failed to fetch http://host/…  File has unexpected size (…). Mirror sync in progress?`
    re.compile(rf"^(?:E|W|Err:\d+):.*?https?://([^/\s]+)/.*(?:{MIRROR_REASON})", re.IGNORECASE),
    # pacman: `error: failed retrieving file 'core.db' from mirrors.example.org : Connection timeout …`
    re.compile(r"failed retrieving file '[^']*' from ([^\s:]+)", re.IGNORECASE),
    # dnf: `Curl error (28): Timeout was reached for https://host/…`, `Status code: 503 for https://host/…`
    re.compile(r"(?:Curl error \(\d+\)|Status code: 5\d\d).*?for https?://([^/\s\]]+)", re.IGNORECASE),
    # zypper: `Download (curl) error for 'https://host/…'`
    re.compile(r"Download \(curl\) error for '?https?://([^/\s']+)", re.IGNORECASE),
    # apk: `ERROR: https://host/…: temporary error (try again later)`
    re.compile(r"^ERROR: https?://([^/\s]+)\S*: (?:network|temporary) error", re.IGNORECASE),
)


def outage(log: list[str]) -> str:
    """The outside service a failed attempt's output blames, in words for the report, or ""."""
    for raw in reversed(log[-OUTAGE_TAIL:]):
        line = clean(raw).strip()
        if PULL_LIMIT.search(line):
            return "Docker Hub's pull limit was reached"
        m = REGISTRY.search(line)
        if m:
            host = m.group(1).lower()
            if host in DOCKER_HUB or host.endswith(".docker.io") or host.endswith(".docker.com"):
                return "Docker Hub refused the image download"
            return f"The image registry {host} refused the download"
        for pattern in MIRRORS:
            m = pattern.search(line)
            if m:
                return f"A Linux package mirror failed ({m.group(1).lower()})"
    return ""


def escape_annotation(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


# Process groups of every command run so far: what an attempt left running in the background
# (a server started with `&`) is stopped before the next one.
GROUPS: list[int] = []


def published_ports(config: dict, ephemeral: tuple[int, int]) -> list[int]:
    """The host ports a compose configuration publishes that lie in the range Linux hands out to
    outgoing connections: a connection the runner made a moment ago can hold one."""
    found = set()
    for service in (config.get("services") or {}).values():
        for port in service.get("ports") or []:
            try:
                number = int(port.get("published")) if isinstance(port, dict) else 0
            except (TypeError, ValueError):
                continue
            if ephemeral[0] <= number <= ephemeral[1]:
                found.add(number)
    return sorted(found)


def compose(files: list[str], *args: str) -> str:
    return "docker compose " + " ".join(f"-f {shlex.quote(f)}" for f in files) + " " + " ".join(args)


def free_ports(files: list[str], env: dict, cwd: str) -> None:
    """Reserve the services' published ports that lie in Linux's range for outgoing connections,
    and wait (up to CI_SERVICES_PORT_WAIT seconds, 120 by default) until no connection holds one.
    stellar's stack on 54321 and 54322 failed to start when one was taken (scripts/stack-ports.sh,
    which this replaces)."""
    try:
        low, high = (int(x) for x in Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split())
    except (OSError, ValueError):
        low, high = 32768, 60999
    out = subprocess.run(["bash", "-c", compose(files, "config", "--format", "json")], cwd=cwd, env=env,
                         capture_output=True, text=True)
    try:
        ports = published_ports(json.loads(out.stdout or "{}"), (low, high))
    except json.JSONDecodeError:
        ports = []
    if not ports:
        return
    subprocess.run(["sudo", "-n", "sysctl", "-qw", "net.ipv4.ip_local_reserved_ports=" + ",".join(map(str, ports))],
                   capture_output=True)
    deadline = time.time() + int(env.get("CI_SERVICES_PORT_WAIT") or 120)
    while True:
        held = subprocess.run(["ss", "-Htan"], capture_output=True, text=True).stdout.split("\n")
        busy = [p for p in ports if any(line.split()[3:4] and line.split()[3].endswith(f":{p}") for line in held)]
        if not busy or time.time() >= deadline:
            if busy:
                print(f"the services' ports {busy} are still held by connections; starting anyway", flush=True)
            return
        time.sleep(1)


def services_up(files: list[str], env: dict, cwd: str, log: list[str]) -> str | None:
    """Start the stage's services and wait until they are healthy; the command that failed, or None."""
    if not files:
        return None
    free_ports(files, env, cwd)
    cmd = compose(files, "up", "-d", "--wait")
    return None if run(cmd, env, cwd, log) == 0 else cmd


def services_logs(files: list[str], env: dict, cwd: str, why: str) -> None:
    if files:
        print(f"::group::Diagnostics ({why}): the services' logs", flush=True)
        run(compose(files, "logs", "--no-color", "--tail", "300"), env, cwd, [])
        print("::endgroup::", flush=True)


def run(cmd: str, env: dict, cwd: str, log: list[str]) -> int:
    """Run one command in bash, streaming its output to the job log and keeping it."""
    print(f"\033[36m$ {cmd}\033[0m", flush=True)
    proc = subprocess.Popen(
        ["bash", "-eo", "pipefail", "-c", cmd], cwd=cwd, env=env, process_group=0,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1,
    )
    GROUPS.append(proc.pid)
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        log.append(line)
        if len(log) > 20000:  # keep memory bounded on very chatty stages
            del log[:5000]
    sys.stdout.flush()
    return proc.wait()


# `cargo test` stops at the first test binary that fails, so the failures in the binaries after it
# are never seen: a run shows one, the fix is pushed, the next run shows the next (moi's `unit`,
# 73 binaries). Every failure of an attempt is reported instead.
CARGO_TESTS = re.compile(r"(\bcargo\s+(?:\+\S+\s+)?(?:test|nextest\s+run))(?=\s|$|;|&|\|)(?![^;&|\n]*--no-fail-fast)")


def keep_testing(cmd: str) -> str:
    """The command with `--no-fail-fast` for every `cargo test` and `cargo nextest run` in it."""
    return CARGO_TESTS.sub(r"\1 --no-fail-fast", cmd)


def attempt(commands: list[str], env: dict, cwd: str, keep_going: bool = False) -> tuple[bool, str, list[str], list[str]]:
    """Run `commands` in order. The first that fails ends the attempt, unless `keep_going`: then
    every command runs and each that failed is named (a lint stage shows all its findings at once)."""
    log: list[str] = []
    failed: list[str] = []
    for cmd in commands:
        code = run(keep_testing(cmd), env, cwd, log)
        if code != 0:
            log.append(f"(command exited with status {code})\n")
            failed.append(cmd)
            if not keep_going:
                break
    return not failed, (failed[0] if failed else ""), log, failed


def what_failed(log: list[str]) -> tuple[list[str], list[dict]]:
    """The lines that say what went wrong, and the tests that failed: when a test runner named its
    failures, those (each with the command that runs it alone) are the lines, not whatever else in
    the output looked like an error."""
    tests = failures.failed_tests(log)
    if tests:
        return failures.as_text(tests, MAX_ERRORS).splitlines()[:MAX_ERRORS * 4], tests
    return error_lines(log), []


def annotate_tests(label: str, tests: list[dict], level: str = "error") -> None:
    """One annotation for each failed test (GitHub keeps ten errors a step; the stage's own takes
    one): `gh run view` lists them, which is where an agent waiting on CI reads them."""
    for t in tests[:9]:
        body = f"$ {t['repro']}\n" + "\n".join(t["lines"][:8])
        print(f"::{level} title={label}: {t['name'][:120]}::{escape_annotation(body)}")


def tests_block(tests: list[dict]) -> str:
    return f"{len(tests)} test{'s' * (len(tests) != 1)} failed:\n\n```\n{failures.as_text(tests)}\n```\n"


def write(result: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{result['id']}.json").write_text(json.dumps(result, indent=2))


def summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write(text)


# ---------------------------------------------------------------------------------------------
# A clean slate for each retry

# Directories in the checkout that are caches, not state: an attempt's build output and installed
# dependencies stay for the next one (keeping them is what makes a retry cost seconds, and they
# are rebuilt from the same inputs anyway). Kept only when git ignores them, and named by the
# toolchains the stage sets up. Everything else an attempt adds to the checkout is removed.
CACHES = {
    "rust": {"target"},                        # cargo's build output (rust-cache restores it)
    "node": {"node_modules", ".pnpm-store"},   # installed packages; setup-node caches the store
    "pnpm": {"node_modules", ".pnpm-store"},
    "python": {".venv", "__pycache__"},        # a virtualenv, bytecode
    "zig": {".zig-cache", "zig-cache"},
}
# Inside a kept `target`, cargo's directory for tests' own files (CARGO_TARGET_TMPDIR): state.
CACHE_STATE = {"target": ["tmp"]}
# Untracked files that were there when the stage started (downloaded artifacts, say) are copied
# aside so a retry gets them back; past this much they are not, and the log says so.
MAX_KEEP_BYTES = 2 << 30
DOCKER_TIMEOUT = 60


def sh(args: list[str], cwd: str | None = None, timeout: float = DOCKER_TIMEOUT) -> tuple[int, str]:
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


class ResetError(Exception):
    """The runner could not be put back: the stage fails rather than retry on a dirty runner."""


class Slate:
    """What was there when the stage started, and how to get back to it.

    - Docker: containers, networks and volumes by id. Anything newer is removed (`rm -fv`), images
      stay (a cache). Nothing is done when Docker is not installed or not running.
    - The checkout: every path, except `.git` and the caches above. Tracked files are put back as
      they were (git), untracked ones that were there are copied back if changed or gone, and every
      path that was not there is removed.
    - Processes: every process group a command started is stopped.
    - Temporary files: each attempt runs with a new TMPDIR and RUNNER_TEMP (`attempt_env`).
    - `reset`: the stage's own commands, first, for what the runner cannot see.
    """

    def __init__(self, root: Path, setup: list[str], keep: list[Path], work: Path):
        self.root = root.resolve()
        self.cache_names = set().union(*(CACHES.get(s, set()) for s in setup)) if setup else set()
        self.keep = {p.resolve() for p in keep}
        self.work = work  # outside the checkout: copies of untracked files, attempts' temp dirs
        self.git = sh(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(self.root))[1].strip() == "true"
        self.docker = False
        self.incus_before: dict[str, set] = {"instances": set(), "volumes": set()}
        self.notes: list[str] = []
        self.temps: list[Path] = []

    # -- Docker ------------------------------------------------------------------------------
    def docker_ids(self) -> dict[str, set[str]] | None:
        if not shutil.which("docker"):
            return None
        out = {}
        for kind, args in (("containers", ["ps", "-aq", "--no-trunc"]), ("networks", ["network", "ls", "-q", "--no-trunc"]),
                           ("volumes", ["volume", "ls", "-q"])):
            code, text = sh(["docker", *args])
            if code != 0:
                return None  # not running, or not ours to use
            out[kind] = set(text.split())
        return out

    # -- Incus ---------------------------------------------------------------------------------
    # The VMs and system containers a stage makes, and their custom volumes, as Docker's containers
    # above. moi's restore end to end makes VMs with fixed names; when an attempt was tried again
    # (an outage of Arch's mirror, 2026-12-16) the second `incus init` failed on the first one's VM
    # ("instances entry already exists"), and moi's own script had to clean up after itself.
    # A stage may install Incus itself (moi's does): then nothing was there before it, and all of it
    # is the attempt's. What `incus admin init` makes (the default network, pool and profile) stays:
    # a retry finds Incus installed and does not make them again. Through `sudo -n` where it works,
    # since a runner's user is not in Incus's group.
    def incus(self, *args: str, timeout: float = DOCKER_TIMEOUT) -> tuple[int, str]:
        if not shutil.which("incus"):
            return 127, "incus is not installed"
        code, text = sh(["sudo", "-n", "incus", *args], timeout=timeout)
        if code != 0 and ("sudo" in text or "password" in text):
            code, text = sh(["incus", *args], timeout=timeout)
        return code, text

    def incus_ids(self) -> dict[str, set[tuple[str, ...]]]:
        """Incus's instances (project, name) and custom volumes (project, pool, name); nothing when
        Incus is not installed or not set up yet, which is what a stage that installs it starts from."""
        out: dict[str, set[tuple[str, ...]]] = {"instances": set(), "volumes": set()}
        code, text = self.incus("list", "--all-projects", "--format", "json")
        if code == 0:
            try:
                out["instances"] = {(i.get("project", "default"), i["name"]) for i in json.loads(text or "[]")}
            except (ValueError, KeyError, TypeError):
                pass
        code, text = self.incus("storage", "volume", "list", "--all-projects", "--format", "json")
        if code == 0:
            try:
                out["volumes"] = {(v.get("project", "default"), v.get("pool", ""), v["name"])
                                  for v in json.loads(text or "[]") if v.get("type") == "custom" and v.get("pool")}
            except (ValueError, KeyError, TypeError):
                pass
        return out

    def reset_incus(self) -> list[str]:
        now = self.incus_ids()
        done = []
        instances = sorted(now["instances"] - self.incus_before["instances"])
        for project, name in instances:
            code, text = self.incus("delete", "--force", "--project", project, name, timeout=300)
            if code != 0:
                raise ResetError(f"incus delete {name} failed: {text.strip()}")
        if instances:
            done.append(f"removed {len(instances)} Incus instance{'s' * (len(instances) > 1)}: "
                        f"{', '.join(n for _, n in instances)}")
        volumes = sorted(now["volumes"] - self.incus_before["volumes"])
        for project, pool, name in volumes:
            code, text = self.incus("storage", "volume", "delete", pool, name, "--project", project)
            if code != 0:
                raise ResetError(f"incus storage volume delete {pool}/{name} failed: {text.strip()}")
        if volumes:
            done.append(f"removed {len(volumes)} Incus volume{'s' * (len(volumes) > 1)}")
        return done

    def docker_names(self, kind: str, ids: list[str]) -> list[str]:
        if kind == "volumes" or not ids:
            return [i[:12] for i in ids]
        fmt = "{{.Name}}"
        code, text = sh(["docker", "container" if kind == "containers" else "network", "inspect", "-f", fmt, *ids])
        return [n.lstrip("/") for n in text.split()] if code == 0 else [i[:12] for i in ids]

    # -- The checkout ------------------------------------------------------------------------
    def is_cache(self, path: Path) -> bool:
        if path.name not in self.cache_names:
            return False
        if not self.git:
            return True
        return sh(["git", "check-ignore", "-q", str(path)], cwd=str(self.root))[0] == 0

    def walk(self, known: dict[str, str] | None = None) -> tuple[dict[str, str], list[Path]]:
        """Every path under the checkout (relative: 'd', 'l' or 'f'), and the cache dirs found.

        With `known` (the snapshot), a directory that is not in it is listed but not entered:
        it goes as a whole."""
        found: dict[str, str] = {}
        caches: list[Path] = []
        skip = {str(self.root / ".git"), *map(str, self.keep)}

        def visit(d: str) -> None:
            try:
                entries = list(os.scandir(d))
            except (FileNotFoundError, NotADirectoryError):
                return
            for e in entries:
                if e.path in skip:
                    continue
                rel = os.path.relpath(e.path, self.root)
                if e.is_symlink():
                    found[rel] = "l"
                elif e.is_dir():
                    p = Path(e.path)
                    if self.is_cache(p):  # kept whole, whenever it appeared; only its state is listed
                        caches.append(p)
                        for inner in CACHE_STATE.get(p.name, []):
                            if (p / inner).exists():
                                found[os.path.join(rel, inner)] = "d"
                        continue
                    if any(str(k).startswith(e.path + os.sep) for k in self.keep):
                        # holds a kept path (a stage's `cache`, build/.ccache): entered, so what is new
                        # in it goes and the kept path stays, and not listed, so it is not removed whole
                        visit(e.path)
                        continue
                    found[rel] = "d"
                    if known is not None and rel not in known:
                        continue
                    visit(e.path)
                else:
                    found[rel] = "f"
        visit(str(self.root))
        return found, caches

    def tracked_changes(self) -> list[str]:
        """Tracked files that differ from HEAD (modified or deleted)."""
        if not self.git:
            return []
        code, text = sh(["git", "ls-files", "-z", "-m", "-d"], cwd=str(self.root))
        return sorted(set(filter(None, text.split("\0")))) if code == 0 else []

    def tracked(self) -> set[str]:
        if not self.git:
            return set()
        return set(filter(None, sh(["git", "ls-files", "-z"], cwd=str(self.root))[1].split("\0")))

    # -- Snapshot and reset ------------------------------------------------------------------
    def snapshot(self) -> None:
        started = time.time()
        ids = self.docker_ids()
        self.docker = ids is not None
        self.ids = ids or {}
        self.incus_before = self.incus_ids()
        self.head = sh(["git", "rev-parse", "HEAD"], cwd=str(self.root))[1].strip() if self.git else ""
        self.paths, _ = self.walk()
        tracked = self.tracked()
        self.changed = self.tracked_changes()
        # Copies of what git cannot give back: untracked files, and tracked ones changed before the stage.
        self.copies = self.work / "slate"
        shutil.rmtree(self.copies, ignore_errors=True)
        self.copies.mkdir(parents=True)
        self.kept: dict[str, tuple[int, int]] = {}
        size = 0
        for rel, kind in self.paths.items():
            if kind == "d" or (rel in tracked and rel not in self.changed):
                continue
            src = self.root / rel
            try:
                st = src.lstat()
            except FileNotFoundError:
                continue
            size += st.st_size
            if size > MAX_KEEP_BYTES:
                self.notes.append(f"untracked files over {MAX_KEEP_BYTES >> 30} GiB: {rel} and later ones are not put back")
                break
            dst = self.copies / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)
            self.kept[rel] = (st.st_size, st.st_mtime_ns)
        docker = (f"{len(self.ids['containers'])} containers, {len(self.ids['networks'])} networks, "
                  f"{len(self.ids['volumes'])} volumes" if self.docker else "no Docker")
        print(f"Noted the runner for a clean retry: {docker}, {len(self.paths)} paths, "
              f"{len(self.kept)} untracked files kept aside ({time.time() - started:.1f} s)", flush=True)

    def stop_processes(self) -> int:
        stopped = 0
        for sig in (signal.SIGTERM, signal.SIGKILL):
            alive = []
            for pgid in GROUPS:
                try:
                    os.killpg(pgid, sig)
                    alive.append(pgid)
                except (ProcessLookupError, PermissionError):
                    pass
            if sig == signal.SIGTERM:
                stopped = len(alive)
                if alive:
                    time.sleep(2)
        GROUPS.clear()
        return stopped

    def remove(self, path: Path) -> None:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        except FileNotFoundError:
            pass
        except PermissionError:
            # written by a container as root
            if sh(["sudo", "-n", "rm", "-rf", "--", str(path)])[0] != 0 or os.path.lexists(path):
                raise ResetError(f"cannot remove {path.relative_to(self.root)}: permission denied")

    def reset(self, commands: list[str], env: dict, cwd: str) -> list[str]:
        """Put the runner back to the snapshot. Returns what was done, one line each."""
        done: list[str] = []
        for cmd in commands:
            if run(cmd, env, cwd, []) != 0:
                raise ResetError(f"reset command failed: {cmd}")
        if commands:
            done.append(f"ran {len(commands)} reset command{'s' * (len(commands) > 1)}")
        n = self.stop_processes()
        if n:
            done.append(f"stopped {n} process group{'s' * (n > 1)} still running")

        if self.docker:
            now = self.docker_ids()
            if now is None:
                raise ResetError("Docker stopped answering")
            new = {k: sorted(now[k] - self.ids[k]) for k in now}
            if new["containers"]:
                names = self.docker_names("containers", new["containers"])
                code, text = sh(["docker", "rm", "-fv", *new["containers"]], timeout=180)
                if code != 0:
                    raise ResetError(f"docker rm failed: {text.strip()}")
                done.append(f"removed {len(names)} container{'s' * (len(names) > 1)}: {', '.join(names)}")
            if new["networks"]:
                names = self.docker_names("networks", new["networks"])
                code, text = sh(["docker", "network", "rm", *new["networks"]])
                if code != 0:
                    raise ResetError(f"docker network rm failed: {text.strip()}")
                done.append(f"removed {len(names)} network{'s' * (len(names) > 1)}: {', '.join(names)}")
            if new["volumes"]:
                code, text = sh(["docker", "volume", "rm", "-f", *new["volumes"]])
                if code != 0:
                    raise ResetError(f"docker volume rm failed: {text.strip()}")
                done.append(f"removed {len(new['volumes'])} volume{'s' * (len(new['volumes']) > 1)}")

        # The checkout: tracked files first (git), then what was added, then what was taken.
        if self.git:
            if sh(["git", "rev-parse", "HEAD"], cwd=str(self.root))[1].strip() != self.head:
                sh(["git", "reset", "-q", self.head], cwd=str(self.root))
                done.append(f"moved HEAD back to {self.head[:12]}")
            restore = [f for f in self.tracked_changes() if f not in self.changed]
            if restore:
                code, text = sh(["git", "checkout", "-q", "HEAD", "--", *restore], cwd=str(self.root))
                if code != 0:
                    raise ResetError(f"git checkout failed: {text.strip()}")
                done.append(f"restored {len(restore)} tracked file{'s' * (len(restore) > 1)}")
        # before the checkout: a VM may hold files of it open through a mount
        done += self.reset_incus()
        now, _ = self.walk(known=self.paths)
        added = sorted(rel for rel in now if rel not in self.paths)  # cargo's tests' directory included
        for rel in added:
            self.remove(self.root / rel)
        if added:
            names = ", ".join(added[:5]) + (", …" if len(added) > 5 else "")
            done.append(f"removed {len(added)} path{'s' * (len(added) > 1)} from the checkout ({names})")
        back = 0
        for rel, kind in sorted(self.paths.items()):
            p = self.root / rel
            if kind == "d" and not os.path.lexists(p):
                p.mkdir(parents=True)
                back += 1
            elif rel in self.kept:
                try:
                    st = p.lstat()
                    same = (st.st_size, st.st_mtime_ns) == self.kept[rel]
                except FileNotFoundError:
                    same = False
                if not same:
                    if os.path.lexists(p):
                        self.remove(p)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(self.copies / rel, p, follow_symlinks=False)
                    back += 1
        if back:
            done.append(f"put back {back} path{'s' * (back > 1)} the attempt changed or removed")
        done.extend(self.notes)
        return done

    def attempt_env(self, env: dict, n: int) -> dict:
        """New temporary directories for attempt n: TMPDIR (and TMP, TEMP) short enough for Unix
        socket paths, and a RUNNER_TEMP of its own. The previous attempt's are removed."""
        for old in self.temps:
            self.remove_quietly(old)
        self.temps = []
        runner_temp = tempfile.mkdtemp(prefix=f"attempt-{n}.", dir=env.get("RUNNER_TEMP") or None)
        tmp = tempfile.mkdtemp(prefix=f"ci{n}.", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.temps += [Path(runner_temp), Path(tmp)]
        return {**env, "TMPDIR": tmp, "TMP": tmp, "TEMP": tmp, "RUNNER_TEMP": runner_temp}

    def remove_quietly(self, path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            sh(["sudo", "-n", "rm", "-rf", "--", str(path)])


def blocked_by(stage: dict) -> list[str]:
    """The stages this one needs that failed or did not run, from the results of earlier levels."""
    done: dict[str, list[str]] = {}
    for f in RESULTS.glob("*.json"):
        try:
            r = json.loads(f.read_text())
            done.setdefault(r["stage"], []).append(r["status"])
        except (ValueError, KeyError):
            pass
    return [n for n in stage["needs"] if n in done and any(s in ("failed", "skipped") for s in done[n])]


def skip_if_blocked(stage: dict, base: dict) -> bool:
    blocked = blocked_by(stage)
    if blocked:
        write({**base, "status": "skipped", "errors": [f"Not run: {', '.join(blocked)} failed."]})
        print(f"::notice title={stage['label']} not run::{', '.join(blocked)} failed")
    return bool(blocked)


def base_result(stage: dict) -> dict:
    return {"id": stage["id"], "label": stage["label"], "stage": stage["name"], "attempts": 0, "errors": [],
            "failed_command": "", "first_errors": [], "duration": 0}


def main() -> int:
    stage = json.loads(os.environ["STAGE_JSON"])
    sid, label = stage["id"], stage["label"]
    started = time.time()
    base = base_result(stage)
    # Written first, so a job killed by its timeout still leaves a truthful result behind.
    # `unfinished` tells the gate of a cancelled run that this stage was stopped, not that it failed.
    write({**base, "status": "failed", "unfinished": True,
           "errors": [f"The job stopped before the stage finished (timeout of {stage['timeout']} min, or cancelled)."]})

    # A stage whose prerequisite failed does not run: the report names the real cause. (The stage
    # action asks needs.py first, before any download or toolchain; this is for a job that did not.)
    if skip_if_blocked(stage, base):
        return 1

    env = dict(os.environ)
    env.pop("STAGE_JSON", None)
    all_secrets = json.loads(env.pop("SECRETS_JSON", "{}") or "{}")
    for name in stage["secrets"]:
        if all_secrets.get(name):
            env[name] = all_secrets[name]
    if "rust" in stage["setup"]:
        # Test builds without debug info: moi's 73 test binaries were 11.6 GB with line tables and
        # 3.3 GB without (its target/ 13 GB and 4.6 GB, the build a minute and a quarter shorter),
        # and a failure still says where it happened (a panic's location is not debug info).
        # Incremental builds are for an editor, not a runner that starts from a cache. A stage's
        # own env wins.
        for key, value in (("CARGO_PROFILE_DEV_DEBUG", "0"), ("CARGO_PROFILE_TEST_DEBUG", "0"),
                           ("CARGO_INCREMENTAL", "0")):
            env.setdefault(key, value)
    env.update(stage["env"])
    env["CI_STAGE"] = stage["name"]
    cwd = stage.get("working-directory") or "."

    retries = int(stage.get("retry", 1))
    # Outside the checkout: the copies the reset puts back.
    work = Path(tempfile.mkdtemp(prefix=f"ci-slate-{sid}.", dir=os.environ.get("RUNNER_TEMP") or None))
    keep = [RESULTS, work] + [Path(os.environ[v]) for v in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH")
                              if os.environ.get(v)]
    keep += [Path(c) for c in stage.get("cache", [])]  # a cache, not state: neither copied aside nor removed
    slate = Slate(Path.cwd(), stage["setup"], keep, work)
    # Always: an outage is tried again even in a stage with `retry = 0`.
    slate.snapshot()

    first: tuple[str, list[str]] | None = None  # the first failure of the code's own: what makes it flaky
    outages: list[str] = []  # each outage an attempt was tried again after
    waits = list(OUTAGE_WAITS)
    why_again = ""
    n = 0
    while True:
        n += 1
        if n > 1:
            # Back to how the runner was before `before`, so the retry is the first attempt again.
            print(f"::group::Reset before attempt {n}", flush=True)
            reset_started = time.time()
            try:
                done_lines = slate.reset(stage.get("reset", []), attempt_env, cwd)
            except ResetError as e:
                print(f"The reset failed: {e}", flush=True)
                print("::endgroup::", flush=True)
                errs = [f"The reset before attempt {n} failed: {e}", *first[1][:6]] if first else [str(e)]
                write({**base, "status": "failed", "attempts": n - 1, "failed_command": first[0] if first else "",
                       "errors": errs, "first_errors": first[1] if first else [], "duration": round(time.time() - started)})
                print(f"::error title={label}: reset failed::{escape_annotation(str(e))}")
                summary(f"### ❌ {label}: the reset before attempt {n} failed, so it was not retried\n\n"
                        f"```\n{e}\n```\n")
                return 1
            for line in done_lines or ["nothing to undo"]:
                print(f"  {line}", flush=True)
            print(f"Reset in {time.time() - reset_started:.1f} s", flush=True)
            print("::endgroup::", flush=True)
            print(f"::group::Attempt {n} of {stage['name']} ({why_again})", flush=True)
        attempt_env = slate.attempt_env(env, n)
        setup_failed = None
        for cmd in stage["before"]:
            log: list[str] = []
            if run(cmd, attempt_env, cwd, log) != 0:
                setup_failed = (cmd, what_failed(log)[0], outage(log))
                break
        if not setup_failed:
            log = []
            cmd = services_up(stage.get("services") or [], attempt_env, cwd, log)
            if cmd:
                services_logs(stage.get("services") or [], attempt_env, cwd, "the services did not start")
                setup_failed = (cmd, what_failed(log)[0], outage(log))
        if setup_failed:
            if n > 1:
                print("::endgroup::", flush=True)
            cmd, errs, cause = setup_failed
            if cause and waits:
                why_again = again_after(label, cause, waits.pop(0), outages)
                continue
            # A setup failure is not a flaky test: not retried, reported as setup (or as the outage).
            write({**base, "status": "failed", "attempts": n - 1, "failed_command": cmd, "errors": errs,
                   "first_errors": first[1] if first else [], "duration": round(time.time() - started),
                   **({"outage": cause} if cause else {}), **({"outages": outages} if outages else {})})
            title = f"{label}: {cause}" if cause else f"{label}: setup failed"
            print(f"::error title={title}::{escape_annotation(cmd + chr(10) + chr(10).join(errs))}")
            if cause:
                summary(f"### 🌐 {label}: {cause}\n\nNot the code: still failing after {n} attempts.\n\n"
                        f"```\n$ {cmd}\n" + "\n".join(errs) + "\n```\n")
            return 1
        ok, failed_cmd, log, failed_cmds = attempt(stage["run"], attempt_env, cwd, bool(stage.get("keep-going")))
        if n > 1:
            print("::endgroup::", flush=True)
        if ok:
            inner = reported_flaky(log)
            status = "passed" if first is None and not inner else "flaky"
            result = {**base, "status": status, "attempts": n, "duration": round(time.time() - started)}
            if outages:
                result["outages"] = outages
                summary(f"### 🌐 {label} passed on attempt {n}, after: {'; '.join(dict.fromkeys(outages))}\n\n"
                        "Not the code: an outside service failed, and the attempt was tried again.\n\n")
            if inner and not first:
                # The stage passed, but its tests failed once inside it: what the services said
                # then is the only way to find out why (stellar's Realtime that delivered nothing
                # for minutes was lost this way).
                for diag in stage["on-failure"]:
                    print(f"::group::Diagnostics (flaky): {diag}", flush=True)
                    run(diag, attempt_env, cwd, [])
                    print("::endgroup::", flush=True)
                services_logs(stage.get("services") or [], attempt_env, cwd, "flaky")
                result.update(first_errors=inner, failed_command="(the test runner retried these itself)")
                print(f"::warning title=Flaky: {label}::{escape_annotation(chr(10).join(inner))}")
                summary(f"### ⚠️ {label}: flaky tests passed on the runner's own retry\n\n```\n"
                        + "\n".join(inner) + "\n```\n")
            if first:
                result.update(failed_command=first[0], first_errors=first[1])
                if first[2]:
                    result["first_failed_tests"] = first[2]
                    annotate_tests(f"Flaky: {label}", first[2], "warning")
                msg = f"Failed on an attempt and passed on attempt {n}.\n$ {first[0]}\n" + "\n".join(first[1][:6])
                print(f"::warning title=Flaky: {label}::{escape_annotation(msg)}")
                summary(f"### ⚠️ {label} is flaky\n\nFailed on an attempt, passed on attempt {n}.\n\n"
                        f"```\n$ {first[0]}\n" + "\n".join(first[1]) + "\n```\n")
            write(result)
            return 0
        errs, tests = what_failed(log)
        cause = outage(log)
        # Before the reset, so they see the failed state.
        for diag in stage["on-failure"]:
            print(f"::group::Diagnostics: {diag}", flush=True)
            run(diag, attempt_env, cwd, [])
            print("::endgroup::", flush=True)
        services_logs(stage.get("services") or [], attempt_env, cwd, "failed")
        if cause and waits:
            why_again = again_after(label, cause, waits.pop(0), outages)
            continue
        if not cause:
            if first is None:
                first = (failed_cmd, errs, tests)
            if retries > 0:
                retries -= 1
                why_again = "a retry from a clean slate"
                continue
        break

    write({**base, "status": "failed", "attempts": n, "failed_command": failed_cmd, "errors": errs,
           "first_errors": first[1] if first else errs, "duration": round(time.time() - started),
           **({"failed_tests": tests} if tests else {}),
           **({"failed_commands": failed_cmds} if len(failed_cmds) > 1 else {}),
           **({"outage": cause} if cause else {}), **({"outages": outages} if outages else {})})
    title = f"{label}: {cause}" if cause else f"{label} failed"
    cmds = "\n".join(f"$ {c}" for c in failed_cmds) or f"$ {failed_cmd}"
    print(f"::error title={title}::{escape_annotation(cmds + chr(10) + chr(10).join(errs))}")
    if not cause:
        annotate_tests(label, tests)
    head = (f"### 🌐 {label}: {cause}\n\nNot the code: still failing after {n} attempts.\n\n" if cause
            else f"### ❌ {label} failed ({n} attempt{'s' if n > 1 else ''})\n\n")
    body = tests_block(tests) if tests else "```\n" + "\n".join(errs) + "\n```\n"
    summary(head + "```\n" + cmds + "\n```\n\n" + body)
    return 1


def again_after(label: str, cause: str, wait: int, outages: list[str]) -> str:
    """Note an outage and wait it out; what the next attempt's log group says it is for."""
    outages.append(cause)
    print(f"::notice title={label}: {cause}::Not the code. Trying again in {wait} s, from a clean slate "
          "(this does not use the stage's retry).", flush=True)
    time.sleep(wait)
    return f"after: {cause}"


if __name__ == "__main__":
    sys.exit(main())

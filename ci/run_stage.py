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
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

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


def escape_annotation(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


# Process groups of every command run so far: what an attempt left running in the background
# (a server started with `&`) is stopped before the next one.
GROUPS: list[int] = []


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


def attempt(commands: list[str], env: dict, cwd: str) -> tuple[bool, str, list[str]]:
    log: list[str] = []
    for cmd in commands:
        code = run(cmd, env, cwd, log)
        if code != 0:
            log.append(f"(command exited with status {code})\n")
            return False, cmd, log
    return True, "", log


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
    env.update(stage["env"])
    env["CI_STAGE"] = stage["name"]
    cwd = stage.get("working-directory") or "."

    tries = 1 + int(stage.get("retry", 1))
    # Outside the checkout: the copies the reset puts back.
    work = Path(tempfile.mkdtemp(prefix=f"ci-slate-{sid}.", dir=os.environ.get("RUNNER_TEMP") or None))
    keep = [RESULTS, work] + [Path(os.environ[v]) for v in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH")
                              if os.environ.get(v)]
    slate = Slate(Path.cwd(), stage["setup"], keep, work)
    if tries > 1:
        slate.snapshot()

    first: tuple[str, list[str]] | None = None
    for n in range(1, tries + 1):
        if n > 1:
            # Back to how the runner was before `before`, so the retry is the first attempt again.
            print(f"::group::Reset before attempt {n} of {tries}", flush=True)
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
            print(f"::group::Retry {n - 1} of {stage['name']} (attempt {n} of {tries})", flush=True)
        attempt_env = slate.attempt_env(env, n)
        setup_failed = None
        for cmd in stage["before"]:
            log: list[str] = []
            if run(cmd, attempt_env, cwd, log) != 0:
                setup_failed = (cmd, error_lines(log))
                break
        if setup_failed:
            if n > 1:
                print("::endgroup::", flush=True)
            cmd, errs = setup_failed
            # A setup failure is not a flaky test: not retried, reported as setup.
            write({**base, "status": "failed", "attempts": n - 1, "failed_command": cmd, "errors": errs,
                   "first_errors": first[1] if first else [], "duration": round(time.time() - started)})
            print(f"::error title={label}: setup failed::{escape_annotation(cmd + chr(10) + chr(10).join(errs))}")
            return 1
        ok, failed_cmd, log = attempt(stage["run"], attempt_env, cwd)
        if n > 1:
            print("::endgroup::", flush=True)
        if ok:
            inner = reported_flaky(log)
            status = "passed" if first is None and not inner else "flaky"
            result = {**base, "status": status, "attempts": n, "duration": round(time.time() - started)}
            if inner and not first:
                result.update(first_errors=inner, failed_command="(the test runner retried these itself)")
                print(f"::warning title=Flaky: {label}::{escape_annotation(chr(10).join(inner))}")
                summary(f"### ⚠️ {label}: flaky tests passed on the runner's own retry\n\n```\n"
                        + "\n".join(inner) + "\n```\n")
            if first:
                result.update(failed_command=first[0], first_errors=first[1])
                msg = f"Failed on attempt 1 and passed on attempt {n}.\n$ {first[0]}\n" + "\n".join(first[1][:6])
                print(f"::warning title=Flaky: {label}::{escape_annotation(msg)}")
                summary(f"### ⚠️ {label} is flaky\n\nFailed on attempt 1, passed on attempt {n}.\n\n"
                        f"```\n$ {first[0]}\n" + "\n".join(first[1]) + "\n```\n")
            write(result)
            return 0
        errs = error_lines(log)
        if first is None:
            first = (failed_cmd, errs)
        # Before the reset, so they see the failed state.
        for diag in stage["on-failure"]:
            print(f"::group::Diagnostics: {diag}", flush=True)
            run(diag, attempt_env, cwd, [])
            print("::endgroup::", flush=True)

    assert first is not None
    write({**base, "status": "failed", "attempts": tries, "failed_command": failed_cmd, "errors": errs,
           "first_errors": first[1], "duration": round(time.time() - started)})
    print(f"::error title={label} failed::{escape_annotation('$ ' + failed_cmd + chr(10) + chr(10).join(errs))}")
    summary(f"### ❌ {label} failed ({tries} attempt{'s' if tries > 1 else ''})\n\n```\n$ {failed_cmd}\n"
            + "\n".join(errs) + "\n```\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())

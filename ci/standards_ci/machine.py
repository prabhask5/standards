"""A machine for a session: a runner of GitHub's that stays and takes commands (docs/machines.md is the
interface, ARCHITECTURE.md § Machines for sessions why it is so).

    standards machine hello    proves to the gateway which run this is, and gets this machine's key
    standards machine run      gets the repository's tools ready, then runs devbox's `qa` and watches it
    standards machine close    tells the gateway that it is over, however it ended

What a machine is told and answers is the session's and never reaches the run's log, which may be public."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

from . import apple, config, discover, providers, runner, shell
from .adapters import Context

VERSION = 1
SYSTEMS = {"linux": "ubuntu-24.04", "macos": apple.LABEL}
IDLE = 10 * 60          # seconds without a command
LONGEST = 350 * 60      # GitHub ends a job after six hours: before that it ends by itself
GRACE = 20              # seconds `qa` has to end when it is told to
KIT = Path(__file__).resolve().parents[2]
HERE = ("127.0.0.1", "localhost", "[::1]")  # an address on the machine itself: the stand-in answers there


def is_one(run: dict) -> bool:
    """Whether a run of GitHub's list is a machine, which says nothing of the commit it was started at
    (templates/ci.yml, run-name)."""
    return run.get("event") == "workflow_dispatch" and str(run.get("display_title", "")).startswith("Machine (")


class Refused(Exception):
    pass


class Over(Exception):
    """The gateway does not want this machine any more."""


def folder() -> Path:
    return Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "machine"


def owner() -> str:
    return tomllib.loads((KIT / "standard.toml").read_text())["owner"]


def checked(address: str) -> str:
    """The gateway's address, or Refused: the key goes there, so nothing between may read it."""
    at = urllib.parse.urlsplit(address.strip())
    if at.username or at.password or at.query or at.fragment or not at.hostname:
        raise Refused("the address is not one of a machine: https://host/path and nothing more")
    if at.scheme != "https" and not (at.scheme == "http" and tried(address)):
        raise Refused("the address has to be https")
    return address.strip().rstrip("/")


def tried(address: str) -> bool:
    return urllib.parse.urlsplit(address.strip()).netloc.rpartition(":")[0] in HERE


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kw):
        return None  # a key is for the address that was given, and for no other


_open = urllib.request.build_opener(_Stay).open


def post(url: str, bearer: str, body: dict, tries: int = 1, pause: float = 3) -> dict:
    """One letter to the gateway. An answer of 5xx or none is tried again; 410 ends the machine."""
    data = json.dumps(body).encode()
    for n in range(1, tries + 1):
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {bearer}", "Content-Type": "application/json", "User-Agent": "standards-machine"})
        try:
            with _open(req, timeout=15) as r:
                got = r.read()
            return json.loads(got) if got.strip() else {}
        except urllib.error.HTTPError as e:
            if e.code == 410:
                raise Over from None
            if e.code < 500 or n == tries:
                raise Refused(f"the gateway answered {e.code}") from None
        except (OSError, ValueError) as e:
            if n == tries:
                raise Refused(f"the gateway did not answer ({type(e).__name__})") from None
        time.sleep(pause * n)
    raise AssertionError


def signed(audience: str) -> str:
    """GitHub's word on which run this is, for one reader."""
    ask, bearer = (os.environ.get(k, "") for k in ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"))
    if not (ask and bearer):
        raise Refused("GitHub does not vouch for this run: the workflow lacks `id-token: write`")
    req = urllib.request.Request(f"{ask}&audience={urllib.parse.quote(audience, safe='')}", headers={"Authorization": f"Bearer {bearer}"})
    for n in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)["value"]
        except (OSError, ValueError, KeyError) as e:
            if n == 3:
                raise Refused(f"GitHub did not vouch for this run ({type(e).__name__})") from None
            time.sleep(3 * n)
    raise AssertionError


def arch() -> str:
    return "arm64" if platform.machine() in ("arm64", "aarch64") else "amd64"


# ---- hello ----------------------------------------------------------------------------------------


def hello(root: Path, system: str, address: str, session: str) -> dict:
    """Says which run this is and gets the machine's key, which is kept for the steps after this one."""
    address = checked(address)
    at = urllib.parse.urlsplit(address)
    began = time.time()
    said = post(f"{address}/hello", signed(f"{at.scheme}://{at.netloc}"), {
        "version": VERSION, "session": session, "system": system, "arch": arch(), "repository": os.environ.get("GITHUB_REPOSITORY", ""),
        "run": int(os.environ.get("GITHUB_RUN_ID") or 0), "attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT") or 1),
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip(),
        "ends": int(began + LONGEST), "idle": IDLE}, tries=5)
    if not isinstance(said.get("key"), str) or not said["key"]:
        raise Refused("the gateway gave no key")
    known = {"address": address, "key": said["key"], "system": system, "ends": int(began + LONGEST)}
    folder().mkdir(parents=True, exist_ok=True)
    file = folder() / "known.json"
    file.touch(0o600)
    file.write_text(json.dumps(known))
    return known


def known() -> dict | None:
    try:
        return json.loads((folder() / "known.json").read_text())
    except (OSError, ValueError):
        return None


def tell(state: str, tries: int = 1, **more) -> None:
    """How this machine stands. A letter that is lost changes nothing; one that is answered 410 ends it."""
    k = known()
    if not k:
        return
    try:
        post(f"{k['address']}/state", k["key"], {"state": state, **more}, tries=tries)
    except Refused as e:
        print(f"standards: the gateway was not told {state!r}: {e}", flush=True)


# ---- What the repository needs --------------------------------------------------------------------


def suites(root: Path) -> list[config.Suite]:
    """The repository's suites. A mistake in tests/ci.toml is no reason to have no machine: it is what the
    session may be there to mend."""
    try:
        return list(discover.suites(root, config.load(root)).values())
    except config.ConfigError as e:
        print("standards: tests/ci.toml is not read: " + "; ".join(e.problems), flush=True)
        return discover.found(root)


def needs(root: Path, system: str) -> dict:
    """The entry of actions/job for this machine: every toolchain any suite uses, and the cache of the one that
    takes longest to build."""
    jobs = []
    for s in suites(root):
        one = {"id": s.name, "suite": s.name, "runner": s.runner, "dir": s.dir, "tier": 1, "services": [], "machines": [], "container": False,
               "builds": [], "release": None, "limit_s": 60, "runs_on": SYSTEMS[system], "shard": [1, 1]}
        jobs.append((s, runner.entry(root, one)))
    first = lambda key: next((e[key] for _, e in jobs if e[key]), "")
    weight = {"nextest": 5, "playwright": 4, "package-scripts": 3, "go": 2}
    heavy = max((x for x in jobs if x[1]["cache"]), key=lambda x: weight.get(x[0].runner, 1), default=None)
    return {"id": "machine", "machine": True, "tier": 1, "runs_on": SYSTEMS[system], "node": first("node"), "go": first("go"),
            "tools": ",".join(sorted({t for _, e in jobs for t in e["tools"].split(",")} - {""})), "machines": False, "docker": system == "linux",
            "cache": heavy[1]["cache"] if heavy else "", "cache_of": heavy[1]["id"] if heavy else "", "cache_paths": heavy[1]["cache_paths"] if heavy else "", "jobs": ""}


class Bench(providers.Bench):
    """Tells the gateway each step, does none twice, and goes on where one fails: a machine without its browsers
    is still a machine."""

    def __init__(self):
        super().__init__()
        self.lacks: list[str] = []

    def step(self, name: str, work, tries: int = providers.TRIES, pause: float = 5) -> object:
        tell("preparing", doing=name)
        try:
            return super().step(name, work, tries, pause)
        except (providers.Failed, providers.Theirs) as e:
            self.lacks.append(f"{name}: {str(e).strip().splitlines()[-1][:300]}")
            return None


def prepare(root: Path, system: str, out: Path) -> tuple[dict[str, str], Bench]:
    """Every tool and package the repository's suites need, once. (what the environment gets, what was done)"""
    bench, env, done = Bench(), {"CARGO_INCREMENTAL": "0", "CARGO_PROFILE_DEV_DEBUG": "line-tables-only", "CARGO_PROFILE_TEST_DEBUG": "line-tables-only"}, set()
    out.mkdir(parents=True, exist_ok=True)
    env["PATH"] = os.pathsep.join(p for p in (apple.path() if system == "macos" else "", os.environ.get("PATH", "")) if p)
    base = lambda s: Context(root=root, dir=(root / s.dir).resolve(), out=out, suite=replace(s, builds={}, services=[], machines=[], release=None), env=env)
    whole = Context(root=root, dir=root, out=out, suite=config.Suite(name="machine"), env=env)
    if system == "linux" and os.path.exists("/dev/kvm"):  # virtual machines, and Android's emulator
        bench.step("KVM", lambda: providers.must(whole, "sudo chmod 666 /dev/kvm", limit=20))
        android = os.environ.get("ANDROID_HOME", "")
        if android:
            env["PATH"] = os.pathsep.join([f"{android}/emulator", f"{android}/platform-tools", f"{android}/cmdline-tools/latest/bin", env["PATH"]])
    if system == "macos":
        apple.prepare(whole, bench)
    for s in suites(root):
        ctx, r = base(s), s.runner or ""
        here = lambda f: (ctx.dir / f).is_file()
        for kind, wanted, work in (
                ("node", r in providers.NODE or here("package.json"), lambda: providers.node(ctx, bench, True)),
                ("go", r in providers.GO - {"secrets"} and here("go.mod"), lambda: bench.step("Go modules", lambda: providers.modules(ctx))),
                ("rust", (r in providers.RUST or here("Cargo.toml")) and here("Cargo.toml"), lambda: (bench.step("Rust toolchain", lambda: providers.rust(ctx)), bench.step("crates", lambda: providers.crates(ctx)))),
                ("python", r in providers.PYTHON, lambda: bench.step("Python packages", lambda: providers.python(ctx))),
                ("browsers", r == "playwright", lambda: providers.browsers(ctx, bench, True))):
            if wanted and (kind, s.dir) not in done:
                done.add((kind, s.dir))
                try:
                    work()
                except (providers.Failed, providers.Theirs) as e:
                    bench.lacks.append(f"{kind}: {str(e).strip().splitlines()[-1][:300]}")
    return env, bench


VERSIONS = {"node": "node --version", "npm": "npm --version", "go": "go version", "rust": "rustc --version", "python": "python3 --version", "docker": "docker --version",
            "adb": "adb version", "xcode": "xcodebuild -version", "swift": "swift --version", "axe": "axe --version"}


def tools(root: Path, env: dict[str, str]) -> dict[str, str]:
    out = {}
    for name, command in VERSIONS.items():
        done = shell.run(f"command -v {command.split()[0]} >/dev/null && {command}", root, env=env, limit=60)
        if done.ok and (m := re.search(r"Swift version (\d[\w.-]*)", done.output) or re.search(r"(\d+\.\d+[\w.-]*)", done.output)):
            out[name] = m[1]
    return out


# ---- qa -------------------------------------------------------------------------------------------


def program(system: str, address: str, to: Path) -> list[str]:
    """devbox's `qa`, from its latest release, once GitHub vouches that standards built it from devbox."""
    if tried(address):
        return [sys.executable, str(KIT / "tests/fakes/machine/qa.py")]
    name, repo = f"qa-{'darwin' if system == 'macos' else 'linux'}-{arch()}", f"{owner()}/devbox"
    to.mkdir(parents=True, exist_ok=True)

    def gh(*args: str) -> None:
        done = subprocess.run(["gh", *args], cwd=to, capture_output=True, text=True, timeout=300)
        if done.returncode:
            raise Refused(f"{name}: {(done.stderr or done.stdout).strip().splitlines()[-1][:300] if (done.stderr or done.stdout).strip() else 'gh failed'}")

    for n in range(1, 4):
        try:
            gh("release", "download", "--repo", repo, "--pattern", name, "--clobber")
            break
        except (Refused, subprocess.TimeoutExpired) as e:
            if n == 3:
                raise Refused(f"devbox's latest release gave no {name}: {e}") from None
            time.sleep(5 * n)
    gh("attestation", "verify", name, "--repo", repo, "--signer-workflow", f"{owner()}/standards/.github/workflows/standards.yml")
    (to / name).chmod(0o755)
    return [str(to / name)]


NOT_ITS = re.compile(r"^(ACTIONS_|GITHUB_TOKEN$|GH_TOKEN$|STANDARDS_|INPUT_|MACHINE_)")


def watch(command: list[str], root: Path, env: dict[str, str], ends: float, out: Path, now=time.time, every: float = 2, idle: float = IDLE) -> tuple[str, str]:
    """Runs `qa` until it ends or its time is over. (why it ended, its last words, which only the gateway hears)"""
    alive = Path(env["QA_ALIVE"])
    alive.touch()
    stopped: list[int] = []
    before = {s: signal.signal(s, lambda n, _f: stopped.append(n)) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        with open(out, "wb") as sink:
            p = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT, start_new_session=True)
            while True:
                try:
                    code = p.wait(timeout=every)
                    why = "exit" if code == 0 else "failed"
                    break
                except subprocess.TimeoutExpired:
                    why = ("cancelled" if stopped else "limit" if now() > ends else
                           "idle" if now() - (alive.stat().st_mtime if alive.exists() else 0) > idle else "")
                    if why:
                        end(p)
                        break
    finally:
        for s, h in before.items():
            signal.signal(s, h)
    return why, shell.tail(out.read_text(errors="replace"), 20, 2000)


def end(p: subprocess.Popen) -> None:
    """Asks `qa` to end, and everything it started; then ends what is left."""
    for sign, wait in ((signal.SIGTERM, GRACE), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sign)
            p.wait(timeout=wait)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


def run(root: Path) -> str:
    """Everything after the hello. Why it ended."""
    k = known()
    if not k:
        raise Refused("this machine was not let in")
    here = folder()
    try:
        env, bench = prepare(root, k["system"], here / "prepare")
        tell("preparing", doing="qa")
        command = program(k["system"], k["address"], here / "bin")
        (here / "alive").touch()
        whole = {**{n: v for n, v in os.environ.items() if not NOT_ITS.match(n)}, **env, "QA_ADDRESS": k["address"], "QA_KEY": k["key"], "QA_FOLDER": str(root.resolve()),
                 "QA_SYSTEM": k["system"], "QA_ENDS": str(k["ends"]), "QA_ALIVE": str(here / "alive")}
        tell("ready", tries=5, folder=str(root.resolve()), tools=tools(root, env), lacks=bench.lacks)
    except Over:
        return over("cancelled")
    except (Refused, OSError, subprocess.SubprocessError) as e:
        return over("failed", str(e))
    return over(*watch([*command, "machine"], root, whole, k["ends"], here / "qa.log"))


def over(why: str, says: str = "") -> str:
    (folder() / "over").write_text(why)
    try:
        tell("ended", tries=3, why=why, says=says)
    except Over:
        pass
    print(f"This machine is over: {why}.", flush=True)
    return why


def close(root: Path) -> int:
    """After everything, also where the run was cancelled or a step before `run` failed. On a machine that tries
    itself it is what decides: the stand-in for the gateway saw what `qa` did."""
    k = known()
    if k and not (folder() / "over").exists():
        over("cancelled" if os.environ.get("MACHINE_CANCELLED") == "true" else "failed", "" if os.environ.get("MACHINE_CANCELLED") == "true" else "the machine could not be made ready")
    code = 0
    if k and tried(k["address"]):
        with _open(urllib.request.Request(f"{k['address']}/verdict"), timeout=30) as r:
            verdict = json.load(r)
        print("\n".join(verdict["said"]))
        code = 0 if verdict["good"] else 1
    shutil.rmtree(folder(), ignore_errors=True)
    return code


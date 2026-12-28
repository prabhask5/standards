"""`standards machine`: a machine of GitHub's, or of another service the owner connected, for whoever works in this checkout, an agent above all, for what this
computer is too small for or is no system of (docs/machines.md). It is started in this checkout's repository, gets the
checkout as it is, and runs what it is told until nobody needs it.

The machine and this command cannot call each other, so both call the dashboard, which passes on what they say."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shlex
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import agents, config, door, github, machine, machines, remote, worker

COMES = 25 * 60     # seconds a machine may take to be there: GitHub gives up on a Mac after 15 minutes
WAIT = 20
WORDS = {"asked": "waits for GitHub"}


class Refused(Exception):
    """There is no machine; the text says why, and what helps."""


class No(Refused):
    """The dashboard said no: nothing was begun. After any other failure something may have been."""


class Lost(Exception):
    """The machine is gone, or the dashboard does not know it any more."""


def dashboard() -> str:
    """Where both sides meet: this standard's dashboard."""
    at = agents.dashboard()
    if not at:
        raise Refused("this standard has no dashboard, over which a machine and this computer talk (docs/dashboard.md); its address belongs in standard.toml, [dashboard]")
    return at


def ask(method: str, url: str, secret: str = "", data=None, timeout: float = 60, to: Path | None = None, tries: int = 6):
    for n in range(1, tries + 1):
        body = data.open("rb") if isinstance(data, Path) else data
        head = {"User-Agent": "standards-machine", **({"Authorization": f"Bearer {secret}"} if secret else {}), **({"Content-Type": "application/octet-stream"} if data is not None else {})}
        if isinstance(data, Path):
            head["Content-Length"] = str(data.stat().st_size)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, method=method, headers=head), timeout=timeout) as r:
                if to:
                    with to.open("wb") as f:
                        while part := r.read(1 << 20):
                            f.write(part)
                    return {}
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            said = e.read().decode("utf-8", "replace").strip()[:300]
            if e.code == 404 and said == worker.NO_HOST:  # a new version of the dashboard is coming up
                if n == tries:
                    raise Refused("the dashboard is not there") from None
            elif e.code in (404, 410):
                raise Lost(said) from None
            elif e.code < 500 or n == tries:
                raise (No if e.code < 500 else Refused)(f"the dashboard answered {e.code}: {said}") from None
        except (OSError, ValueError) as e:
            if n == tries:
                raise Refused(f"the dashboard does not answer ({getattr(e, 'reason', e)})") from None
        finally:
            if isinstance(data, Path):
                body.close()
        time.sleep(min(2 * n, 10))
    raise AssertionError


def kept() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "standards/machines"


class One:
    """The machine of a checkout, one of each system. What is known of it lies in a file only this person can read."""

    def __init__(self, root: Path, system: str):
        self.root, self.system = root.resolve(), system
        self.file = kept() / f"{hashlib.sha256(str(self.root).encode()).hexdigest()[:16]}-{system}.json"
        try:
            self.is_ = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.is_ = {}

    @property
    def at(self) -> str:
        return f"{self.is_['dashboard']}/hooks/machines/{self.is_['id']}"

    def keep(self, **more) -> None:
        self.is_.update(more)
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file.touch(0o600)
        self.file.write_text(json.dumps(self.is_))

    @property
    def title(self) -> str:
        return self.is_.get("title") or "GitHub"

    @property
    def url(self) -> str:
        """Where a person sees it."""
        return f"{self.is_['dashboard']}/machines" if self.is_.get("on") else f"https://github.com/{self.is_['repo']}/actions/runs/{self.is_['run']}"

    @property
    def before(self) -> Path:
        """The machine that was here and has ended: what its commands said can still be asked for."""
        return self.file.with_suffix(".was")

    def forget(self, ended: bool = False) -> None:
        self.is_ = {}
        if ended and self.file.exists():
            self.file.replace(self.before)
        self.file.unlink(missing_ok=True)
        if not ended:
            self.before.unlink(missing_ok=True)

    def was(self) -> "One | None":
        """That one, to ask it."""
        try:
            one = One(self.root, self.system)
            one.is_ = json.loads(self.before.read_text())
            return one
        except (OSError, ValueError):
            return None

    def ask(self, method: str, path: str = "", data=None, **kw):
        return ask(method, self.at + path, self.is_["secret"], data, **kw)

    def work(self, **what) -> int:
        """Leaves a piece of work for the machine; its number. (The branch is for the owner, who sees whose machine it is.)"""
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        return self.ask("POST", "/work", json.dumps({"id": secrets.token_hex(8), **({"branch": branch} if branch else {}), **what}).encode())["n"]

    def comes(self) -> bool:
        """Whether GitHub still has the run that becomes the machine."""
        try:
            return bool(self.is_.get("run")) and github.get(f"repos/{self.is_['repo']}/actions/runs/{self.is_['run']}")["status"] != "completed"
        except github.Error as e:
            return e.status != 404

    def stands(self) -> dict | None:
        """How it stands, or None where there is none."""
        if not self.is_:
            return None
        try:
            now = self.ask("GET")
            self.keep(called=True)
        except Lost:  # before its first word nobody but GitHub knows of it: whoever asked may have had to go meanwhile
            now = {"is": "", "going": [], "stands": {"state": "asked" if not self.is_.get("called") and self.comes() else "ended"}}
        if now["stands"]["state"] == "ended":
            self.forget(ended=True)
            return None
        return now


def fits(one: One, on: str, long: bool) -> bool:
    """Whether the machine that is there is of the kind that is asked for."""
    has = one.is_.get("on") or "github"
    return (not on or on == has) and not (long and has == "github")


def start(one: One, say=lambda text: print(text, file=sys.stderr, flush=True), on: str = "", long: bool = False) -> dict:
    """The machine of this checkout, once it is ready; a new one where there is none."""
    now = one.stands()
    if now and not fits(one, on, long):
        raise Refused("this checkout has a machine of " + one.title + " already: `standards machine stop` ends it, and then another can come")
    if not now:
        _begin(one, say, on, long)
        now = {"is": "", "stands": {"state": "asked"}}
    elif now["stands"]["state"] == "asked":
        say(f"The one asked for before still waits for GitHub: {one.url}")
    try:
        return _ready(one, now, say)
    except BaseException:
        if now["stands"]["state"] != "ready":
            stop(one)
        raise


def _away(one: One, say, on: str, long: bool, about: dict) -> None:
    """One of another service. That this may be done here is shown by a name in the repository that says which machine,
    and with what secret's fingerprint: whoever may push can leave it there, nobody else can, and it holds nothing. The
    dashboard takes it away again."""
    at, repo = dashboard(), about["full_name"]
    secret, id_ = secrets.token_urlsafe(32), secrets.token_hex(12)
    session = hashlib.sha256(secret.encode()).hexdigest()
    nothing = subprocess.run(["git", "mktree"], cwd=one.root, input=b"", capture_output=True).stdout.decode().strip()
    who = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "standards"), ("EMAIL", "standards@example.com"))}
    commit = remote._git(one.root, "commit-tree", nothing, "-m", "A machine is asked for", env=who)
    try:
        remote._git(one.root, "push", "--quiet", "--no-verify", "origin", f"{commit}:refs/standards/machines/{id_}-{session}")
    except remote.Refused as e:
        raise Refused(f"a machine of another service needs the right to push to {repo}, and the push was refused ({e})") from None
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=one.root, capture_output=True, text=True).stdout.strip()
    had = one.before.read_bytes() if one.before.exists() else None
    one.keep(dashboard=at, id=id_, secret=secret, repo=repo, run=None, sent=[], on=on, called=True)  # (first: whoever is interrupted now has it all the same)
    try:
        got = ask("POST", f"{at}/hooks/machines/{id_}/away", data=json.dumps({"repository": repo, "session": session, "system": one.system, "on": on, "long": long, "branch": branch}).encode())
    except No:
        one.forget()
        if had:  # what the machine before it said can still be asked for
            one.before.write_bytes(had)
        raise
    one.keep(on=got["on"], title=got["title"])
    say(f"A machine of {got['title']}'s is asked for ({one.system}). It sleeps between two commands, and is yours for days")


def _begin(one: One, say, on: str = "", long: bool = False) -> None:
    at, repo = dashboard(), github.here(one.root)
    try:
        about = github.get(f"repos/{repo}")
    except github.Error as e:
        raise Refused(f"{repo}: {e}") from None
    room = ask("GET", f"{at}/hooks/machines?" + urllib.parse.urlencode({"system": one.system, "private": str(about["private"]).lower(), "away": "true", "on": on, "long": str(long).lower()}))
    if not room["room"]:
        raise Refused(f"no machine now: {room['why']}. Run it here, or try again later")
    if (long or on not in ("", "github")) and "on" not in room:
        raise Refused("the dashboard is an older one, which knows no other service than GitHub yet")
    if room.get("on", "github") != "github":
        return _away(one, say, room["on"], long, about)
    secret, id_ = secrets.token_urlsafe(32), secrets.token_hex(12)
    try:
        run = github.call("POST", f"repos/{repo}/actions/workflows/ci.yml/dispatches", {"ref": about["default_branch"], "return_run_details": True, "inputs": {
            "system": one.system, "address": f"{at}/hooks/machines/{id_}", "session": hashlib.sha256(secret.encode()).hexdigest()}})
    except github.Error as e:
        raise Refused(f"{repo} cannot start a machine: " + ("its .github/workflows/ci.yml is an older one; the standard's pull request there brings the new one" if e.status == 422 else str(e))) from None
    one.keep(dashboard=at, id=id_, secret=secret, repo=repo, run=run.get("workflow_run_id"), sent=[])
    say(f"A machine of GitHub's is asked for ({one.system}): {one.url}")


def _ready(one: One, now: dict, say) -> dict:
    began, looked = time.monotonic(), time.monotonic()
    while now["stands"]["state"] != "ready":
        if now["stands"]["state"] == "ended":
            raise Refused("the machine did not come up: " + (now["stands"].get("says") or now["stands"].get("why") or "it ended"))
        try:
            new = one.ask("GET", f"?wait={WAIT}&was={urllib.parse.quote(now['is'])}", timeout=WAIT + 30)
            if not one.is_.get("called"):
                one.keep(called=True)
            if new["is"] != now["is"] and new["stands"].get("doing"):
                say(f"  {new['stands']['doing']}")
            now = new
        except Lost:  # it has not called yet
            if one.is_.get("on"):
                raise Refused("the dashboard does not know the machine any more") from None
            if time.monotonic() - looked > 15:
                looked = time.monotonic()
                if one.is_["run"] and not one.comes():
                    raise Refused("GitHub had no machine to give, or it did not begin. Try again, or run it here") from None
            time.sleep(3)
        if time.monotonic() - began > COMES:
            raise Refused("GitHub gave no machine within 25 minutes")
    for lack in now["stands"].get("lacks") or []:
        say(f"  it lacks {lack}")
    return now


def send(one: One, now: dict) -> None:
    """The checkout as it is now, uncommitted and new files too, but nothing git ignores."""
    commit = remote.snapshot(one.root)
    git = lambda *a, ok=True: remote._git(one.root, *a) if ok else subprocess.run(["git", *a], cwd=one.root, capture_output=True).returncode == 0
    if one.is_["sent"] and git("rev-parse", f"{one.is_['sent'][-1]}^{{tree}}", f"{one.is_['sent'][-1]}^") == git("rev-parse", f"{commit}^{{tree}}", f"{commit}^"):
        return  # as it was
    there = [c for c in [*(now["stands"].get("has") or []), *one.is_["sent"][-3:]] if git("cat-file", "-e", f"{c}^{{commit}}", ok=False)]
    with tempfile.TemporaryDirectory() as d:
        bundle, ref = Path(d) / "bundle", f"{worker.OURS}-{secrets.token_hex(4)}"
        # (A bundle needs a name for what is in it: one of its own, gone again at once.)
        git("update-ref", ref, commit)
        try:
            remote._git(one.root, "-c", "pack.compression=9", "bundle", "create", "-q", str(bundle), ref, "--not", *there)
        finally:
            git("update-ref", "-d", ref)
        if bundle.stat().st_size > 90_000_000:
            raise Refused("what is new in this checkout is larger than 90 MB")
        one.ask("PUT", "/files", bundle, timeout=600)
    done = finished(one, one.work(do="take", commit=commit))
    if done["code"]:
        raise Refused(f"the machine could not take the checkout: {done.get('says')}")
    one.keep(sent=[*one.is_["sent"][-3:], commit])


def finished(one: One, n: int, out=None) -> dict:
    """Follows a piece of work to its end; what it prints goes to `out` as it comes."""
    at = 0
    while True:
        got = one.ask("GET", f"/work/{n}?from={at}&wait={WAIT}", timeout=WAIT + 30)
        if out:
            if got["lost"]:
                out.write(f"\n[… {got['lost']} bytes came too fast and are not here]\n".encode())
            out.write(base64.b64decode(got["output"] or ""))
            out.flush()
        at = got["next"]
        if got["came"]:
            return got["came"]


def hold(one: One, seconds: int) -> None:
    """Nobody takes the machine for this long after each command, though CI waits for a runner."""
    one.ask("POST", "/work", json.dumps({"do": "hold", "hold": seconds}).encode())


def answers(one: One, n: int, port: int, within: str = "", patience: int = 120) -> None:
    """Waits until something listens at a port there, or the command that was to do so has ended."""
    line = f"for i in $(seq {patience * 2}); do (exec 3<>/dev/tcp/localhost/{port}) 2>/dev/null && exit 0; sleep 0.5; done; exit 1"
    asks = one.work(do="run", run=machines.inside(within, line) if within else line, name=f"port {port}" + (f" of {within}" if within else ""))
    at = 0
    while True:
        got = one.ask("GET", f"/work/{asks}?from=0&wait=1", timeout=60)
        said = one.ask("GET", f"/work/{n}?from={at}", timeout=60)
        sys.stdout.buffer.write(base64.b64decode(said["output"] or ""))
        sys.stdout.flush()
        at = said["next"]
        if said["came"]:
            one.work(do="stop", of=asks)
            raise Refused(f"the server ended before anything answered at port {port}, with exit code {said['came']['code']}")
        if got["came"]:
            if got["came"]["code"]:
                raise Refused(f"nothing answers at port {port} after {patience} seconds; the command still runs there")
            return


def run(one: One, command: list[str], files: bool = True, name: str = "", within: str = "", serve: int = 0, detach: bool = False, holds: int | None = None, keep: list[str] | None = None, on: str = "", long: bool = False) -> int:
    """The command on the machine, as if it ran here: its output, and its exit code. `name` is what the owner sees
    instead of the command; `within`, a virtual machine there that `up` left."""
    now = start(one, on=on, long=long)
    if holds is not None:
        hold(one, holds)
    if files:
        send(one, now)
    here = Path.cwd().resolve()
    folder = str(here.relative_to(one.root)) if here.is_relative_to(one.root) else "."
    line = command[0] if len(command) == 1 else shlex.join(command)
    if within:
        name, line = name or f"{within}: {line}"[:200], machines.inside(within, line)
    # (what is kept is named from here, and packed from the top of the repository)
    kept = [os.path.normpath(os.path.join(folder, p)) for p in keep or []]
    n = one.work(do="run", run=line, folder=folder, **({"name": name} if name else {}), **({"serve": serve} if serve else {}), **({"keep": kept} if kept else {}))
    if serve:
        before = signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))  # as ctrl-c: the server ends too
        stays = False
        try:
            answers(one, n, serve, within)
            stays = detach
            if not detach:
                return door.open_(one, serve, within)
        except KeyboardInterrupt:
            return 130
        finally:
            signal.signal(signal.SIGTERM, before)
            if not stays:
                try:
                    one.work(do="stop", of=n)
                except (Lost, Refused):
                    pass
    if detach:
        print(f"command {n} runs on the machine: `standards machine follow {n}` shows what it prints, and waits for its end")
        return 0
    return follow(one, n)


def follow(one: One, n: int, stops: bool = True) -> int:
    """What a command prints until it ends, and its exit code."""
    try:
        came = finished(one, n, sys.stdout.buffer)
    except KeyboardInterrupt:
        if stops:
            one.work(do="stop", of=n)
        return 130
    if came.get("says"):
        print(f"standards: {came['says']}", file=sys.stderr)
    return came["code"] if came["code"] >= 0 else 1


def get(one: One, paths: list[str], to: Path) -> None:
    """Files of the machine, into a folder here."""
    now = one.stands()
    if not now:
        raise Refused("this checkout has no machine")
    if now["stands"]["state"] != "ready":
        raise Refused("this checkout's machine is not ready yet")
    came = finished(one, one.work(do="give", paths=paths))
    if came["code"]:
        raise Refused(came.get("says") or "it could not pack them")
    with tempfile.TemporaryDirectory() as d:
        packed = Path(d) / "files.tgz"
        one.ask("GET", "/files", timeout=600, to=packed)
        to.mkdir(parents=True, exist_ok=True)
        with tarfile.open(packed) as t:
            t.extractall(to, filter="data")


def up(one: One, suite: str, system: str) -> int:
    """The virtual machines of a suite, made and brought to the end of its scenario, and left there."""
    have = [n for n, s in config.load(one.root).suites.items() if isinstance(s.machines, str)]
    if suite not in have:
        raise Refused(f"{suite} is no suite with virtual machines" + (f"; there {'are' if len(have) > 1 else 'is'} {', '.join(have)}" if have else ": tests/ci.toml has none"))
    return run(one, [shlex.join(["standards", "--root", ".", "on-machine", "up", suite, *(["--system", system] if system else [])])], name=f"building {suite}")


def stop(one: One) -> None:
    if not one.is_:
        one.forget()
        return
    try:
        one.ask("DELETE", tries=2)
    except (Lost, Refused):
        pass
    try:  # also where it waits for its runner still
        if one.is_.get("run"):
            github.call("POST", f"repos/{one.is_['repo']}/actions/runs/{one.is_['run']}/cancel")
    except github.Error:
        pass  # it has ended
    one.forget()


def command(root: Path, args) -> int:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True).stdout.strip()
    if not top:
        print("standards: this is no git checkout", file=sys.stderr)
        return 2
    one = One(Path(top), "macos" if getattr(args, "mac", False) else "linux")
    try:
        if args.what == "run":
            line = args.command[1:] if args.command[:1] == ["--"] else args.command
            if not line:
                raise Refused("say what to run: standards machine run -- cargo test")
            try:
                within = getattr(args, "within", "")
                if within and getattr(args, "keep", None):
                    raise Refused("--keep takes files of the machine itself, not of a virtual machine on it")
                return run(one, line, not args.no_files and not within, within=within, serve=getattr(args, "serve", 0), detach=getattr(args, "detach", False),
                           holds=getattr(args, "hold", None), keep=getattr(args, "keep", None), on=getattr(args, "on", ""), long=getattr(args, "long", False))
            except Lost as e:
                raise Refused(f"the machine is gone ({e}). What ran there ended with it; run this again for a new one") from None
        if args.what == "up":
            return up(one, args.suite, args.system)
        if args.what == "open":
            return door.open_(one, args.port, args.within, args.host, args.at)
        if args.what == "follow":
            now = one.stands()
            n = args.number or max(now.get("commands", now["going"]) if now else [], default=0)
            if now and not n:
                raise Refused("nothing runs on it")
            asked = one if now else one.was()
            if not asked or not n:
                raise Refused("this checkout has no machine" + (": say the number of the command, to hear what it said" if asked else ""))
            try:
                return follow(asked, n, stops=False)
            except Lost:
                raise Refused(f"what command {n} said is not kept any more: that is an hour after the machine has ended") from None
        if args.what == "start":
            now = start(one, on=args.on, long=args.long)
            if args.hold is not None:
                hold(one, args.hold)
            print("ready: " + ", ".join(f"{k} {v}" for k, v in (now["stands"].get("tools") or {}).items()))
        elif args.what == "get":
            get(one, args.paths, Path(args.to))
        elif args.what == "stop":
            for system in ("linux", "macos"):
                stop(One(Path(top), system))
        else:
            for system in ("linux", "macos"):
                other = One(Path(top), system)
                now = other.stands()
                print(f"{system}: " + (f"{'asleep' if now.get('asleep') else WORDS.get(now['stands']['state'], now['stands']['state'])}{', of ' + other.title if other.is_.get('on') else ''}, {len(now['going'])} at work, {other.url}" if now else "none"))
    except (Refused, Lost, remote.Refused, github.Error) as e:
        print(f"standards: {e}", file=sys.stderr)
        return 3
    return 0

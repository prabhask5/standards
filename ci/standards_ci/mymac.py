"""`standards machine … mymac`: the owner's own Mac, for what needs an iPhone (docs/mac.md). Nothing goes there but by
this word, and what has this word goes nowhere else.

It is a line at the dashboard as a hired machine is, so most of it is hired.py's. What differs: only what is on the
Mac's list may be asked for (mac/bridge.py has it, and the last word), the Mac has no copy of the repository, and ports
go both ways."""

from __future__ import annotations

import argparse
import base64
import contextlib
import dataclasses
import fcntl
import importlib.util
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

from . import config, github, hired, iphone, remote

WORD = "mymac"
KIT = Path(__file__).resolve().parents[2]
SILENT = 15  # seconds without a word until it is said that a command is still at work
_bridge = None


def bridge():
    """The program on the Mac: its list is looked at here too, so that a wrong word is told at once."""
    global _bridge
    if not _bridge:
        spec = importlib.util.spec_from_file_location("standards_bridge", KIT / "mac/bridge.py")
        _bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_bridge)
    return _bridge


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---- A session ------------------------------------------------------------------------------------


def session(root: Path) -> hired.One:
    """This checkout's place on the Mac, made where there is none."""
    one = hired.One(root, WORD)
    if one.stands():
        return one
    if os.environ.get("GITHUB_ACTIONS") == "true":  # (and its jobs may not push, so the dashboard would not let them either)
        raise hired.Refused("no run of CI uses its owner's own Mac")
    at, repo = hired.dashboard(), github.here(one.root)
    secret, id_, print_ = hired._shows(one, repo)
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=one.root, capture_output=True, text=True).stdout.strip()
    one.keep(dashboard=at, id=id_, secret=secret, repo=repo, run=None, sent=[], called=True)
    try:
        got = hired.ask("POST", f"{at}/hooks/machines/{id_}/mac", data=json.dumps({"repository": repo, "session": print_, "branch": branch}).encode())
    except hired.Refused:
        hired.unshows(one, id_, print_)
        one.forget()
        raise
    one.keep(title=got["name"], list=got["list"], apps=got["apps"])
    return one


def had(root: Path) -> hired.One:
    one = hired.One(root, WORD)
    if not one.stands():
        raise hired.Refused("this checkout has nothing on the Mac: `standards machine run mymac …` begins")
    return one


def send(one: hired.One) -> None:
    """The checkout as it is now, uncommitted and new files too, but nothing git ignores. The Mac gets only the files,
    and none of the history. An iPhone app's project is made here and goes with it: the Mac has no need of the standard."""
    git = lambda *a, **env: remote._git(one.root, *a, env=env or None)
    tree = git("rev-parse", remote.snapshot(one.root) + "^{tree}")
    if (one.root / "tests/ci.toml").is_file() and (app := config.load(one.root).iphone):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d) / "it"
            top.mkdir()
            for f in one.root.iterdir():
                if f.name not in (".git", ".standards"):
                    (top / f.name).symlink_to(f)
            iphone.write(dataclasses.replace(app, root=top), top / ".standards/xcode", budgets=False)
            git("read-tree", tree, GIT_INDEX_FILE=f"{d}/index")
            git(f"--work-tree={top}", "add", "--force", "--", ".standards", GIT_INDEX_FILE=f"{d}/index")
            tree = git("write-tree", GIT_INDEX_FILE=f"{d}/index")
    last = one.is_["sent"][-1] if one.is_["sent"] else ""
    if last and subprocess.run(["git", "cat-file", "-e", last], cwd=one.root, capture_output=True).returncode:
        last = ""
    if last and git("rev-parse", last + "^{tree}") == tree:
        return
    who = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "standards"), ("EMAIL", "standards@example.com"))}
    commit = git("commit-tree", tree, *(["-p", last] if last else []), "-m", "A checkout, as it is", **who)
    with tempfile.TemporaryDirectory() as d:
        bundle, ref = Path(d) / "bundle", f"refs/standards/mac-{secrets.token_hex(4)}"
        git("update-ref", ref, commit)
        try:
            git("bundle", "create", "-q", str(bundle), ref, *(["--not", last] if last else []))
        finally:
            git("update-ref", "-d", ref)
        if bundle.stat().st_size > 90_000_000:
            raise hired.Refused(f"what is new in this checkout is {bundle.stat().st_size // 1_000_000} MB, and 90 MB are the most")
        one.ask("PUT", "/files", bundle, timeout=600)
    done = hired.finished(one, one.work(do="take", commit=commit))
    if done["code"]:
        raise hired.Refused(f"the Mac could not take the checkout: {done.get('says')}")
    one.keep(sent=[commit])


def ended(one: hired.One, n: int, out=None, waits: bool = True, args: list[str] | None = None, opens: bool = False) -> dict:
    """Follows a command to its end, or a tunnel until it is open: then it is what it said. While it waits for the Mac it says for what, each time that changes; and that it is
    at work, where it prints nothing for long."""
    at, place, told, begun, heard, still = 0, "", 0.0, False, time.monotonic(), 0
    while True:
        got = one.ask("GET", f"/work/{n}?from={at}&wait={hired.WAIT}&place={urllib.parse.quote(place)}", timeout=hired.WAIT + 30)
        if got.get("begun") and not begun:
            begun = True
            one.waited(n)
        if p := got.get("place"):
            if not waits:
                one.work(do="stop", of=n)
                raise hired.Refused(f"not now: {'; '.join(p['for'])}")
            is_ = got.get("is", place)
            if is_ != place or time.monotonic() - told > 300:
                place, told = is_, time.monotonic()
                say(f"  {'; '.join(p['for'])}. " + ("You are next" if p["number"] == 1 else f"You are number {p['number']} in line") + ": this waits, and goes on by itself")
        if got.get("place") or got["output"]:
            heard, still = time.monotonic(), 0
        elif opens:
            if (quiet := int(time.monotonic() - heard)) >= SILENT * 3 ** still:
                still += 1
                say(f"  the Mac has not answered for {quiet} s, and may be asleep: this waits, and goes on by itself")
        elif (args or [])[:1] not in (["show"], ["open"]) and not got["came"] and got.get("begun") and (quiet := int(time.monotonic() - heard)) >= SILENT * 3 ** still:  # (after 15 s, 45 s, 2 minutes, 7 minutes)
            still += 1
            say(f"  at work on the Mac, and quiet for {quiet} s" + (". An iPhone that is off is turned on first, which can take some minutes" if (args or [])[:1] == ["iphone"] else ""))
        if opens and got["output"]:
            one.waited(n)
            return {"output": base64.b64decode(got["output"])}
        if out:
            if got["lost"]:
                out.write(f"\n[… {got['lost']} bytes came too fast and are not here]\n".encode())
            out.write(base64.b64decode(got["output"] or ""))
            out.flush()
        at = got["next"]
        if got["came"]:
            one.waited(n)
            return got["came"]


def begins(one: hired.One, args: list[str], waits: bool = True, **more) -> int:
    """Leaves a command for the Mac. One that waits already, of somebody who was cut off, is gone on with."""
    if (w := one.is_.get("waiting")) and w["args"] == args and w["more"] == more:
        say(f"This waits since {time.strftime('%H:%M', time.localtime(w['at']))} already, and kept its place")
        return w["n"]
    n = one.work(do="mac", args=args, **more)
    if waits:
        one.keep(waiting={"n": n, "args": args, "more": more, "at": time.time()})
    return n


def does(one: hired.One, args: list[str], waits: bool = True, quiet: bool = False, **more) -> int:
    """A command there, as if it ran here: what it prints, and its exit code."""
    n = begins(one, args, waits, **more)
    try:
        came = ended(one, n, None if quiet else sys.stdout.buffer, waits, args)
    except KeyboardInterrupt:
        one.work(do="stop", of=n)
        one.waited(n)
        return 130
    if came.get("says"):
        say(came["says"] if came["code"] == 0 else f"standards: {came['says']}")
    if came["code"] == 0 and (args[:1] == ["get"] or args[:1] == ["iphone"] and args[1] in ("picture", "record")):
        return n
    return 0 if came["code"] == 0 else -came["code"] if came["code"] > 0 else -1


def code(n: int) -> int:
    return -n if n < 0 else 0


def fetch(one: hired.One, n: int, to: Path) -> None:
    """The files a command made there."""
    with tempfile.TemporaryDirectory() as d:
        packed = Path(d) / "files.tgz"
        one.ask("GET", f"/files?n={n}", timeout=600, to=packed)
        to.mkdir(parents=True, exist_ok=True)
        with tarfile.open(packed) as t:
            t.extractall(to, filter="data")


# ---- The words ------------------------------------------------------------------------------------


def run(root: Path, words: list[str], serve: int = 0, files: bool = True, waits: bool = True, detach: bool = False) -> int:
    variables = {}
    while words and re.fullmatch(r"[A-Z][A-Z0-9_]*=.*", words[0], re.S):
        k, v = words[0].split("=", 1)
        variables[k], words = v, words[1:]
    if len(words) == 1 and " " in words[0]:
        words = shlex.split(words[0])
    file = None
    if words[:1] == ["iphone"] and words[1:2] in (["picture"], ["record"]) and len(words) > 2:  # (the Mac has no need of the folder it goes into)
        file, words = Path(words[2]), [*words[:2], Path(words[2]).name, *words[3:]]
    if why := bridge().wrong(words, variables):
        raise hired.Refused(why)
    if serve and not bridge().port(str(serve)):
        raise hired.Refused("--serve takes a port from 1025 to 65535")
    one, program = session(root), words[0] in bridge().PROGRAMS
    if (serve or detach) and not program:
        raise hired.Refused("--serve and --detach are for pnpm, npm and node")
    if files and (program or words[:3] in (["iphone", "app", "build"], ["iphone", "app", "tests"])):
        send(one)
    here = Path.cwd().resolve()
    folder = str(here.relative_to(one.root)) if program and here.is_relative_to(one.root) else "."
    more = {**({"vars": variables} if variables else {}), **({"folder": folder} if folder != "." else {}), **({"serve": serve} if serve else {})}
    if serve or detach:
        n = begins(one, words, waits, **more)
        if serve:
            came = ended(one, begins(one, ["up", str(serve)], waits), None, waits)
            if came["code"]:
                ended_, at = one.ask("GET", f"/work/{n}?from=0&place=x"), 0
                sys.stdout.buffer.write(base64.b64decode(ended_["output"] or "")[at:])
                sys.stdout.flush()
                raise hired.Refused(came.get("says") or "the server did not come up")
            print(f"http://localhost:{serve} answers on the Mac and in its iPhone. It stays: `standards machine stop {WORD} {n}` ends it")
        else:
            print(f"command {n} runs on the Mac: `standards machine follow {WORD} {n}` shows what it prints, and waits for its end")
        return 0
    got = does(one, words, waits, **more)
    if got > 0 and file:
        with tempfile.TemporaryDirectory() as d:
            fetch(one, got, Path(d))
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(Path(d) / words[2], file)
        print(file)
    return code(got)


BEAT = 20  # seconds: the Mac ends a tunnel of which it heard nothing for bridge.QUIET


class Side:
    """This end of a tunnel, as the Mac has the other (bridge.Tunnel). `of` is the number of its work, by which its pipe
    goes; a Mac from before that has one pipe for all tunnels of a checkout."""

    def __init__(self, one: hired.One, there: int, here: int, of: int = 0):
        b = bridge()
        self.hand, self.ended, self.ports, self.pipe, self.bridge, self.of = threading.RLock(), False, {there: "open"}, None, self, of
        self.here = here
        if of:
            self.numbers = True
        self.home, self.one = b.Dashboard(one.is_["dashboard"], one.is_["secret"]), one
        self.pipe = b.Pipe(self, 1)
        threading.Thread(target=self.beats, daemon=True).start()

    def at(self, x: str) -> str:
        return f"/hooks/machines/{self.one.is_['id']}{x}" + (f"&of={self.of}" if self.of else "")

    def where(self, _: int) -> int:
        return self.here

    def beats(self) -> None:
        while not self.ended:
            self.pipe.put(0, "p")
            time.sleep(BEAT)


def alone(one: hired.One, word: str, there: int):
    """A port has one tunnel of a checkout at a time. macOS and Linux let go of the lock with the process, however it ends."""
    one.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    held = open(one.file.with_suffix(f".{word}"), "a")  # (a file of its own for each word: who closes one lets go of all of its locks)
    try:
        fcntl.lockf(held, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, there)
    except OSError:
        held.close()
        if word == "pipe":
            raise hired.Refused("the Mac has a version from before, which takes one tunnel of a checkout at a time. It takes the new one by itself, within an hour once nothing runs on it") from None
        raise hired.Refused(f"`{word}` runs already for port {there} of the Mac, from this checkout: stop that one first, or take another port with --at") from None
    return held


def leaves(code: int) -> None:
    """Ends this process as it is. Its threads wait for answers that nobody needs any more, and Python can crash where it
    tidies up under them."""
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


def shares(root: Path, word: str, port: int, at: int = 0) -> int:
    """show: a port here is one there, for as long as this runs. open: a server's port there is one here."""
    if why := bridge().wrong([word, str(port)]):
        raise hired.Refused(why)
    if at and bridge().wrong([word, str(at)]):
        raise hired.Refused(f"--at {at} is no port that can be had: one from 1025 to 65535")
    signal.signal(signal.SIGINT, signal.default_int_handler)  # (a shell has what it starts in the background ignore it)
    signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    n, side, listens, held = 0, None, None, []
    try:
        one = session(root)
        if word == "show" and not bridge().answers(port):
            raise hired.Refused(f"nothing answers at localhost:{port} here: start it first")
        there, here = (at or port, port) if word == "show" else (port, at or port)
        held.append(alone(one, word, there))
        if word == "open":
            try:
                listens = socket.create_server(("127.0.0.1", here))
            except OSError as e:
                raise hired.Refused(f"port {here} cannot be had here ({e.strerror}): take another one with --at") from None
        n = begins(one, [word, str(there)], serve=there, pipe=True)
        got = ended(one, n, args=[word], opens=True)
        if "output" not in got:
            raise hired.Refused(got.get("says") or "it could not be opened")
        its = b"pipe" in got["output"]
        if not its:
            held.append(alone(one, "pipe", 0))
        side = Side(one, there, here, n if its else 0)
        if word == "show":
            print(f"http://localhost:{there} on the Mac and in its iPhone is port {here} here, until this is stopped", flush=True)
        else:
            def door():
                with contextlib.suppress(OSError):
                    while True:
                        c, _ = listens.accept()
                        threading.Thread(target=side.pipe.dials, args=(c, there), daemon=True).start()
            threading.Thread(target=door, daemon=True).start()
            print(f"http://localhost:{here} here is port {there} on the Mac, until this is stopped", flush=True)
        came = ended(one, n, args=[word])
        say(f"standards: {came.get('says') or 'it was ended on the Mac'}")
        return 3
    except KeyboardInterrupt:
        say("standards: stopping, and telling the Mac")
        return 0
    finally:
        if side:
            side.ended = True
        if listens:
            listens.close()
        with contextlib.suppress(hired.Lost, hired.Refused, KeyboardInterrupt):  # (pressed again, it ends without that)
            if n:
                one.waited(n)
                one.work(do="stop", of=n)
        for lock in held:
            lock.close()


def opens(root: Path, step: str, still: bool, picture: str) -> int:
    """`standards iphone open --on mymac`: the app as it is now, built, open on the Mac's iPhone."""
    known = [s["id"] for s in iphone.steps(root)[0]]
    if step and step not in known:
        raise hired.Refused(f"{step} is no step of its demo: {', '.join(known)}")
    for words in (["build"], ["open", *([step] if step else []), *(["--still"] if still else [])]):
        if done := run(root, ["iphone", "app", *words]):
            return done
    if picture:
        time.sleep(2)
        if done := run(root, ["iphone", "picture", picture]):
            return done
    print(f"{config.load(root).iphone.name} is open on the Mac's iPhone")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="standards machine", description="The owner's own Mac: a simulated iPhone there, and what an app needs for it. No other command runs there (docs/mac.md).")
    kind = ap.add_subparsers(dest="what", required=True, metavar="WHAT")
    of = lambda name, help_: (q := kind.add_parser(name, help=help_, description=help_[0].upper() + help_[1:] + "."), q.add_argument(WORD, choices=[WORD]))[0]
    x = of("run", "one of what is on its list: iphone …, pnpm, npm, node, get")
    x.add_argument("--serve", type=int, default=0, metavar="PORT", help="it is a server at this port: ends once it answers, and leaves it running")
    x.add_argument("--detach", action="store_true", help="do not wait for its end")
    x.add_argument("--no-files", action="store_true", help="leave the files there as they are")
    x.add_argument("--no-wait", action="store_true", help="where it cannot begin now, end with 3 at once and do not wait in line")
    x.add_argument("command", nargs="*", metavar="[NAME=VALUE …] COMMAND")
    of("start", "says whether it is there and what may be asked for")
    x = of("get", "fetches files and folders of this checkout's copy there")
    x.add_argument("paths", nargs="+", metavar="PATH")
    x.add_argument("--to", default=".", help="a folder here (this one)")
    for name, help_ in (("show", "a port of this computer at the same address on the Mac and in its iPhone, until this is stopped"), ("open", "a port of a server there at an address here, until this is stopped")):
        x = of(name, help_)
        x.add_argument("port", type=int)
        x.add_argument("--at", type=int, default=0, metavar="PORT", help="another port " + ("there" if name == "show" else "here"))
    of("follow", "shows what a command prints, and gives back its exit code").add_argument("number", nargs="?", type=int, default=0, metavar="NUMBER", help="which (the last one)")
    of("stop", "ends all of this checkout there, its iPhone too; or one command").add_argument("number", nargs="?", type=int, default=0, metavar="NUMBER")
    return ap


def _apart(argv: list[str]) -> tuple[list[str], list[str]]:
    """The options of `run`, and the command, which has options of its own: what comes after the first `--`, or from
    the first word that is none of ours."""
    if argv[:2] != ["run", WORD]:
        return argv, []
    n = 2
    while n < len(argv) and argv[n].startswith("--") and argv[n] != "--":
        n += 2 if argv[n] == "--serve" else 1
    return argv[:n], argv[n + 1:] if argv[n:n + 1] == ["--"] else argv[n:]


def command(root: Path, argv: list[str]) -> int:
    argv, words = _apart(argv)
    args = parser().parse_args(argv)
    if args.what == "run":
        args.command = words
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True).stdout.strip()
    if not top:
        say("standards: this is no git checkout")
        return 2
    return guarded(lambda: _does(Path(top), args))


def guarded(work) -> int:
    try:
        return work()
    except hired.Lost as e:
        say(f"standards: this checkout has no place on the Mac any more ({e}). Run it again")
    except (hired.Refused, remote.Refused, github.Error) as e:
        say(f"standards: {e}")
    return 3


def _does(root: Path, args) -> int:
    if args.what == "run":
        words = args.command
        if not words:
            raise hired.Refused("say what to do: standards machine run mymac -- iphone open http://localhost:3000")
        return run(root, words, args.serve, not args.no_files, not args.no_wait, args.detach)
    if args.what == "start":
        one = session(root)
        now = {**one.is_, **one.ask("GET")}  # (a dashboard of before says only how it stood when this session began)
        hinders = now.get("hinders")
        print((f"connected, and does nothing now: {hinders}. What is asked for waits" if hinders else f"ready: {one.title}") + "\n" + ", ".join(w for w in now.get("list") or [] if not w.startswith("reach ")) + ("" if now.get("apps") else "\niPhone apps are off there: its owner turns them on at the Mac"))
    elif args.what == "get":
        one = had(root)
        got = does(one, ["get", *args.paths])
        if got > 0:
            fetch(one, got, Path(args.to))
        return code(got)
    elif args.what in ("show", "open"):
        leaves(shares(root, args.what, args.port, args.at))
    elif args.what == "follow":
        one = had(root)
        n = args.number or max(one.stands().get("commands", []), default=0)
        if not n:
            raise hired.Refused("nothing was done there yet")
        try:
            came = ended(one, n, sys.stdout.buffer)
        except KeyboardInterrupt:
            return 130
        if came.get("says"):
            say(came["says"])
        return came["code"] if came["code"] >= 0 else 1
    elif args.number:
        had(root).work(do="stop", of=args.number)
    else:
        one = hired.One(root, WORD)
        if one.stands():
            one.ask("DELETE", tries=2)
        one.forget()
    return 0


def asked(argv: list[str]) -> bool:
    """Whether a command line is about it: `standards machine WHAT mymac …`."""
    return len(argv) > 2 and argv[0] == "machine" and argv[2] == WORD or argv[:2] == ["machine", "show"]

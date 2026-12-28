"""What does the work on a machine, unless whoever started it brings a program of their own (docs/machines.md, The
worker): it calls out for the next piece of work and says what came of it. Nothing here goes to the run's log."""

from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

WAIT = 20            # seconds a question for work may stay open
NAP = 2              # seconds between two questions of a machine that is about to sleep, or has just woken up
PATIENCE = 5 * 60    # seconds the host may not answer before this gives up
AT_WORK = 60 * 60    # the same while a command runs: hours of work are not thrown away because the host is being replaced
MOST = 90_000_000    # of files in one go: more passes through no proxy
NO_HOST = "404 page not found"  # what a proxy says while the program behind it is replaced
PIECE = 512 * 1024   # of output in one letter
OURS = "refs/standards/machine"  # the checkout as it was sent


class Gone(Exception):
    """The host has no use for this machine any more."""


class Host:
    """Whoever started this machine, as its address and the key it gave."""

    def __init__(self, address: str, key: str, away: bool = False):
        self.address, self.key = address.rstrip("/"), key
        self.away = away  # it may have slept for days: no time without an answer says anything, and only the host ends it
        self.busy = lambda: False  # whether something runs here; it keeps the machine alive too

    def call(self, method: str, path: str, data=None, timeout: float = 60, to: Path | None = None) -> dict:
        """One letter, sent again while there is no answer. The body is bytes, or a file."""
        began = idle = time.monotonic()  # idle: since when nothing runs that would be lost
        pause = 1.0
        while True:
            body = data.open("rb") if isinstance(data, Path) else data
            head = {"Authorization": f"Bearer {self.key}", "User-Agent": "standards-machine", "Content-Type": "application/octet-stream"}
            if isinstance(data, Path):
                head["Content-Length"] = str(data.stat().st_size)
            try:
                with urllib.request.urlopen(urllib.request.Request(self.address + path, data=body, method=method, headers=head), timeout=timeout) as r:
                    if to:
                        with to.open("wb") as f:
                            while part := r.read(1 << 20):
                                f.write(part)
                        return {}
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                away = e.code == 404 and e.read(100).decode("utf-8", "replace").strip() == NO_HOST
                if e.code in (401, 404, 410) and not away:
                    raise Gone(str(e.code)) from None
                if e.code < 500 and not away:
                    raise
            except (OSError, ValueError):
                pass
            finally:
                if isinstance(data, Path):
                    body.close()
            now = time.monotonic()
            if self.busy():
                idle = now
            if not self.away and (now - idle > PATIENCE or now - began > AT_WORK):
                raise Gone("it does not answer")
            time.sleep(pause)
            pause = min(pause * 2, 15)


class Worker:
    def __init__(self, host: Host, folder: Path, alive: Path, env: dict[str, str]):
        self.host, self.folder, self.alive, self.env = host, folder, alive, env
        self.running: dict[int, subprocess.Popen] = {}
        self.servers: set[int] = set()  # those of them that stay: they alone keep no machine up
        host.busy = self.busy
        self.files = threading.Lock()  # one change of the checkout at a time

    def busy(self) -> bool:
        """Whether a command runs. The machine ends ten minutes after the last time this was so."""
        if any(p.poll() is None for n, p in list(self.running.items()) if n not in self.servers):
            self.alive.touch()
            return True
        return False

    def run(self) -> None:
        """Until the host has no use for it: work comes one after another, and commands run beside each other."""
        while True:
            self.busy()
            said = self.host.call("POST", f"/next?wait={WAIT}", b"{}", timeout=WAIT + (10 if self.host.away else 30))
            if said.get("nap"):  # it is put to sleep now. Whoever waits for an answer then waits for one that never comes
                time.sleep(NAP)
            if said.get("stay"):  # somebody holds it
                self.alive.touch()
            x = said.get("work")
            if not x:
                continue
            self.alive.touch()
            if x["do"] == "stop":
                self.stop(x["of"])
            elif x["do"] == "run":
                threading.Thread(target=self._quiet, args=(self.command, x), daemon=True).start()
            else:
                self._quiet({"take": self.take, "give": self.give}[x["do"]], x)

    def _quiet(self, do, x: dict) -> None:
        began = time.monotonic()
        try:
            code, says = do(x), ""
            if isinstance(code, str):  # it went well, and there is something to say
                code, says = 0, code
        except Gone:
            return
        except (OSError, subprocess.SubprocessError, urllib.error.HTTPError) as e:
            code, says = 125, (getattr(e, "stderr", None) or str(e)).strip()[-2000:]
        self.alive.touch()
        try:
            self.host.call("POST", f"/came/{x['n']}", json.dumps({"code": code, "seconds": round(time.monotonic() - began, 2), "says": says}).encode())
        except Gone:
            pass

    def command(self, x: dict) -> int:
        """Runs it and sends what it prints as it comes."""
        where = (self.folder / x.get("folder", "")).resolve()
        p = subprocess.Popen(["bash", "-c", x["run"]], cwd=where, env=self.env, stdin=subprocess.PIPE if x.get("input") else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        if x.get("serve"):
            self.servers.add(x["n"])
        self.running[x["n"]] = p
        if x.get("input"):
            threading.Thread(target=self.feed, args=(p, base64.b64decode(x["input"])), daemon=True).start()
        at = 0
        try:
            while said := p.stdout.read1(PIECE):
                time.sleep(0.05)  # a little more may have come: fewer letters
                if x["n"] not in self.servers:
                    self.alive.touch()
                self.host.call("POST", f"/said/{x['n']}?at={at}", said)
                at += len(said)
            code = p.wait()
        finally:
            del self.running[x["n"]]
        return code if code >= 0 else 128 - code

    @staticmethod
    def feed(p: subprocess.Popen, what: bytes) -> None:
        """What a command is given to read. It may end without having read all of it."""
        try:
            with p.stdin:
                p.stdin.write(what)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def stop(self, n: int) -> None:
        p = self.running.get(n)
        if not p:
            return
        for sign in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(p.pid, sign)
                p.wait(timeout=5)
                return
            except ProcessLookupError:
                return
            except subprocess.TimeoutExpired:
                continue

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.folder, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def take(self, x: dict) -> int:
        """The checkout becomes the one that was sent: its commit, and on top, not committed, what was not committed
        there. What git ignores stays (a build is quick the second time), and so does what a command made anew."""
        with self.files, tempfile.TemporaryDirectory() as d:
            bundle = Path(d) / "bundle"
            self.host.call("GET", "/files", timeout=300, to=bundle)
            had = subprocess.run(["git", "rev-parse", "-q", "--verify", OURS], cwd=self.folder, capture_output=True, text=True).stdout.strip()
            ref = self.git("bundle", "list-heads", str(bundle)).split()[1]
            self.git("fetch", "-q", "--no-tags", str(bundle), f"+{ref}:{OURS}")
            if had:
                self.git("read-tree", had)  # so that git knows which files came from there, and takes away those that are gone
            self.git("checkout", "-q", "--force", "--detach", x["commit"])
            self.git("reset", "-q", "--mixed", f"{x['commit']}^")
        return 0

    def give(self, x: dict) -> int | str:
        """Files and folders of the machine, packed, to whoever asked. Of what a command was to keep, what there is."""
        paths, gone = x["paths"], []
        if x.get("for"):
            gone = [p for p in paths if not (self.folder / p).exists()]
            paths = [p for p in paths if p not in gone]
            if not paths:
                raise OSError("there was nothing to keep")
        with self.files, tempfile.TemporaryDirectory() as d:
            packed = Path(d) / "files.tgz"
            done = subprocess.run(["tar", "-czf", str(packed), "--", *paths], cwd=self.folder, env={**self.env, "COPYFILE_DISABLE": "1"}, capture_output=True, text=True)
            if done.returncode > 1:  # (1: a file changed while it was read, beside a command that goes on)
                done.check_returncode()
            if packed.stat().st_size > MOST:
                raise OSError(f"it is {packed.stat().st_size // 1_000_000} MB packed, and 90 MB are the most")
            self.host.call("PUT", f"/files?n={x['n']}", packed, timeout=300)
        return f"{', '.join(gone)} was not there" if gone else 0


def main() -> int:
    env = {k: v for k, v in os.environ.items() if k not in ("MACHINE_KEY", "MACHINE_AWAY")}
    worker = Worker(Host(os.environ["MACHINE_ADDRESS"], os.environ["MACHINE_KEY"], "MACHINE_AWAY" in os.environ), Path(os.environ["MACHINE_FOLDER"]), Path(os.environ["MACHINE_ALIVE"]), env)
    try:
        worker.run()
    except Gone as e:
        print(f"the host has no use for this machine any more ({e})")
    for n in list(worker.running):
        worker.stop(n)
    return 0

"""Running commands: a log of everything, a time limit, and the end of the output for a report."""

from __future__ import annotations

import codecs
import io
import os
import re
import select
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)")
NOISE = re.compile(r"^\S+\(\d+\) MallocStackLogging: .*\n?", re.M)  # what macOS says of each program a program starts
KEEP = 200_000  # characters of a command's output kept in memory


@dataclass
class Done:
    code: int
    output: str
    seconds: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


def clean(text: str) -> str:
    return NOISE.sub("", ANSI.sub("", text).replace("\r\n", "\n"))


def tail(text: str, lines: int = 40, chars: int = 4000) -> str:
    """The end of an output, for a report: the last lines that say something."""
    kept = [x.rstrip() for x in clean(text).split("\n")]
    while kept and not kept[-1]:
        kept.pop()
    return "\n".join(kept[-lines:])[-chars:]


MARK = "STANDARDS_COMMAND"  # in the environment of all that a command starts, whatever session it moves to
GRACE = 5          # seconds a command's output may go on once the command itself has ended
STILL = 5 * 60     # how often CI's log says that a command is still at it


def run(command: str | list[str], cwd: Path, env: dict[str, str] | None = None, limit: float | None = None,
        log: Path | None = None, echo: bool = False, keep: int = KEEP, heard=None) -> Done:
    """Run a command (a string goes through bash) in a process group of its own. When the time limit
    passes, everything it started is ended with it, also what left that group (a test runner starts its
    server in one of its own): a test's server does not outlive it. What a command that ended by itself
    leaves running goes on, and is not waited for. `heard` is given each line as it comes."""
    started = time.monotonic()
    argv = ["bash", "-o", "pipefail", "-c", command] if isinstance(command, str) else command
    sink = log.open("a", encoding="utf-8", errors="replace") if log else None
    shown = command if isinstance(command, str) else " ".join(command)
    if sink:
        sink.write(f"$ {shown}\n")
    mark = f"{os.getpid()}-{time.monotonic_ns()}"
    try:
        p = subprocess.Popen(argv, cwd=cwd, env={**os.environ, **(env or {}), MARK: mark}, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        if sink:
            sink.write(f"{e}\n")
            sink.close()
        return Done(127, str(e), 0.0)
    kept: list[str] = []
    size = 0
    timed_out = threading.Event()

    def end() -> None:
        timed_out.set()
        _end(p.pid, mark)

    timer = threading.Timer(limit, end) if limit else None
    if timer:
        timer.daemon = True
        timer.start()
    for line in _lines(p, shown):
        kept.append(line)
        size += len(line)
        while size > keep and len(kept) > 1:
            size -= len(kept.pop(0))
        if sink:
            sink.write(line)
        if heard:
            heard(clean(line))
        if echo:
            print(line, end="", flush=True)
    code = p.wait()
    if timer:
        timer.cancel()
    if sink:
        sink.close()
    return Done(code, "".join(kept), time.monotonic() - started, timed_out.is_set())


def _lines(p: subprocess.Popen, shown: str):
    """What a command writes, line by line, until it has ended. Not until its output has: something it
    left running may hold that for ever."""
    assert p.stdout
    fd, rest, began, ended, said = p.stdout.fileno(), "", time.monotonic(), 0.0, 1
    text = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), translate=True)
    over = False
    while not over:
        data = os.read(fd, 1 << 16) if select.select([fd], [], [], 0.5)[0] else None
        now = time.monotonic()
        if data is None and os.environ.get("GITHUB_ACTIONS") and now - began > said * STILL:
            print(f"standards: after {said * STILL // 60} minutes still at `{shown.splitlines()[0][:160]}`", flush=True)
            said += 1
        if not ended and p.poll() is not None:
            ended = now
        over = data == b"" or bool(ended) and now - ended > GRACE
        lines = (rest + text.decode(data or b"", final=over)).split("\n")
        rest = lines.pop()
        yield from (x + "\n" for x in lines)
    if rest:
        yield rest
    if data == b"":
        p.stdout.close()
    else:  # what still writes there does not find the pipe closed, or full
        threading.Thread(target=_drain, args=(p.stdout,), daemon=True).start()


def _drain(pipe) -> None:
    with pipe:
        while pipe.read(1 << 16):
            pass


def _end(group: int, mark: str) -> None:
    """End a command's process group, and what carries its mark: a process that began a group or a
    session of its own is in no list of the command's, but its environment came from there."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(group, sig)
        except (ProcessLookupError, PermissionError):
            pass
        for pid in _marked(mark):
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(2)


def _marked(mark: str) -> list[int]:
    found = []
    for proc in Path("/proc").glob("[0-9]*"):  # (Linux; elsewhere there is only the group)
        try:
            if f"{MARK}={mark}".encode() in (proc / "environ").read_bytes().split(b"\0"):
                found.append(int(proc.name))
        except OSError:
            continue
    return found

"""Running commands: a log of everything, a time limit, and the end of the output for a report."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)")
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
    return ANSI.sub("", text).replace("\r\n", "\n")


def tail(text: str, lines: int = 40, chars: int = 4000) -> str:
    """The end of an output, for a report: the last lines that say something."""
    kept = [x.rstrip() for x in clean(text).split("\n")]
    while kept and not kept[-1]:
        kept.pop()
    return "\n".join(kept[-lines:])[-chars:]


def run(command: str | list[str], cwd: Path, env: dict[str, str] | None = None, limit: float | None = None,
        log: Path | None = None, echo: bool = False, keep: int = KEEP, heard=None) -> Done:
    """Run a command (a string goes through bash) in a process group of its own, which is ended whole
    when the time limit passes: a test's server does not outlive it. `heard` is given each line as it comes."""
    started = time.monotonic()
    argv = ["bash", "-o", "pipefail", "-c", command] if isinstance(command, str) else command
    sink = log.open("a", encoding="utf-8", errors="replace") if log else None
    shown = command if isinstance(command, str) else " ".join(command)
    if sink:
        sink.write(f"$ {shown}\n")
    try:
        p = subprocess.Popen(argv, cwd=cwd, env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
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
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(p.pid, sig)
            except ProcessLookupError:
                return
            time.sleep(2)

    timer = threading.Timer(limit, end) if limit else None
    if timer:
        timer.daemon = True
        timer.start()
    assert p.stdout
    for line in p.stdout:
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
    p.stdout.close()
    code = p.wait()
    if timer:
        timer.cancel()
    if sink:
        sink.close()
    return Done(code, "".join(kept), time.monotonic() - started, timed_out.is_set())

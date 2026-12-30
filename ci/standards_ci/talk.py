"""How the command talks with a person who sets something up (ARCHITECTURE.md § Setting it up): a question says how it is
now, what a yes and a no do and how it is taken back; what a person has to do elsewhere is numbered, with every value;
what is waited for shows that it goes on, also where nobody thought that it would take a while. Colours and movement are a terminal's alone: piped, it is plain text."""

from __future__ import annotations

import contextlib
import getpass
import os
import re
import shutil
import sys
import textwrap
import threading
import time

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
COLOURS = {"g": "32", "r": "31", "y": "33", "d": "2", "b": "1", "c": "36", "u": "4"}
WORDS = "Now|Typed|Chosen|If yes|If no|If empty|Undo|Then|If not"


class Stopped(Exception):
    """What has to be put right first, in words for a person."""


def fancy(to=None) -> bool:
    to = to or sys.stdout
    return bool(getattr(to, "isatty", lambda: False)()) and os.environ.get("TERM") != "dumb" and "NO_COLOR" not in os.environ


def asks() -> bool:
    """Whether somebody is there who can answer."""
    return sys.stdin.isatty() or bool(os.environ.get("STANDARDS_ANSWERS"))


def tint(line: str) -> str:
    def on(kind, text):
        return f"\x1b[{COLOURS[kind]}m{text}\x1b[0m"
    line = re.sub(r"`([^`]+)`", lambda m: on("c", m[1]), line)
    line = re.sub(r"https?://[^\s)]*[^\s).,]", lambda m: on("u", m[0]), line)
    for mark, kind in (("✓", "g"), ("✕", "r"), ("·", "d"), ("!", "y")):
        line = re.sub(rf"^(\s*){re.escape(mark)}(?= )", lambda m, k=kind, s=mark: m[1] + on(k, s), line)
    line = re.sub(rf"^(\s+)({WORDS}):", lambda m: m[1] + on("d", m[2] + ":"), line)
    return re.sub(r"^(\d+ of \d+ · .*)$", lambda m: on("b", m[1]), line)


def wide() -> int:
    return max(40, min(78, shutil.get_terminal_size((78, 24)).columns))


def fold(text: str, hang: str = "") -> str:
    """One paragraph, broken at words, its other lines under where it began. What is to be typed stays in one piece."""
    lead = re.match(r"\s*", text)[0]
    text = re.sub(r"`[^`]+`", lambda m: m[0].replace(" ", "\0"), text)
    return textwrap.fill(text.strip(), wide(), initial_indent=lead, subsequent_indent=hang or lead, break_long_words=False, break_on_hyphens=False).replace("\0", " ")


_pen = threading.RLock()  # one writes at a time: what is said, and what moves
_moving: list = []        # what moves now, the innermost last


def say(text: str = "", bold: bool = False) -> None:
    with _pen, _still():
        for line in text.split("\n"):
            shown = tint(line) if fancy() else line
            print(f"\x1b[1m{line}\x1b[0m" if bold and fancy() else shown, flush=True)


@contextlib.contextmanager
def _still(until_over: bool = False):
    """What moves is off the screen while something else is written there, or for as long as somebody is asked."""
    with _pen:
        for m in _moving:
            m.held += until_over
            m.wipe()
    try:
        yield
    finally:
        with _pen:
            for m in _moving:
                m.held -= until_over
                m.last = time.monotonic()


def done(text: str) -> None:
    say(fold(f"✓ {text}", "  "))


def rows(**what: str) -> None:
    """Now, If yes, If no, Undo: one under the other."""
    for name, text in what.items():
        head = f"  {name.replace('_', ' ').capitalize()}:"
        for i, part in enumerate(text.split("\n")):
            say(fold(f"{head:<12}{part}" if not i else " " * 12 + part, " " * 12))


def title(text: str) -> None:
    say("\n" + text, bold=not re.match(r"\d+ of", text))


def typed(question: str, hidden: bool = False) -> str:
    """One line from whoever sits there. Ctrl-C and the end of the input leave everything as it is."""
    given = os.environ.get("STANDARDS_ANSWERS")  # (for the tests: a file with an answer a line)
    if given:
        with open(given, encoding="utf-8") as f:
            lines = f.read().split("\n")
        with open(given, "w", encoding="utf-8") as f:
            f.write("\n".join(lines[1:]))
        print(f"{question} {'' if hidden else lines[0]}")
        return lines[0].strip()
    if not sys.stdin.isatty():
        raise Stopped("This asks questions: run it in a terminal.")
    try:
        with _still(until_over=True):
            _forget()
            return (getpass.getpass if hidden else input)(f"{question} ").strip()
    except EOFError:
        raise KeyboardInterrupt from None


def _forget() -> None:
    """Keys that were pressed before anything was asked are no answer to it."""
    with contextlib.suppress(Exception):
        import termios
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


def yes(question: str) -> bool:
    return typed(f"{question} [y/N]").lower() in ("y", "yes")


def until(question: str, good, given: str = "", hidden: bool = False):
    """Asks until `good` takes the answer; what it raises says why not."""
    while True:
        try:
            return good(typed(question, hidden) or given)
        except ValueError as e:
            say(fold(f"  ✕ {e}", "    "))


def pick(question: str, of: list[str], first: int = 0) -> int:
    """One of several, with the arrows or by its number."""
    if question:
        say(question)
    keys = _keys() if fancy() and not os.environ.get("STANDARDS_ANSWERS") and sys.stdin.isatty() else None
    if not keys:
        for i, one in enumerate(of, 1):
            say(f"  {i}  {one}")

        def number(said):
            if not said.isdigit() or not 1 <= int(said) <= len(of):
                raise ValueError(f"A number from 1 to {len(of)}.")
            return int(said) - 1
        return until(f"Its number [{first + 1}]:", number, str(first + 1))
    at = first
    with keys as key:
        while True:
            print("\n".join(f"\x1b[2K{'› ' if i == at else '  '}" + (f"\x1b[1m{one}\x1b[0m" if i == at else one) for i, one in enumerate(of)), flush=True)
            k = key()
            print(f"\x1b[{len(of)}A", end="")
            if k in ("up", "k"):
                at = (at - 1) % len(of)
            elif k in ("down", "j"):
                at = (at + 1) % len(of)
            elif k == "enter":
                break
    print("\x1b[J" + f"  {of[at]}", flush=True)
    return at


def choose(of: list[str], on: set[int]) -> set[int]:
    """Any of several: the space bar turns one on and off."""
    if not (fancy() and sys.stdin.isatty()) or os.environ.get("STANDARDS_ANSWERS"):
        for i, one in enumerate(of, 1):
            say(f"  {i}  {one}")

        def some(said):
            got = {int(x) - 1 for x in re.findall(r"\d+", said)}
            if not got or not got <= set(range(len(of))):
                raise ValueError(f"Numbers from 1 to {len(of)}, with a space between them.")
            return got
        return until("Their numbers:", some)
    at, on = 0, set(on)
    say("  space turns one on or off, enter takes them")
    with _keys() as key:
        while True:
            print("\n".join(f"\x1b[2K{'›' if i == at else ' '} {'◉' if i in on else '○'} {one}" for i, one in enumerate(of)), flush=True)
            k = key()
            print(f"\x1b[{len(of)}A", end="")
            if k in ("up", "k"):
                at = (at - 1) % len(of)
            elif k in ("down", "j"):
                at = (at + 1) % len(of)
            elif k == " ":
                on ^= {at}
            elif k == "enter" and on:
                break
    print("\x1b[J" + "\n".join(f"  {one}" for i, one in enumerate(of) if i in on), flush=True)
    return on


@contextlib.contextmanager
def _keys():
    import termios
    import tty
    fd = sys.stdin.fileno()
    was = termios.tcgetattr(fd)

    def key() -> str:
        c = os.read(fd, 1)
        if c == b"\x03" or not c:
            raise KeyboardInterrupt
        if c == b"\x1b":
            return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down"}.get(os.read(fd, 2), "")
        return "enter" if c in b"\r\n" else c.decode("latin-1")
    with _still(until_over=True):
        try:
            tty.setcbreak(fd)
            _forget()
            print("\x1b[?25l", end="", flush=True)
            yield key
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, was)
            print("\x1b[?25h", end="", flush=True)


def long(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60}m {seconds % 60:02d}s"


class _Moves:
    """Lines at the foot of the terminal that move while something goes on. (They go to the terminal itself: whatever is
    printed meanwhile may be collected by somebody.)"""

    def __init__(self):
        self.to, self.moves, self.over = sys.stdout, fancy(), threading.Event()
        self.held, self.drew, self.last, self.n = 0, 0, time.monotonic(), 0

    def lines(self) -> list[str]:
        raise NotImplementedError

    def _run(self) -> None:
        while not self.over.wait(0.08):
            with _pen:
                self.n += 1
                if self.held or _moving[-1:] != [self]:
                    continue
                lines = self.lines()
                self.wipe()
                if lines:
                    print("\x1b[?25l" + "\n".join(lines), end="", flush=True, file=self.to)
                    self.drew = len(lines)

    def wipe(self) -> None:
        if self.drew:
            print("\r" + "\x1b[1A" * (self.drew - 1) + "\x1b[J\x1b[?25h", end="", flush=True, file=self.to)
            self.drew = 0

    def __enter__(self):
        if self.moves:
            with _pen:
                for m in _moving:
                    m.wipe()
                _moving.append(self)
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, kind, wrong, _) -> None:
        self.over.set()
        if self.moves:
            self.thread.join()
            with _pen:
                self.wipe()
                _moving.remove(self)
                for m in _moving:
                    m.last = time.monotonic()


class Beat(_Moves):
    """Around everything a command does: where nothing has been said for a moment, and nobody is asked, it says that it
    is at work. So no wait is silent, however little anybody thought of it."""

    def lines(self) -> list[str]:
        quiet = time.monotonic() - self.last
        return [f"{SPIN[self.n % 10]} Working…" + (f" {long(quiet)}" if quiet > 5 else "")] if quiet > 0.4 else []


class Work(_Moves):
    """Something that takes a while, on a line of its own that moves, and on one that stays when it is over."""

    def __init__(self, what: str, count: int = 0):
        super().__init__()
        self.what, self.count, self.at, self.now = what, count, 0, ""
        self.began = time.monotonic()

    def say(self, now: str, at: int | None = None) -> None:
        if not self.moves and now and now != self.now:
            print(f"  {now}", flush=True, file=self.to)
        self.now, self.at = now, self.at if at is None else at

    def lines(self) -> list[str]:
        out = [f"{SPIN[self.n % 10]} " + (f"[{self.at}/{self.count}] {self.now or self.what}" if self.count else self.what)]
        if self.count:
            full = round(30 * self.at / self.count)
            past = time.monotonic() - self.began
            left = f"  {long(past / self.at * (self.count - self.at))} left" if self.at else ""
            out.append(f"  {'━' * full}\x1b[2m{'━' * (30 - full)}\x1b[0m{left}")
        elif self.now:
            out.append(f"  \x1b[2m{self.now[:wide() - 2]}\x1b[0m")
        return out

    def __enter__(self) -> Work:
        if not self.moves:
            say(f"  {self.what}")
        return super().__enter__()

    def __exit__(self, kind, wrong, _) -> None:
        super().__exit__(kind, wrong, _)
        if kind and kind is not KeyboardInterrupt:
            say(f"✕ {self.what.rstrip('…')}")

    def took(self) -> str:
        return long(time.monotonic() - self.began)

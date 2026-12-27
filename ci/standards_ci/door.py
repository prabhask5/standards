"""`standards machine open`: a port of a hired machine, or of a virtual machine on it, at an address here
(docs/machines.md). A runner has no address and nothing can be sent to it, so each request is a piece of work like any
other command: what the browser sent goes there as what a command reads, and what it prints is the answer."""

from __future__ import annotations

import base64
import contextlib
import socketserver
import sys
import threading
import time

from . import machines

HEAD = 64 * 1024            # of a request, before its body
BODY = 1_400_000            # what fits into one piece of work
NOBODY = 7                  # how the command ends when nothing listens at the port
LOOKS = 20                  # seconds between two looks whether the machine is still there
OWN = ("connection", "keep-alive", "proxy-connection")


class Bad(Exception):
    """What this cannot pass on: (status, why)."""


def ask(port: int) -> str:
    """Sends what it reads to a port of the machine it runs on, and prints what comes back: bash alone, which every
    system has."""
    return f"{{ exec 3<>/dev/tcp/localhost/{port}; }} 2>/dev/null || exit {NOBODY}; cat >&3 2>/dev/null; exec cat <&3"


def request(read, write, host: str = "") -> bytes:
    """One request of a browser or a program, whole, as it is passed on. b"" when there was none."""
    head = b""
    while b"\r\n\r\n" not in head:
        more = read(1)
        if not more:
            return b""
        head += more
        if len(head) > HEAD:
            raise Bad(431, "the head of this request is too long")
    first, *lines = head[:-4].split(b"\r\n")
    fields = [(n.strip().lower().decode("latin-1"), line) for line in lines for n in [line.partition(b":")[0]]]
    value = lambda name: next((line.partition(b":")[2].strip().decode("latin-1") for n, line in fields if n == name), "")
    if "upgrade" in value("connection").lower() and value("upgrade"):
        raise Bad(501, "a WebSocket does not go through `standards machine open`")
    if value("expect").lower() == "100-continue":
        write(b"HTTP/1.1 100 Continue\r\n\r\n")
    body = b""
    if "chunked" in value("transfer-encoding").lower():
        while True:
            size = b""
            while not size.endswith(b"\r\n"):
                size += read(1) or _cut()
            n = int(size.split(b";")[0], 16)
            part = _all(read, n + 2)
            body += size + part
            _fits(body)
            if n == 0:
                break
    elif value("content-length"):
        n = int(value("content-length"))
        _fits(range(n))
        body = _all(read, n)
    kept = [line for name, line in fields if name not in (*OWN, "expect", *(("host",) if host else ()))]
    if host:
        kept.insert(0, f"Host: {host}".encode("latin-1"))
    return b"\r\n".join([first, *kept, b"Connection: close", b"", b""]) + body


def _cut() -> bytes:
    raise Bad(400, "the request ended before it was whole")


def _fits(body) -> None:
    if len(body) > BODY:
        raise Bad(413, f"a request through here has {BODY // 1000} KB at most: send a larger file with the checkout")


def _all(read, n: int) -> bytes:
    out = b""
    while len(out) < n:
        out += read(n - len(out)) or _cut()
    return out


def answer(status: int, why: str) -> bytes:
    text = f"standards: {why}\n".encode()
    return f"HTTP/1.1 {status} Not passed on\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {len(text)}\r\nConnection: close\r\n\r\n".encode() + text


def passes(one, port: int, within: str, host: str, read, write) -> None:
    """One request to its answer, as it comes: a page that streams streams here too."""
    from . import hired
    try:
        said = request(read, write, host)
        if not said:
            return
    except (Bad, ValueError) as e:
        write(answer(*e.args) if isinstance(e, Bad) else answer(400, "that is no HTTP request"))
        return
    line, at, any_ = ask(port), 0, False
    called = f"port {port}" + (f" of {within}" if within else "")
    try:
        n = one.work(do="run", run=machines.inside(within, line) if within else line, name=called, input=base64.b64encode(said).decode())
        while True:
            got = one.ask("GET", f"/work/{n}?from={at}&wait={hired.WAIT}", timeout=hired.WAIT + 30)
            if got["lost"]:  # it came faster than this could take it: half an answer must not look like a whole one
                return
            part = base64.b64decode(got["output"] or "")
            if part:
                any_ = True
                try:
                    write(part)
                except OSError:
                    one.work(do="stop", of=n)
                    return
            at = got["next"]
            if got["came"]:
                if not any_:
                    write(answer(502, f"nothing answers at {called}" if got["came"]["code"] == NOBODY else got["came"].get("says") or f"{called} said nothing"))
                return
    except (hired.Lost, hired.Refused) as e:
        with contextlib.suppress(OSError):
            if not any_:
                write(answer(502, f"the machine does not answer: {e}"))


def open_(one, port: int, within: str = "", host: str = "", at: int = 0) -> int:
    """Until it is stopped, or the machine has ended."""
    from . import hired
    now = one.stands()
    if not now or now["stands"]["state"] != "ready":
        raise hired.Refused("this checkout has no machine that is ready: `standards machine start` or `up` first")

    class Each(socketserver.StreamRequestHandler):
        def handle(self):
            with contextlib.suppress(OSError):
                passes(one, port, within, host, self.rfile.read, self.connection.sendall)

    class Door(socketserver.ThreadingTCPServer):
        allow_reuse_address, daemon_threads, request_queue_size = True, True, 64

    try:
        door = Door(("127.0.0.1", at or port), Each)
    except OSError as e:
        raise hired.Refused(f"port {at or port} cannot be had here ({e.strerror}): take another one with --at") from None
    threading.Thread(target=door.serve_forever, daemon=True).start()
    print(f"http://127.0.0.1:{door.server_address[1]} is port {port}" + (f" of {within}" if within else " of the machine") + ". It is open until this is stopped, or the machine has had no request for ten minutes.", flush=True)
    try:
        while one.stands():
            time.sleep(LOOKS)
    except KeyboardInterrupt:
        return 0
    finally:
        door.shutdown()
    print("standards: the machine has ended", file=sys.stderr)
    return 3

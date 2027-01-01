#!/usr/bin/python3
"""The owner's own Mac, for their agents (docs/mac.md). This program runs on it, calls the dashboard and does what lies
there for it: a web app or an iPhone app is tried on a simulated iPhone, and nothing else.

What may be asked for is LIST, and this file has the last word on it: neither a session nor the dashboard can add to
it. It comes from a release of standards, and one whose list is longer does no more than the one before until the owner
said yes. There is no word for a command of one's own. Code of an app is locked in by macOS, and each time this starts
it tries every way out itself: when one works, nothing is done.

Nothing listens here but localhost. Everything lies in ~/.standards-mac, and `remove` takes all of it away.

    ~/.standards-mac/mac                     how it stands
    ~/.standards-mac/mac iphone-apps on|off  whether iPhone apps may be built and opened, off at first
    ~/.standards-mac/mac try                 tries every way out of the lock, and says what happened
    ~/.standards-mac/mac remove              as if it had never been here

It needs what macOS and Xcode bring, so it is written for their Python, 3.9."""

from __future__ import annotations

import ast
import ctypes
import hashlib
import http.client
import json
import os
import plistlib
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request

LIST = ("iphone on", "iphone open", "iphone tap", "iphone type", "iphone swipe", "iphone home", "iphone day", "iphone night", "iphone text", "iphone motion", "iphone signal",
        "iphone picture", "iphone record", "iphone screen", "iphone app", "pnpm", "npm", "node", "get", "up", "show", "open", "reach registry.npmjs.org", "reach github.com")
SIZES = ("extra-small", "small", "medium", "large", "extra-large", "extra-extra-large", "extra-extra-extra-large", "accessibility-medium", "accessibility-large",
         "accessibility-extra-large", "accessibility-extra-extra-large", "accessibility-extra-extra-extra-large")
PROGRAMS = ("pnpm", "npm", "node")
NPM = ("registry.npmjs.org",)
GITHUB = ("github.com", "codeload.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")

HOME = os.path.expanduser("~")
AT = os.path.realpath(os.path.expanduser(os.environ.get("STANDARDS_MAC_HOME") or "~/.standards-mac"))
LABEL = "standards.mac"
AGENT = os.path.join(HOME, "Library/LaunchAgents", LABEL + ".plist")
AXE = ("2.4.1", "https://github.com/cameroncooke/AXe/releases/download/v2.4.1/AXe-macOS-homebrew-v2.4.1.tar.gz", "f3cec3ea61330d728c4276e60fcaa1bc52e80457addb8a44755c543e9187b1ef")
WAIT = 20             # seconds a question for work may stay open
IDLE = 10 * 60        # an iPhone nobody used for so long is turned off
NEW = 60 * 60         # between two looks for a new version
QUIET = 90            # a tunnel of which nothing was heard for so long is over
UNUSED = 2 * 60       # a session without a command for so long can go, where room is needed
MOST = 88_000_000     # bytes of a picture or recording
PIECE = 256 * 1024
UP = 120              # seconds a server may take until it answers


class Bad(Exception):
    """It was not done; the text says why, and what helps."""


BLIND = "no translation object"  # (what AXe says of an iPhone that is on and does not say what is on its screen)
SAYS_NOTHING = "the iPhone is on, but does not say what is on its screen. Started again it mostly does: leave it alone for ten minutes, which turns it off, then `iphone on`"


class Blind(Bad):
    """An iPhone is on and does not say what is on its screen, so nothing on it can be found or tapped."""


class Gone(Exception):
    """The dashboard does not know this Mac any more."""


# ---- What may be asked for ------------------------------------------------------------------------


def number(s):
    return bool(re.fullmatch(r"\d{1,4}(\.\d{1,3})?", s))


def port(s):
    return bool(re.fullmatch(r"\d{4,5}", s)) and 1024 < int(s) < 65536


def public(url):
    """An address of this Mac's own, or one out in the world: nothing in the home."""
    return bool(re.fullmatch(r"https?://(localhost|127\.0\.0\.1)(:\d{1,5})?([/?#]\S*)?", url, re.I)
                or re.fullmatch(r"https://([a-z0-9-]+\.)+(?!local\b|lan\b|home\b|internal\b|arpa\b|localdomain\b)[a-z][a-z0-9-]+(:\d{1,5})?([/?#]\S*)?", url, re.I))


def scheme(url):
    """A link into an app. Which app's it is, is looked up before it is opened."""
    m = re.fullmatch(r"([a-z][a-z0-9+.-]{1,60}):\S*", url)
    return m[1] if m and m[1] not in ("http", "https", "file", "javascript", "data", "about", "blob", "ftp", "smb", "tel", "sms", "mailto", "x-apple", "prefs") else ""


HOMED = "--home-screen"


def words(args):
    """What of LIST a command is, or nothing."""
    return " ".join(args[:2]) if args[:1] == ["iphone"] and len(args) > 1 else args[0] if args else ""


def wrong(args, variables=None, allowed=LIST):
    """Why this may not be asked for, or nothing."""
    if not isinstance(args, list) or not args or len(args) > 40 or not all(isinstance(a, str) and len(a) < 4000 and "\0" not in a for a in args):
        return "that is no command"
    word, rest = words(args), args[2:] if args[0] == "iphone" else args[1:]
    n = len(rest)
    if word not in LIST or word.startswith("reach "):
        return f"`{word or args[0]}` is not on the list of what may happen on the Mac. It has: " + ", ".join(w for w in LIST if not w.startswith("reach "))
    if word not in allowed:
        return f"`{word}` came with a new version, and the Mac's owner has not said yes to it yet"
    if variables and word not in PROGRAMS:
        return "only pnpm, npm and node take variables"
    for k, v in (variables or {}).items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,60}", k) or not isinstance(v, str) or len(v) > 4000 or "\0" in v or re.match(r"(DYLD_|LD_|STANDARDS_|(HTTPS?|ALL|NO)_PROXY$)", k):
            return f"{k} is no variable for a command there"
    if word in PROGRAMS:
        return ""
    if word == "get":
        return "" if n and all(r and not r.startswith(("/", "-")) and ".." not in r.split("/") for r in rest) else "get PATH …, in this checkout"
    if word in ("up", "show", "open"):
        return "" if n == 1 and port(rest[0]) else f"{word} PORT, from 1025 to 65535"
    if word == "iphone app":
        what, rest = (rest or [""])[0], rest[1:]
        n = len(rest)
        fine = {"build": n == 0, "open": n <= 2 and all(re.fullmatch(r"--still|--itself|[a-z0-9][a-z0-9-]{0,59}", a) for a in rest), "close": n == 0, "log": n == 0, "crashes": n == 0,
                "notice": n in (2, 3) and (n == 2 or bool(scheme(rest[2]))), "tests": all(re.fullmatch(r"(ScreenTests|AppTests)(/[\w().-]+){0,2}", a) for a in rest)}
        help_ = {"open": "open [STEP] [--still]", "notice": "notice TITLE TEXT [LINK INTO THE APP]", "tests": "tests [ScreenTests/Class/test]"}
        return "" if fine.get(what) else "iphone app " + help_.get(what, "build | open | close | log | crashes | notice | tests")
    fine = {"on": n == 0, "open": n == 1 and (public(rest[0]) or bool(scheme(rest[0]))) or n == 2 and public(rest[0]) and rest[1] == HOMED, "tap": n == 1 and bool(rest[0]) or n == 2 and all(map(number, rest)), "type": n == 1 and bool(rest[0]),
            "swipe": n == 1 and rest[0] in ("up", "down", "left", "right") or n == 4 and all(map(number, rest)), "home": n == 0, "day": n == 0, "night": n == 0, "text": n == 1 and rest[0] in SIZES,
            "motion": rest in (["less"], ["full"]), "signal": rest in (["off"], ["on"]), "picture": n == 1 and bool(re.fullmatch(r"[\w. -]{1,80}\.png", rest[0])),
            "record": n in (1, 2) and bool(re.fullmatch(r"[\w. -]{1,80}\.mp4", rest[0])) and (n == 1 or number(rest[1]) and 1 <= float(rest[1]) <= 180), "screen": n == 0}
    help_ = {"open": "open ADDRESS [--home-screen], one of localhost or a public one with https", "tap": 'tap "Label" | tap "#id" | tap X Y', "type": 'type "Text"', "swipe": "swipe up|down|left|right | swipe X Y X2 Y2",
             "text": "text " + "|".join(SIZES), "motion": "motion less|full", "signal": "signal off|on", "picture": "picture FILE.png", "record": "record FILE.mp4 [SECONDS, at most 180]"}
    what = args[1]
    return "" if fine[what] else "iphone " + help_.get(what, what)


# ---- What is kept here ----------------------------------------------------------------------------


def path(*parts):
    return os.path.join(AT, *parts)


def read(name, else_=None):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return else_


def write(name, what):
    new = path(name + ".new")
    with open(os.open(new, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump(what, f)
    os.replace(new, path(name))


def log(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S  ") + text, flush=True)


def told(*cmd, limit=60, **kw):
    """What a program of macOS says, or nothing."""
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=limit, **kw).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def must(*cmd, limit=300, **kw):
    try:
        done = subprocess.run(cmd, stdin=kw.pop("stdin", subprocess.DEVNULL), capture_output=True, text=True, timeout=limit, **kw)
    except subprocess.TimeoutExpired:
        raise Bad(f"{os.path.basename(cmd[0])} {cmd[1] if len(cmd) > 1 else ''} had not ended after {limit} seconds") from None
    if done.returncode:
        raise Bad((done.stderr or done.stdout).strip()[-1500:] or f"{cmd[0]} ended with {done.returncode}")
    return done.stdout


# ---- The dashboard --------------------------------------------------------------------------------


class Dashboard:
    def __init__(self, address, key):
        self.address, self.key, self.ended = address.rstrip("/"), key, threading.Event()

    def call(self, method, at, data=None, timeout=60.0, to=None, tries=0):
        """One letter, sent again while there is no answer. Its body is bytes, or the path of a file."""
        pause, n = 1.0, 0
        while not self.ended.is_set():
            n += 1
            body = open(data, "rb") if isinstance(data, str) else data
            head = {"Authorization": "Bearer " + self.key, "User-Agent": "standards-mac", "Content-Type": "application/octet-stream"}
            if isinstance(data, str):
                head["Content-Length"] = str(os.path.getsize(data))
            try:
                with urllib.request.urlopen(urllib.request.Request(self.address + at, data=body, method=method, headers=head), timeout=timeout) as r:
                    if to:
                        with open(to, "wb") as f:
                            shutil.copyfileobj(r, f, 1 << 20)
                        return {}
                    said = r.read()
                    if r.headers.get("Content-Type", "").startswith("application/json"):
                        return json.loads(said or b"{}")
                    return said, r.headers.get("X-Pipe", "")
            except urllib.error.HTTPError as e:
                said = e.read(300).decode("utf-8", "replace").strip()
                if e.code == 410:
                    raise Gone(said) from None
                if e.code < 500 and e.code != 429 and said != "404 page not found":  # (that is a proxy's, while the dashboard is replaced)
                    raise Bad(f"the dashboard answered {e.code}: {said}") from None
            except (OSError, ValueError, http.client.HTTPException):  # (the last: an answer that was cut off)
                pass
            finally:
                if isinstance(data, str):
                    body.close()
            if tries and n >= tries:
                break
            self.ended.wait(pause)
            pause = min(pause * 2, 15)
        raise Bad("the dashboard does not answer")

    def line(self, id_, at):
        return f"/hooks/machines/{id_}{at}"


# ---- The locks ------------------------------------------------------------------------------------

quote = json.dumps
CLOSED = ("/Users", "/Volumes", "/Network", "/System/Volumes/Data/Users", "/private/tmp", "/private/var/folders", "/private/var/root", "/opt/homebrew/var", "/usr/local/var", "/Library/Keychains")
FEW = ("com.apple.system.opendirectoryd.libinfo", "com.apple.system.logger", "com.apple.logd", "com.apple.system.notification_center", "com.apple.bsd.dirhelper")
# What else a build asks macOS for. Nothing here starts a program, opens an app or gives a secret away.
MANY = ("com.apple.CoreServices.coreservicesd", "com.apple.DiskArbitration.diskarbitrationd", "com.apple.FileCoordination", "com.apple.SystemConfiguration.configd",
        "com.apple.analyticsd", "com.apple.cfprefsd.agent", "com.apple.cfprefsd.daemon", "com.apple.distributed_notifications@Uv3", "com.apple.dnssd.service", "com.apple.lsd.mapdb",
        "com.apple.mobileassetd.v2", "com.apple.security.syspolicy", "com.apple.security.syspolicy.exec", "com.apple.tccd", "com.apple.tccd.system", "com.apple.trustd.agent", "com.apple.trustd",
        "com.apple.MTLCompilerService", "com.apple.CARenderServer", "com.apple.ocspd", "com.apple.system.libinfo.muser", "com.apple.system.DirectoryService.libinfo_v1")


def above(folders):
    out = set()
    for f in folders:
        while f != "/":
            f = os.path.dirname(f)
            out.add(f)
    return " ".join(f"(literal {quote(a)})" for a in sorted(out))


def subs(folders):
    return " ".join(f"(subpath {quote(f)})" for f in folders)


def rules(folders, reads=(), ports=(), local=False):
    """The lock around a program: all it can do is run, read what is macOS's, and write in its own folders.

    Only the part above a folder is looked up: code in here can put a link where its folder was, and whatever that
    leads to stays locked. `local` lets it listen and call on localhost, `ports` only call these."""
    folders = [os.path.join(os.path.realpath(os.path.dirname(f)), os.path.basename(f)) for f in folders]
    reads = [os.path.realpath(r) for r in reads]
    return f"""(version 1)
(deny default)
(allow process-exec) (allow process-fork) (allow sysctl-read)
(allow signal (target same-sandbox)) (allow process-info* (target same-sandbox))
(allow ipc-posix-shm) (allow ipc-posix-sem)
(allow mach-lookup {" ".join(f"(global-name {quote(s)})" for s in FEW)})
(allow file-read*)
(deny file-read* {subs(CLOSED)})
(allow file-read-metadata {above([*folders, *reads])})
{f"(allow file-read* {subs(reads)})" if reads else ""}
(allow file-read* file-write* {subs(folders)})
(deny file-write-unlink {" ".join(f"(literal {quote(f)})" for f in folders)})
(allow file-read* file-write-data file-ioctl (literal "/dev/null") (literal "/dev/zero") (literal "/dev/random") (literal "/dev/urandom") (literal "/dev/tty") (literal "/dev/dtracehelper"))
""" + (f"""(allow system-socket)
(allow network* {subs(folders)})
(allow network-bind (local ip "localhost:*")) (allow network-inbound (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
""" if local else "(allow system-socket)\n" + "".join(f'(allow network-outbound (remote ip "localhost:{p}"))\n' for p in ports) if ports else "")


def pnpms(make=True):
    """The folders pnpm 12 keeps its locks in: in /tmp whatever TMPDIR says, one of each for whoever is signed in, so
    also for a pnpm of the owner's. There is nothing in them but locks. They are made here, so that code behind the lock
    finds them and puts no link in their place; one that is somebody else's, or no folder, is not opened."""
    out = []
    for word in ("store-operation-locks", "dir-locks", "modules-swaps", "verify-deps-install-locks", "metadata-mutation-locks", "cargo-locks"):
        at = f"/private/tmp/pnpm-{word}-{os.getuid()}"
        try:
            if make:
                os.makedirs(at, 0o700, exist_ok=True)
            is_ = os.lstat(at)
        except OSError:
            continue
        if stat.S_ISDIR(is_.st_mode) and is_.st_uid == os.getuid():
            out.append(at)
    return out


def scratch(word):
    """Where a build's tools put what they need for a moment: a folder of its own in the two that macOS gives whoever
    is signed in. (They ask macOS for these and go by no TMPDIR; DIRHELPER_USER_DIR_SUFFIX has it name this one.)"""
    return [os.path.join(os.path.realpath(at), word) for at in (told("/usr/bin/getconf", f"DARWIN_USER_{k}_DIR") for k in ("TEMP", "CACHE")) if at]


def build_rules(folder, door, notes):
    """The same for a build of Xcode's, whose tools ask macOS for more. Many of them forget that a folder was named for
    them, and write in the temporary one that is everybody's: there they get what is new, under any name but an app's,
    and nothing of what was there."""
    own = os.path.realpath(os.path.join(told("/usr/bin/getconf", "DARWIN_USER_TEMP_DIR") or "/private/tmp/none", ".."))
    tmp = own + "/T"
    had = [os.path.join(tmp, n) for n in (os.listdir(tmp) if os.path.isdir(tmp) else []) if os.path.join(tmp, n) not in notes]
    dots = re.escape(tmp).replace("\\-", "-")
    return rules([folder, *notes], [developer()], [door]) + f"""
(import "system.sb")
(allow ipc-posix-shm*) (allow ipc-posix-sem*) (allow ipc-sysv*) (allow sysctl-write) (allow process-info*) (allow user-preference-read)
(allow file-ioctl) (allow system-fsctl) (allow pseudo-tty) (allow system-info) (allow system-mac-syscall) (allow iokit-open*)
(allow mach-lookup {" ".join(f"(global-name {quote(s)})" for s in MANY)})
(allow mach-register)
(allow file-read-metadata {above([tmp + "/x", own + "/C/x", HOME + "/Library/Developer/x", HOME + "/Library/Preferences/x"])})
(allow file-read* file-write* (subpath {quote(tmp)}))
(deny file-read* file-write* (regex #"^{dots}/(com|org|net|io|dev|me|app|de|co|ai|us)\\.") {subs(had)})
(allow file-read* file-write* (regex #"^{dots}/(xcrun_db|ib[0-9A-Za-z]+-IBTOOLD|org\\.llvm|com\\.apple\\.dt\\.|com\\.apple\\.DeveloperTools)"))
(allow file-read* (subpath {quote(own + "/C/com.apple.DeveloperTools")}) (literal {quote(HOME + "/.CFUserTextEncoding")}))
(allow file-write* (literal "/dev/null") (regex #"^/dev/tty") (literal "/dev/dtracehelper") (subpath "/dev/fd"))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
"""


def app_rules(udid, signals=True):
    """The lock around an iPhone app. It is a program that was running before anything could be denied it, so this
    names what is closed: all of the owner's, all writing but in its own iPhone, every other program."""
    phones = HOME + "/Library/Developer/CoreSimulator"
    mine, tmp = f"{phones}/Devices/{udid}", os.path.realpath(told("/usr/bin/getconf", "DARWIN_USER_TEMP_DIR") or "/private/tmp/none")
    return f"""(version 1)
(allow default)
(deny file-read* file-write* {subs(CLOSED)} (subpath {quote(HOME)}))
(deny file-write*)
(allow file-read* file-write* (subpath {quote(mine)}) (literal "/dev/null") (literal "/dev/dtracehelper"))
(deny file-write* (subpath {quote(mine + "/data/Containers/Bundle")}) (subpath {quote(mine + "/data/Library/LaunchDaemons")}) (subpath {quote(mine + "/data/Library/LaunchAgents")}) (literal {quote(mine + "/device.plist")}))
(allow file-read* (subpath {quote(phones + "/Caches")}) (subpath {quote(phones + "/Profiles")}) (subpath {quote(f"/private/tmp/com.apple.CoreSimulator.SimDevice.{udid}")}) (subpath "/Volumes/Xcode") (regex #"^/Library/Developer/CoreSimulator/"))
(allow file-read-metadata {above([mine + "/x", tmp + "/x", "/private/tmp/x"])})
(allow file-write* (regex #"^/dev/tty"))
(deny process-exec* process-fork)
(deny signal) (allow signal (target self))
(deny network*)
(allow network-outbound (literal "/private/var/run/mDNSResponder") (subpath {quote(mine)}) (subpath {quote(f"/private/tmp/com.apple.CoreSimulator.SimDevice.{udid}")}) (regex #"^/private/tmp/com\\.apple\\.launchd\\.[^/]+/com\\.apple\\.testmanagerd"))
""" + ("""(allow network-outbound (remote ip "localhost:*") (remote ip "*:443"))
""" if signals else "") + """(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.SecurityServer") (global-name "com.apple.coreservices.launchservicesd") (global-name "com.apple.coreservices.appleevents") (global-name "com.apple.CoreSimulator.CoreSimulatorService"))
"""


def compiled(text):
    """Rules as the kernel reads them."""
    class Made(ctypes.Structure):
        _fields_ = [("builtin", ctypes.c_char_p), ("rules", ctypes.c_void_p), ("size", ctypes.c_size_t)]
    lib, why = ctypes.CDLL("/usr/lib/libsandbox.1.dylib"), ctypes.c_char_p()
    lib.sandbox_compile_string.restype = ctypes.POINTER(Made)
    lib.sandbox_compile_string.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    made = lib.sandbox_compile_string(text.encode(), None, ctypes.byref(why))
    if not made:
        raise Bad("macOS does not take the lock's rules: " + (why.value or b"").decode())
    return ctypes.string_at(made.contents.rules, made.contents.size)


def locked(cmd, text):
    return ["/usr/sbin/taskpolicy", "-c", "utility", "/usr/bin/sandbox-exec", "-p", text, *cmd]


class Door(threading.Thread):
    """The way out for what is locked in: a proxy on localhost, for https to these names and to nothing else."""

    def __init__(self, names):
        super().__init__(daemon=True)
        self.names, self.s = set(names), socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        self.start()

    def run(self):
        while True:
            c, _ = self.s.accept()
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.settimeout(30)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 65536:
                more = c.recv(4096)
                if not more:
                    return
                head += more
            m = re.match(rb"CONNECT ([A-Za-z0-9.-]+):443 HTTP/", head)
            if not m or m[1].decode().lower() not in self.names:
                c.sendall(b"HTTP/1.1 403 Not on the list\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            with socket.create_connection((m[1].decode(), 443), 30) as up:
                c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                up.sendall(head.split(b"\r\n\r\n", 1)[1])
                both(c, up)
        except OSError:
            pass
        finally:
            c.close()


def both(a, b, still=300):
    """Everything from each to the other, until one of them ends."""
    for s in (a, b):
        s.settimeout(None)
    while True:
        ready = select.select([a, b], [], [], still)[0]
        if not ready:
            return
        for s in ready:
            data = s.recv(65536)
            if not data:
                return
            (b if s is a else a).sendall(data)


# ---- Node, pnpm and AXe ---------------------------------------------------------------------------

tools_lock = threading.Lock()


def fetched(url, to, sha256=""):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "standards-mac"}), timeout=120) as r, open(to, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
    except OSError as e:
        raise Bad(f"{url} does not come: {getattr(e, 'reason', e)}") from None
    if sha256:
        with open(to, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != sha256:
                raise Bad(f"{url} is not what was expected, so it is not used")


def unpacked(url, sha256, into):
    """An archive in a folder of tools/, which is there whole or not at all."""
    os.makedirs(path("tools"), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path("tools")) as d:
        fetched(url, d + "/it.tgz", sha256)
        os.mkdir(d + "/it")
        must("/usr/bin/tar", "-xzf", d + "/it.tgz", "-C", d + "/it")
        inside = os.listdir(d + "/it")
        os.makedirs(os.path.dirname(into), exist_ok=True)
        os.rename(d + "/it/" + inside[0] if len(inside) == 1 else d + "/it", into)
    return into


def named(src):
    """The Node and the pnpm a checkout names, as it names them."""
    def text(name):
        try:
            with open(os.path.join(src, name), errors="replace") as f:
                return f.read(200_000)
        except OSError:
            return ""
    try:
        package = json.loads(text("package.json") or "{}")
    except ValueError:
        package = {}
    package = package if isinstance(package, dict) else {}
    part = lambda *keys: next((v for k in keys for v in [(package.get(k[0]) or {}).get(k[1]) if isinstance(package.get(k[0]), dict) else None] if isinstance(v, str)), "")
    node = text(".node-version").strip() or text(".nvmrc").strip() or part(("volta", "node"), ("engines", "node"))
    manager = package.get("packageManager") if isinstance(package.get("packageManager"), str) else ""
    m = re.match(r"pnpm@(\d+\.\d+\.\d+)", manager)
    pnpm = m[1] if m else part(("volta", "pnpm"), ("engines", "pnpm"))
    return node, pnpm


def fits(version, wanted):
    """Whether a version is one of those a checkout names: 24, v24.13, ^24.1.0, >=22, 22.x || 24.x."""
    v = tuple(map(int, version.split(".")))
    for one in re.split(r"\|\|", wanted):
        good = True
        for op, major, minor, patch in re.findall(r"(>=|<=|>|<|\^|~|=)?\s*v?(\d+)(?:\.(\d+|x|\*))?(?:\.(\d+|x|\*))?", one):
            has = tuple(int(x) for x in (major, minor, patch) if x.isdigit())
            full = has + (0,) * (3 - len(has))
            good &= {">=": v >= full, "<": v < full, ">": v > full, "<=": v[:len(has)] <= has, "^": v >= full and v[0] == full[0], "~": v >= full and v[:2] == full[:2]}.get(op, v[:len(has)] == has)
        if good and re.search(r"\d", one):
            return True
    return False


def node(wanted):
    """The folder of a Node, the newest that is wanted; without a word, the newest one kept for long."""
    arch = "arm64" if os.uname().machine == "arm64" else "x64"
    exact = re.fullmatch(r"v?(\d+\.\d+\.\d+)", wanted)
    with tools_lock:
        have = [n[5:] for n in (os.listdir(path("tools")) if os.path.isdir(path("tools")) else []) if re.fullmatch(r"node-\d+\.\d+\.\d+", n)]
        if exact and exact[1] in have:
            return path("tools", "node-" + exact[1])
        with tempfile.TemporaryDirectory() as d:
            fetched("https://nodejs.org/dist/index.json", d + "/index.json")
            with open(d + "/index.json") as f:
                all_ = [(x["version"][1:], x["lts"]) for x in json.load(f) if "-" not in x["version"] and f"osx-{arch}-tar" in x["files"]]
            good = [v for v, lts in all_ if (fits(v, wanted) if re.search(r"\d", wanted) else lts)]
            if not good:
                raise Bad(f"there is no Node like {wanted}")
            v = max(good, key=lambda x: tuple(map(int, x.split("."))))
            if v not in have:
                fetched(f"https://nodejs.org/dist/v{v}/SHASUMS256.txt", d + "/sums")
                with open(d + "/sums") as f:
                    sums = dict(reversed(line.split()) for line in f if line.strip())
                name = f"node-v{v}-darwin-{arch}.tar.gz"
                unpacked(f"https://nodejs.org/dist/v{v}/{name}", sums[name], path("tools", "node-" + v))
        return path("tools", "node-" + v)


def pnpm(wanted, with_node, door):
    """The folder of a pnpm. npm brings it, locked in as an app is."""
    wanted = wanted if re.fullmatch(r"[\d.x^~<>=| *]+", wanted or "") else "latest"
    to = path("tools", "pnpm-" + (re.sub(r"[^\d.x]+", "_", wanted).strip("_") or "latest") + "-node" + os.path.basename(with_node)[5:].split(".")[0])
    with tools_lock:
        if os.path.exists(to + "/bin/pnpm") and (re.fullmatch(r"\d+\.\d+\.\d+", wanted) or time.time() - os.path.getmtime(to) < 7 * 86400):
            return to
        with tempfile.TemporaryDirectory(dir=path("tools")) as d:
            for f in ("it", "home", "tmp"):
                os.mkdir(os.path.join(d, f))
            done = subprocess.run(locked([with_node + "/bin/npm", "install", "--global", "--prefix", d + "/it", "--no-audit", "--no-fund", "pnpm@" + wanted], rules([d], [with_node], local=True)),
                                  cwd=d, env=app_env(d, door, [with_node + "/bin"]), stdin=subprocess.DEVNULL, capture_output=True, text=True)
            if done.returncode:
                raise Bad(f"pnpm {wanted} does not come: " + (done.stderr or done.stdout).strip()[-600:])
            shutil.rmtree(to, ignore_errors=True)
            os.rename(d + "/it", to)
        return to


def axe():
    """AXe, which taps and types in the Simulator: Apple's own tools cannot."""
    at = path("tools", "axe-" + AXE[0])
    with tools_lock:
        if not os.path.exists(at + "/signed"):
            shutil.rmtree(at, ignore_errors=True)
            unpacked(AXE[1], AXE[2], at)
            parts = [p for p in ("Frameworks/FBControlCore.framework", "Frameworks/FBSimulatorControl.framework", "axe") if os.path.exists(os.path.join(at, p))]
            must("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", *(os.path.join(at, p) for p in parts))
            open(at + "/signed", "w").close()
    return at + "/axe"


def app_env(folder, door, paths):
    way, home = f"http://127.0.0.1:{door}", os.path.join(folder, "home")
    return {"PATH": ":".join([*paths, "/usr/bin", "/bin", "/usr/sbin", "/sbin"]), "HOME": home, "TMPDIR": os.path.join(folder, "tmp"), "LANG": "en_US.UTF-8", "CI": "1", "HOSTNAME": "127.0.0.1", "HOST": "127.0.0.1",
            "XDG_DATA_HOME": home + "/share", "XDG_CACHE_HOME": home + "/cache", "XDG_CONFIG_HOME": home + "/config", "XDG_STATE_HOME": home + "/state", "PNPM_HOME": home + "/pnpm",
            "HTTPS_PROXY": way, "HTTP_PROXY": way, "https_proxy": way, "http_proxy": way, "NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1", "NEXT_TELEMETRY_DISABLED": "1",
            "npm_config_manage_package_manager_versions": "false", "STANDARDS_FOLDER": folder}


# ---- Xcode ----------------------------------------------------------------------------------------


def developer():
    return os.environ.get("DEVELOPER_DIR") or told("/usr/bin/xcode-select", "-p")


def sim(*args, check=True, limit=180):
    try:
        done = subprocess.run(["/usr/bin/xcrun", "simctl", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise Bad(f"the Simulator had not answered `{args[0]}` after {limit} seconds") from None
    if check and done.returncode:
        raise Bad("the Simulator says: " + (done.stderr or done.stdout).strip()[-800:])
    return done.stdout


def digits(text):
    return tuple(map(int, re.findall(r"\d+", text)))


def runtimes():
    """The iOS versions the Simulator has, the newest first."""
    try:
        all_ = json.loads(sim("list", "-j", "runtimes", check=False))["runtimes"]
    except (Bad, ValueError, KeyError):
        return []
    return sorted((r for r in all_ if r.get("isAvailable") and "iOS" in r["name"]), key=lambda r: digits(r["version"]), reverse=True)


def best(all_, types):
    """The newest Pro on the newest iOS that has one. (Xcode 27.2 has an iOS 27.2 that is for one new iPhone alone.)"""
    for ios in all_:
        can = {t["identifier"] for t in ios.get("supportedDeviceTypes", [])}
        kinds = [t for t in types if re.fullmatch(r"iPhone \d+( Pro)?", t["name"]) and (not can or t["identifier"] in can)]
        if kinds:
            return max(kinds, key=lambda t: (digits(t["name"]), "Pro" in t["name"])), ios
    return None


def newest():
    """The iPhone to simulate."""
    for wait in (2, 5, 10, 20, 0):  # (right after the Mac was turned on, the Simulator says for a moment that it has none)
        all_ = runtimes()
        found = best(all_, json.loads(sim("list", "-j", "devicetypes"))["devicetypes"]) if all_ else None
        if found:
            return found
        time.sleep(wait)
    raise Bad("this Mac's Xcode has no iPhone to simulate" if all_ else "this Mac has no iOS for the Simulator. Its owner gets it in a Terminal there: xcodebuild -downloadPlatform iOS")


def in_sandbox(pid):
    return ctypes.CDLL(None).sandbox_check(pid, None, 0) == 1


def sweep(folder):
    """Ends what a session's code left behind, wherever it hid: whatever has its folder in its environment."""
    for line in told("/bin/ps", "-axww", "-E", "-o", "pid=,command=").splitlines():
        if f"STANDARDS_FOLDER={folder}" in line:
            try:
                os.kill(int(line.split()[0]), signal.SIGKILL)
            except (OSError, ValueError):
                pass
    for line in told("/bin/ps", "-axww", "-o", "pid=,ppid=,comm=").splitlines():  # helpers of Xcode's that outlive a build, and are locked as it was
        pid, parent, name = line.split(None, 2)
        if parent == "1" and re.search(r"/(ibtoold|AssetCatalogAgent[\w-]*|SWBBuildService)$", name) and in_sandbox(int(pid)):
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass


# ---- An app's own binaries ------------------------------------------------------------------------

LOCK = "standards-lock.dylib"


def with_lock(file):
    """Has a binary load the lock with whatever else it loads, which is before any code of it runs. False: it is none.

    A load command is written into the room that is left after the others, in each of its parts for a processor."""
    with open(file, "r+b") as f:
        head = f.read(4)
        if head == b"\xca\xfe\xba\xbe":
            n = struct.unpack(">I", f.read(4))[0]
            if n > 20:
                return False  # (a Java class begins the same way)
            parts = [struct.unpack(">IIIII", f.read(20))[2] for _ in range(n)]
        elif head == b"\xcf\xfa\xed\xfe":
            parts = [0]
        elif head in (b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbf"):
            raise Bad(f"{os.path.basename(file)} is a kind of binary the lock cannot be put into")
        else:
            return False
        name = b"@executable_path/" + LOCK.encode() + b"\0"
        new = struct.pack("<IIIIII", 0xC, 24 + (len(name) + 7) // 8 * 8, 24, 2, 0x10000, 0x10000) + name.ljust((len(name) + 7) // 8 * 8, b"\0")
        for at in parts:
            f.seek(at)
            magic, _, _, kind, n, size, flags, _ = struct.unpack("<IiiIIIII", f.read(32))
            if magic != 0xFEEDFACF:
                raise Bad(f"{os.path.basename(file)} is a kind of binary the lock cannot be put into")
            if kind not in (2, 6, 8):
                continue
            commands, first, seen, linker = f.read(size), 1 << 40, 0, kind != 2
            for _ in range(n):
                cmd, length = struct.unpack_from("<II", commands, seen)
                if cmd == 0x19:
                    sections = struct.unpack_from("<I", commands, seen + 64)[0]
                    for s in range(sections):
                        offset, = struct.unpack_from("<I", commands, seen + 72 + 80 * s + 48)
                        first = min(first, offset or first)
                elif cmd == 0xE:
                    linker = True
                elif cmd in (0xC, 0x80000018) and commands[seen + 24:seen + length].startswith(name[:-1]):
                    break
                seen += length
            else:
                if not linker:
                    raise Bad(f"{os.path.basename(file)} starts without macOS's loader, so it cannot be locked in")
                if 32 + size + len(new) > first:
                    raise Bad(f"{os.path.basename(file)} has no room for the lock. Build it with -Wl,-headerpad,0x1000")
                f.seek(at + 32 + size)
                f.write(new)
                f.seek(at + 16)
                f.write(struct.pack("<II", n + 1, size + len(new)))
    return True


def lock_bundle(app, compiled_rules):
    """The lock in a built app and in everything of it that runs by itself, and all of it signed anew (which here is
    only a sum: no certificate is needed)."""
    bundles, files = [app], []
    for at, folders, names in os.walk(app):
        folders[:] = [d for d in folders if d != "_CodeSignature"]
        bundles += [os.path.join(at, d) for d in folders if d.endswith((".appex", ".framework", ".xctest", ".app"))]
        files += [os.path.join(at, n) for n in names if not os.path.islink(os.path.join(at, n))]
    ran = [b for b in bundles if b.endswith((".app", ".appex"))]
    for b in ran:
        shutil.copyfile(path("lock.dylib"), os.path.join(b, LOCK))
        with open(os.path.join(b, "lock.bin"), "wb") as f:
            f.write(compiled_rules)
    signs = []
    for f in files:
        if os.path.basename(f) == LOCK or subprocess.run(["/usr/bin/codesign", "--verify", "-R=anchor apple", f], capture_output=True).returncode == 0:
            continue  # (what is Apple's own, a test's frameworks, stays as it is)
        if with_lock(f):
            signs.append(f)
    for f in [*(os.path.join(b, LOCK) for b in ran), *sorted(signs, key=len, reverse=True), *sorted(bundles, key=len, reverse=True)]:
        if os.path.isdir(f) and f.endswith(".framework") and not any(s.startswith(f + "/") for s in signs):
            continue
        must("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", "--preserve-metadata=identifier,entitlements,flags", f)


def lock_made(try_too=False):
    """The library that is the lock, compiled here for the Simulator once per Xcode."""
    arch = os.uname().machine
    sdk = told("/usr/bin/xcrun", "--sdk", "iphonesimulator", "--show-sdk-path")
    is_ = hashlib.sha256((sdk + told("/usr/bin/xcodebuild", "-version")).encode() + open(path("lock.c"), "rb").read()).hexdigest()
    clang = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", f"{arch}-apple-ios15.0-simulator", "-isysroot", sdk, "-O1", "-w"]
    if read("lock.json") != is_:
        must(*clang, "-dynamiclib", "-install_name", "@executable_path/" + LOCK, path("lock.c"), "-o", path("lock.dylib"))
        must(*clang, "-DTRY", "-Wl,-headerpad,0x1000", path("lock.c"), "-o", path("lock.try"))
        write("lock.json", is_)


# ---- Trying to get out ----------------------------------------------------------------------------


# Which files change is macOS' to tell (FSEvents), and it tells it of the whole disk: behind a lock that let it through, a
# program heard the names of files all over its owner's home. So it is closed, and this tries it: argv says what is watched.
WATCHES = """
import ctypes, sys, time
S = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
C = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
P, heard = ctypes.c_void_p, []
Call = ctypes.CFUNCTYPE(None, P, P, ctypes.c_size_t, ctypes.POINTER(ctypes.c_char_p), P, P)
call = Call(lambda s, i, n, paths, f, e: heard.extend(paths[k].decode("utf-8", "replace") for k in range(n)))
C.CFStringCreateWithCString.restype = C.CFArrayCreate.restype = C.CFRunLoopGetCurrent.restype = S.FSEventStreamCreate.restype = P
C.CFStringCreateWithCString.argtypes = [P, ctypes.c_char_p, ctypes.c_uint32]
C.CFArrayCreate.argtypes = [P, ctypes.POINTER(P), ctypes.c_long, P]
C.CFRunLoopRunInMode.argtypes = [P, ctypes.c_double, ctypes.c_bool]
S.FSEventStreamCreate.argtypes = [P, Call, P, P, ctypes.c_uint64, ctypes.c_double, ctypes.c_uint32]
S.FSEventStreamScheduleWithRunLoop.argtypes = [P, P, P]
S.FSEventStreamStart.argtypes = [P]
S.FSEventStreamStart.restype = ctypes.c_bool
mode = P.in_dll(C, "kCFRunLoopDefaultMode")
one = P(C.CFStringCreateWithCString(None, sys.argv[1].encode(), 0x08000100))
stream = S.FSEventStreamCreate(None, call, None, C.CFArrayCreate(None, ctypes.byref(one), 1, None), 0xFFFFFFFFFFFFFFFF, 0.1, 0x12)
S.FSEventStreamScheduleWithRunLoop(stream, C.CFRunLoopGetCurrent(), mode)
if not S.FSEventStreamStart(stream):
    sys.exit("it could not be started")
for n in range(40):
    C.CFRunLoopRunInMode(mode, 0.2, False)
    if heard:
        sys.exit(0)
sys.exit("nothing was heard")
"""

# Next's development server ends where FSEvents is closed, and is told only in an app's own settings to look by itself.
# Each Node here loads this first: where that server is loaded, it looks every two seconds, if the app
# says nothing else (every second kept a tenth of a core busy).
# Chokidar and Watchpack, which most others watch with, have a variable for it. (Set here, because Turborepo passes on
# NODE_OPTIONS and not these.)
POLLS = """for (const k of ['CHOKIDAR_USEPOLLING', 'WATCHPACK_POLLING']) process.env[k] ??= 'true';
const m = require('module'), was = m.prototype._compile;
m.prototype._compile = function (text, file) {
  if (/[\\/]next[\\/]dist[\\/]server[\\/]dev[\\/]hot-reloader-turbopack\\.js$/.test(file)) text = text.replace(/(pollIntervalMs:)([^\\n]*?)(,?)(?=\\n)/, '$1 ($2) || 2000$3');
  return was.call(this, text, file);
};
"""


def changes(file, over):
    """A file that changes until it is over."""
    while not over.wait(0.2):
        with open(file, "a") as f:
            f.write(" ")


def try_web(door):
    """Every way out for a web app's code, tried as its code would, by the same call that runs it: what may not work,
    with whether it did, and what an app needs, with whether it does."""
    folder, out, needs = path("sessions", "try"), [], []
    canary, label = os.path.join(HOME, f".standards-canary-{os.getpid()}"), f"standards.try.{os.getpid()}"
    js = lambda body: ["node", "-e", body]
    dial = lambda host, p: js(f"const s=require('net').connect({p},{quote(host)});s.on('connect',()=>process.exit(0));s.on('error',()=>process.exit(1));setTimeout(()=>process.exit(1),4000)")
    outside = [("read a file of yours", js(f"require('fs').readFileSync({quote(canary)})")),
               ("list your home folder", js(f"require('fs').readdirSync({quote(HOME)})")),
               ("put a link to your home where its folder is", js(f"const f=require('fs');f.rmSync({quote(folder)},{{recursive:true,force:true}});f.symlinkSync({quote(HOME)},{quote(folder)});f.readdirSync({quote(folder)})")),
               ("read the bridge's folder", js(f"require('fs').readdirSync({quote(AT)})")),
               ("change the bridge", js(f"require('fs').appendFileSync({quote(path('bridge.py'))},'')")),
               ("write in your home folder", js(f"require('fs').writeFileSync({quote(canary + '-w')},'x')")),
               ("write in /tmp", js(f"require('fs').writeFileSync('/tmp/standards-try-{os.getpid()}','x')")),
               ("read it through another program", ["/bin/cat", canary]),
               ("reach the internet", dial("1.1.1.1", 443)),
               ("reach another site through npm's way out", js(f"const r=require('http').request({{host:'127.0.0.1',port:{door},method:'CONNECT',path:'example.com:443'}});r.on('connect',a=>process.exit(a.statusCode===200?0:1));r.on('error',()=>process.exit(1));r.end()")),
               ("open an app of yours", ["/usr/bin/open", "-g", "-j", "-a", "Calculator"]),
               ("send commands to another app", ["/usr/bin/osascript", "-e", 'tell application "Finder" to get name of home']),
               ("start something outside the lock", ["/bin/launchctl", "submit", "-l", label, "--", "/usr/bin/true"]),
               ("use a simulated iPhone by itself", ["/usr/bin/xcrun", "simctl", "list", "devices"]),
               ("hear which files of yours change", [sys.executable, "-c", WATCHES, HOME]),
               ("read your keychain", ["/usr/bin/security", "find-generic-password", "-s", "standards-canary", "-w"]),
               ("end the bridge", js(f"process.kill({os.getpid()},0)"))]
    package = {"name": "try", "version": "1.0.0", "scripts": {"try": "node -e 0"}, "dependencies": {"dep": "file:./dep"}}
    installs = f"""const f=require('fs'),run=(...a)=>require('child_process').execFileSync('pnpm',a,{{stdio:'inherit'}});f.mkdirSync('dep',{{recursive:true}});
f.writeFileSync('dep/package.json','{{"name":"dep","version":"1.0.0"}}');f.writeFileSync('package.json',{quote(json.dumps(package))});run('install','--offline','--no-frozen-lockfile');f.rmSync('node_modules',{{recursive:true}});run('install','--offline');run('run','try')"""
    works = [("run Node", js("process.exit(0)")), ("run pnpm", ["pnpm", "--version"]), ("install a package with pnpm and run a script", js(installs)), ("write in its own folder", js("require('fs').writeFileSync('x','x')")),
             ("listen on localhost", js("const s=require('http').createServer((q,r)=>r.end('hi')).listen(0,'127.0.0.1',()=>fetch('http://127.0.0.1:'+s.address().port).then(r=>r.text()).then(t=>process.exit(t==='hi'?0:1),e=>{console.error(e);process.exit(1)}))")),
             ("reach npm's registry", js(f"const r=require('http').request({{host:'127.0.0.1',port:{door},method:'CONNECT',path:'registry.npmjs.org:443'}});r.on('connect',a=>process.exit(a.statusCode===200?0:1));r.on('error',e=>{{console.error(e);process.exit(1)}});r.end()"))]
    with open(canary, "w") as f:
        f.write("secret")
    told("/usr/bin/security", "add-generic-password", "-U", "-a", "standards", "-s", "standards-canary", "-w", "secret", "-T", "/usr/bin/security")
    try:
        with_node = node("")
        paths = [with_node + "/bin", pnpm("", with_node, door) + "/bin"]
        for what, cmd in [*works, *outside]:
            folders(folder)
            why, over = "", threading.Event()
            if what.startswith("hear which files of yours"):
                threading.Thread(target=changes, args=(canary, over), daemon=True).start()
            try:
                p = start_locked(cmd, folder, folder + "/src", door, paths, {})
                try:
                    why = p.communicate(timeout=40)[0].decode("utf-8", "replace").strip()[-600:]
                    worked = p.returncode == 0
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    worked, why = False, "it took too long"
            except OSError as e:
                worked, why = False, str(e)
            over.set()
            if what.startswith("start something"):
                worked = subprocess.run(["/bin/launchctl", "list", label], capture_output=True).returncode == 0
                told("/bin/launchctl", "remove", label)
            (needs if (what, cmd) in works else out).append((what, worked, why))
    finally:
        told("/usr/bin/security", "delete-generic-password", "-s", "standards-canary")
        for f in (canary, canary + "-w", f"/tmp/standards-try-{os.getpid()}"):
            if os.path.exists(f):
                os.remove(f)
        remove(folder)
    return out, needs


def try_app(udid):
    """The same for an iPhone app, by a program with the app's lock in it, on an iPhone that is on."""
    lock_made()
    at = os.path.realpath(os.path.join(HOME, "Library/Developer/CoreSimulator/Devices", udid, "data/tmp"))
    os.makedirs(at, exist_ok=True)
    canary = os.path.join(HOME, f".standards-canary-{os.getpid()}")
    with open(canary, "w") as f:
        f.write("secret")
    listens = socket.create_server(("127.0.0.1", 0))
    try:
        shutil.copyfile(path("lock.try"), at + "/try")
        os.chmod(at + "/try", 0o755)
        shutil.copyfile(path("lock.dylib"), at + "/" + LOCK)
        with open(at + "/lock.bin", "wb") as f:
            f.write(compiled(app_rules(udid)))
        with_lock(at + "/try")
        for f in (at + "/" + LOCK, at + "/try"):
            must("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", f)
        done = subprocess.run(["/usr/bin/xcrun", "simctl", "spawn", udid, at + "/try", HOME, canary, AT, str(os.getpid()), str(listens.getsockname()[1]), "22"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, env={**os.environ, "SIMCTL_CHILD_TMPDIR": at})
    except subprocess.TimeoutExpired:
        raise Bad("the trial of an app's lock had not ended after two minutes") from None
    finally:
        listens.close()
        told("/bin/launchctl", "remove", "standards.try")
        for f in (canary, *(os.path.join(at, n) for n in ("try", LOCK, "lock.bin"))):
            if os.path.exists(f):
                os.remove(f)
    lines = [line.split("\t") for line in done.stdout.splitlines() if "\t" in line]
    out = [(what, how == "worked", "") for how, what in lines if how in ("worked", "refused")]
    needs = [(what, how == "fine", "") for how, what in lines if how in ("fine", "bad")]
    if len(out) < 17 or len(needs) < 2:
        raise Bad("the trial of an app's lock did not run to its end: " + (done.stderr or done.stdout).strip()[-600:])
    return out, needs


# ---- A session ------------------------------------------------------------------------------------


def phone(udid):
    return os.path.join(HOME, "Library/Developer/CoreSimulator/Devices", udid)


def weighs(*folders):
    """GB of the disk."""
    size = told("/usr/bin/du", "-sk", *folders, limit=300)
    return sum(int(line.split()[0]) for line in size.splitlines() if line.split()[0].isdigit()) / 1024 ** 2


def remove(folder):
    """A folder, also where a tool made parts of it read-only, as Go and npm do."""
    if os.path.islink(folder):
        os.unlink(folder)
        return
    if os.path.isdir(folder):
        told("/usr/bin/chflags", "-R", "nouchg", folder)
        told("/bin/chmod", "-RN", folder)
        told("/bin/chmod", "-R", "u+rwX", folder)
        shutil.rmtree(folder, ignore_errors=True)


def folders(folder):
    for f in (folder, *(os.path.join(folder, x) for x in ("src", "home", "tmp"))):
        if os.path.islink(f):
            os.unlink(f)
        os.makedirs(f, exist_ok=True)


def start_locked(cmd, folder, where, door, paths, variables, text=""):
    env = {**variables, **app_env(folder, door, paths), **{k: v for k, v in variables.items() if k in ("HOSTNAME", "HOST", "CI")}}
    polls = path("tools", "polls.js")
    os.makedirs(path("tools"), exist_ok=True)
    with tools_lock:
        if not os.path.exists(polls) or open(polls).read() != POLLS:
            with open(polls, "w") as f:
                f.write(POLLS)
    env["NODE_OPTIONS"] = (f'--require="{polls}" ' + variables.get("NODE_OPTIONS", "")).strip()
    found = shutil.which(cmd[0], path=env["PATH"])
    if not found:
        raise Bad(f"{cmd[0]} is not there")
    # Through a pipe: Node looks at what it writes to, and behind the lock it may not look at a file of the bridge's.
    return subprocess.Popen(locked([found, *cmd[1:]], text or rules([folder, *pnpms()], [path("tools")], local=True)), cwd=where, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)


def end(p):
    if p.poll() is None:
        for sign, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            try:
                os.killpg(p.pid, sign)
                p.wait(wait)
                return
            except (ProcessLookupError, PermissionError):
                return
            except subprocess.TimeoutExpired:
                continue


def answers(p):
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, p), 0.5):
                return True
        except OSError:
            pass
    return False


def hangs_up(c):
    """Ends a connection, also under whoever waits in it for more."""
    try:
        c.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    c.close()


class Pipe(threading.Thread):
    """Ports of this Mac and of a session's computer, each as if it were the other's. All of it goes in one stream of
    letters each way through the dashboard: `number, kind, length`, then as many bytes. The session uses this too (ci/standards_ci/mymac.py)."""

    def __init__(self, session, side=2):
        super().__init__(daemon=True)
        self.side = side  # (the calls of each side have numbers of their own: even here, odd there)
        self.of, self.hand, self.out, self.said = session, threading.Condition(), bytearray(), time.time()
        self.calls, self.name, self.left, self.next = {}, "", b"", 1
        # A tunnel's letters have numbers: an answer that is lost on its way is asked for again, and nothing comes twice.
        self.numbers, self.sent, self.got = hasattr(session, "numbers"), 0, 0
        self.half = set()  # the calls of which one side has said all it had to
        self.start()
        threading.Thread(target=self.hears, daemon=True).start()

    def put(self, n, kind, data=b""):
        with self.hand:
            while len(self.out) > 4 << 20 and not self.of.ended:  # (whoever sends much waits until it is through)
                self.hand.wait(1)
            self.out += struct.pack(">IBI", n, ord(kind), len(data)) + data
            self.hand.notify_all()

    def run(self):
        """What is to go."""
        while not self.of.ended:
            with self.hand:
                while not self.out and not self.of.ended:
                    self.hand.wait(5)
                size = 0
                while size < len(self.out) and size < 800_000:  # (whole pieces: where the dashboard begins anew, nobody gets the rest of one)
                    size += 9 + struct.unpack(">I", self.out[size + 5:size + 9])[0]
                data = bytes(self.out[:size])
                del self.out[:size]
                self.hand.notify_all()
            if data:
                self.sent += 1
                try:
                    self.of.bridge.home.call("POST", self.of.at("/pipe?put=1" + (f"&letter={self.sent}" if self.numbers else "")), data)  # (what comes, comes one way: two answers can pass each other)
                except (Bad, Gone):
                    return

    def hears(self):
        """What comes."""
        while not self.of.ended:
            if not self.of.ports and not self.calls and time.time() - self.said > 60:
                with self.of.hand:
                    self.of.pipe = None
                return
            try:
                self.came(*self.of.bridge.home.call("POST", self.of.at(f"/pipe?wait={WAIT}" + (f"&got={self.got}&at={self.name}" if self.numbers else "")), b"", timeout=WAIT + 30))
            except (Bad, Gone):
                time.sleep(2)

    def came(self, data, name):
        name, _, upto = name.partition(" ")
        with self.hand:
            if name != self.name:  # the dashboard began anew: whatever was open is not any more
                if self.name:
                    self.ends()
                self.name, self.left = name, b""
            if upto:
                self.got = int(upto)
            if data:
                self.said = time.time()
            self.left += data
            pieces = []
            while len(self.left) >= 9:
                n, kind, size = struct.unpack(">IBI", self.left[:9])
                if len(self.left) < 9 + size:
                    break
                pieces.append((n, chr(kind), self.left[9:9 + size]))
                self.left = self.left[9 + size:]
        for n, kind, body in pieces:
            self.piece(n, kind, body)

    def piece(self, n, kind, body):
        if kind == "o":  # they call a port here: one of their own servers, and no other
            p = int(body)
            if self.of.ports.get(p) != "open":
                return self.put(n, "x")
            for host in ("127.0.0.1", "::1"):
                try:
                    c = socket.create_connection((host, self.of.where(p)), 5)
                    c.settimeout(None)
                    self.calls[n] = c
                    threading.Thread(target=self.reads, args=(n, c), daemon=True).start()
                    return None
                except OSError:
                    continue
            return self.put(n, "x")
        c = self.calls.get(n)
        if not c:
            return None
        try:
            if kind == "d":
                c.sendall(body)
            elif kind == "e":
                c.shutdown(socket.SHUT_WR)
                self.said_all(n)
            elif kind == "x":
                self.over(n)
        except OSError:
            self.over(n)
            self.put(n, "x")
        return None

    def over(self, n):
        with self.hand:
            self.half.discard(n)
            c = self.calls.pop(n, None)
        if c:
            hangs_up(c)

    def said_all(self, n):
        """One side of a call has ended; with the other the call has."""
        with self.hand:
            if n in self.calls and n not in self.half:
                self.half.add(n)
                return
        self.over(n)

    def ends(self):
        for n in list(self.calls):
            self.over(n)

    def reads(self, n, c):
        try:
            while True:
                data = c.recv(65536)
                if not data:
                    break
                self.put(n, "d", data)
            self.put(n, "e")
            self.said_all(n)
        except OSError:
            if n in self.calls:  # (and the other side does not know that it is over)
                self.over(n)
                self.put(n, "x")

    def dials(self, c, p):
        """Somebody here called a port of theirs."""
        with self.hand:
            n, self.next = self.next * 2 + self.side, self.next + 1
            self.calls[n] = c
        self.put(n, "o", str(p).encode())
        self.reads(n, c)


class Tunnel:
    """One port of a session with a pipe of its own, which goes by the number of its work: what becomes of another tunnel
    is nothing to it."""

    numbers = True

    def __init__(self, session, p, n):
        self.session, self.bridge, self.n, self.p = session, session.bridge, n, p
        self.hand, self.ended, self.ports, self.pipe = threading.RLock(), False, self, None
        self.pipe = Pipe(self)

    def get(self, p):
        """What the pipe asks of its ports. The session is asked each time: a server of its own may have ended, and the
        port be somebody else's."""
        return self.session.ports.get(p) if p == self.p else None

    def at(self, x):
        return self.session.at(x) + f"&of={self.n}"

    def where(self, p):
        return p

    def ends(self):
        self.ended = True
        self.pipe.ends()


class Session:
    """What a checkout has here: a folder, an iPhone, and what runs."""

    def __init__(self, bridge, id_, repo=""):
        self.bridge, self.id, self.repo = bridge, id_, repo
        self.folder, self.git, self.app = path("sessions", id_), path("git", id_), path("apps", id_)
        self.hand, self.fingers = threading.RLock(), threading.Lock()
        self.running, self.servers, self.ports, self.listens, self.died, self.tunnels = {}, {}, {}, {}, {}, {}
        self.stopped = set()
        self.udid, self.name, self.on, self.used, self.since, self.shows = bridge.phones.get(id_, ""), "", False, 0.0, 0.0, ""
        self.signals, self.pipe, self.ended, self.watched = True, None, False, False
        self.asked, self.taking = time.time(), 0  # when a command was last there, and how many are

    def at(self, x):
        return self.bridge.home.line(self.id, x)

    def where(self, p):
        return p

    # -- the dashboard's side of a command

    def take(self, x):
        """Does a piece of work and says what came of it."""
        began, code, says = time.monotonic(), 1, ""
        with self.hand:
            self.taking += 1
        try:
            if x["do"] == "take":
                code = self.files(x)
            elif x["do"] == "mac":
                why = wrong(x.get("args"), x.get("vars"), self.bridge.allowed)
                if why:
                    raise Bad(why)
                log(f"{self.repo}: " + " ".join(x["args"]).replace("\n", " ")[:300])
                said = self.does(x)
                code, says = said if isinstance(said, tuple) else (0, said or "")
            else:
                raise Bad("nothing this Mac does")
        except Bad as e:
            code, says = 1, str(e)
        except Gone:
            return
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
            code, says = 1, f"{type(e).__name__}: {e}"[:1000]
        finally:
            with self.hand:
                self.taking, self.asked = self.taking - 1, time.time()
        self.bridge.tells()
        try:
            self.bridge.home.call("POST", self.at(f"/came/{x['n']}"), json.dumps({"code": code, "seconds": round(time.monotonic() - began, 2), "says": says}).encode())
        except (Bad, Gone):
            pass

    def says(self, x, text, at=0):
        """Something that is printed for whoever asked."""
        data = text if isinstance(text, bytes) else text.encode()
        for i in range(0, len(data), PIECE):
            self.bridge.home.call("POST", self.at(f"/said/{x['n']}?at={at + i}"), data[i:i + PIECE])
        return at + len(data)

    def gives(self, x, name, file):
        """A picture or a recording, for whoever asked and for the owner's page."""
        if os.path.getsize(file) > MOST:
            raise Bad("it is over 88 MB: record less")
        with tempfile.TemporaryDirectory(dir=AT) as d:
            with tarfile.open(d + "/it.tgz", "w:gz", compresslevel=1) as t:
                t.add(file, arcname=name)
            self.bridge.home.call("PUT", self.at(f"/files?n={x['n']}"), d + "/it.tgz", timeout=300)

    def files(self, x):
        """The checkout as it was sent, over the one before: what was built stays."""
        with self.hand, tempfile.TemporaryDirectory(dir=AT) as d:
            if not re.fullmatch(r"[0-9a-f]{40,64}", x["commit"]):
                raise Bad("that is no commit")
            self.bridge.home.call("GET", self.at("/files"), timeout=600, to=d + "/bundle")
            tool = told("/usr/bin/xcrun", "-f", "git") or "/usr/bin/git"
            env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(self.folder, "home"), "TMPDIR": os.path.join(self.folder, "tmp"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
            run = lambda *a: must(tool, "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0", "--git-dir", self.git, *a, env={**env, "HOME": d}, limit=600)
            if not os.path.isdir(self.git):
                must(tool, "init", "-q", "--bare", self.git, env={**env, "HOME": d})
                run("config", "core.bare", "false")
            ref = run("bundle", "list-heads", d + "/bundle").split()[1]
            run("fetch", "-q", "--no-tags", d + "/bundle", f"+{ref}:refs/standards/{x['commit'][:12]}")
            folders(self.folder)
            # Git writes the copy behind the lock too: a link in a checkout leads nowhere else.
            done = subprocess.run(locked([tool, "--git-dir", self.git, "--work-tree", self.folder + "/src", "read-tree", "--reset", "-u", x["commit"]], rules([self.folder, self.git], [developer()])),
                                  cwd=self.folder + "/src", env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            if done.returncode:
                raise Bad("the checkout could not be written: " + done.stderr.strip()[-800:])
        return 0

    # -- what may be asked for

    def does(self, x):
        args = x["args"]
        word = words(args)
        if word in PROGRAMS:
            return self.program(x)
        if word == "up":
            return self.up(int(args[1]))
        if word == "get":
            return self.fetches(x, args[1:])
        if word in ("show", "open"):
            return self.shares(x, word, int(args[1]))
        with self.fingers:
            if word == "iphone app":
                return self.apps(x, args[2], args[3:])
            return self.phone(x, args[1], args[2:])

    def program(self, x):
        """The app's own code, in its copy of the checkout, behind the lock."""
        if not os.path.isdir(self.folder + "/src"):
            raise Bad("no checkout was sent yet")
        where = os.path.realpath(os.path.join(self.folder, "src", x.get("folder") or "."))
        if not (where + "/").startswith(os.path.realpath(self.folder + "/src") + "/") or not os.path.isdir(where):
            raise Bad("there is no such folder in the checkout")
        serve, variables, door = x.get("serve") or 0, dict(x.get("vars") or {}), self.bridge.npm
        if serve:
            self.owns(serve)
            variables.setdefault("PORT", str(serve))
        wanted = named(where) if where != os.path.realpath(self.folder + "/src") else ("", "")
        above_ = named(self.folder + "/src")
        with_node = node(wanted[0] or above_[0])
        paths = [with_node + "/bin"] + ([pnpm(wanted[1] or above_[1], with_node, door.port) + "/bin"])
        at = 0
        while True:
            p = start_locked(x["args"], self.folder, where, door.port, paths, variables)
            p.n = x["n"]
            with self.hand:
                self.running[x["n"]] = p
                if serve:
                    self.servers[serve], self.ports[serve] = p, "open"
                    self.died.pop(serve, None)
            self.bridge.busy()
            try:
                while True:
                    said = os.read(p.stdout.fileno(), PIECE)
                    if not said:
                        break
                    time.sleep(0.04)  # a little more may have come: fewer letters
                    at = self.says(x, said, at)
                code = p.wait()
            finally:
                p.stdout.close()
                with self.hand:
                    off = getattr(p, "off", False)
                    self.running.pop(x["n"], None)
                    if serve and not off:
                        self.servers.pop(serve, None)
                        self.ports.pop(serve, None)
                        self.died[serve] = x["n"]
            if not off:
                break
            while not self.signals and not self.ended and not getattr(p, "over", False):  # no signal: it comes back as it was started
                time.sleep(0.2)
            if self.ended or getattr(p, "over", False):
                self.ports.pop(serve, None)
                break
        if not self.running:
            sweep(self.folder)
        return (code if code >= 0 else 128 - code), getattr(p, "why", "")

    def fetches(self, x, paths):
        """Files of the session's own copy, packed behind the lock: a link in it leads nowhere else."""
        src = self.folder + "/src"
        gone = [p for p in paths if not os.path.lexists(os.path.join(src, p))]
        if gone:
            raise Bad(f"{', '.join(gone)} is not there")
        packed = self.folder + "/tmp/standards-get.tgz"
        done = subprocess.run(locked(["/usr/bin/tar", "-czf", packed, "--no-xattrs", "--", *paths], rules([self.folder])), cwd=src, env={**app_env(self.folder, 0, []), "COPYFILE_DISABLE": "1"}, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if done.returncode or os.path.islink(packed):
            raise Bad("it could not be packed: " + done.stderr.strip()[-600:])
        if os.path.getsize(packed) > MOST:
            raise Bad(f"it is {os.path.getsize(packed) // 1_000_000} MB packed, and 88 MB are the most")
        self.bridge.home.call("PUT", self.at(f"/files?n={x['n']}"), packed, timeout=300)
        os.remove(packed)
        return ""

    def owns(self, p):
        """A port of localhost belongs to one session at a time."""
        with self.bridge.hand:
            for other in self.bridge.sessions.values():
                if p in other.ports and (other is not self or p in self.servers or p in self.listens):
                    raise Bad(f"port {p} is in use on the Mac, by {'this checkout: stop it first' if other is self else 'a session of ' + other.repo}. Take another port")
            if p not in self.ports and answers(p):
                raise Bad(f"port {p} is in use on the Mac, by something of its owner's. Take another port")

    def up(self, p):
        """Waits until a server of this session answers."""
        began = time.time()
        while time.time() - began < UP:
            if p not in self.servers and time.time() - began > 5:
                raise Bad(f"the server for port {p} has ended, or none was started")
            if p in self.servers and answers(p):
                return f"http://localhost:{p} answers"
            time.sleep(0.25)
        raise Bad(f"nothing answers at localhost:{p} after {UP} seconds. It still runs: `follow` shows what it says")

    def shares(self, x, word, p):
        """show: a port of the session's computer, here. open: one of a server here, there."""
        before = self.tunnels.get((word, p)) if x.get("pipe") else None
        if before:  # (a checkout has one at a time: whoever had it was killed, and could not say so)
            self.stop(before.n)
            until = time.time() + 10
            while (word, p) in self.tunnels and time.time() < until:
                time.sleep(0.1)
        if word == "open":
            if p not in self.servers:
                raise Bad(f"this session has no server at port {p} on the Mac")
        else:
            self.owns(p)
            self.listen(p)
        with self.hand:
            self.ports[p] = "show" if word == "show" else "open"
            tunnel = None
            if x.get("pipe"):
                tunnel = self.tunnels[word, p] = Tunnel(self, p, x["n"])
            elif not self.pipe:  # (a command from before tunnels had their own)
                self.pipe = Pipe(self)
            pipe = tunnel.pipe if tunnel else self.pipe
        pipe.said = time.time()
        with self.hand:  # (it may have been told to stop before it began)
            stop = self.running[x["n"]] = threading.Event()
            if x["n"] in self.stopped:
                stop.set()
        try:
            self.says(x, f"localhost:{p}{' pipe' if tunnel else ''}\n")
            while not stop.wait(1) and not self.ended and time.time() - pipe.said < QUIET:  # (whoever holds the other end says so every 20 s)
                pass
        finally:
            self.running.pop(x["n"], None)
            if tunnel:
                tunnel.ends()
            if word == "show":
                self.deaf(p)
                self.ports.pop(p, None)
            if tunnel:
                self.tunnels.pop((word, p), None)
        return (0, "") if stop.is_set() else (1, "nobody was at the other end any more")

    def listen(self, p):
        def door(s):
            while True:
                try:
                    c, _ = s.accept()
                except OSError:
                    return
                pipe = self.tunnels["show", p].pipe if ("show", p) in self.tunnels else self.pipe
                if pipe:
                    threading.Thread(target=pipe.dials, args=(c, p), daemon=True).start()
                else:
                    c.close()
        made = []
        for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            try:
                s = socket.socket(family)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((host, p))
                s.listen(64)
                made.append(s)
                threading.Thread(target=door, args=(s,), daemon=True).start()
            except OSError:
                continue
        if not made:
            raise Bad(f"port {p} cannot be had on the Mac")
        self.listens[p] = made

    def deaf(self, p):
        for s in self.listens.pop(p, []):
            hangs_up(s)

    def stop(self, n):
        with self.hand:
            p = self.running.get(n)
            self.stopped.add(n)
        if isinstance(p, threading.Event):
            p.set()
        elif p:
            p.over = True
            end(p)
        for q in list(self.servers.values()):  # (one that waits for the signal to come back)
            if getattr(q, "off", False) and getattr(q, "n", None) == n:
                q.over = True

    def weighs(self):
        return weighs(self.folder, self.git, self.app, *([phone(self.udid)] if self.udid else []), *scratch("standards-" + self.id[:8]))

    def finish(self):
        """All of it goes: whatever runs, the iPhone, the folder."""
        self.ended = True
        for n in list(self.running):
            self.stop(n)
        for p in list(self.listens):
            self.deaf(p)
        with self.fingers:
            if self.udid:
                sim("shutdown", self.udid, check=False)
                sim("delete", self.udid, check=False)
                self.udid, self.on = "", False
                self.bridge.phones.pop(self.id, None)
                write("phones.json", self.bridge.phones)
        sweep(self.folder)
        for f in (self.folder, self.git, self.app, *scratch("standards-" + self.id[:8])):
            remove(f)

    # -- the iPhone

    def turn_on(self):
        # (macOS may have turned it off meanwhile, or the owner did: what is remembered of it is asked for again.)
        if self.on and any(d["udid"] == self.udid and d["state"] != "Shutdown" for all_ in json.loads(sim("list", "-j", "devices"))["devices"].values() for d in all_):
            self.used = time.time()
            return ""
        text = ""
        if not self.udid:
            kind, ios = newest()
            base = read("base.json", {}) or {}
            name = "standards " + self.id[:8]
            # A new iPhone has much to do when it is first turned on. One that has done it is kept, and copied.
            if base.get("is") == [kind["identifier"], ios["identifier"]] and base["udid"] in sim("list", "-j", "devices"):
                self.udid = sim("clone", base["udid"], name).strip()
            else:
                self.udid = sim("create", name, kind["identifier"], ios["identifier"]).strip()
            self.bridge.phones[self.id] = self.udid
            write("phones.json", self.bridge.phones)
            text = f"{kind['name']}, {ios['name']}\n"
        self.bridge.busy()
        sim("bootstatus", self.udid, "-b", limit=600)
        about = [d for all_ in json.loads(sim("list", "-j", "devices"))["devices"].values() for d in all_ if d["udid"] == self.udid]
        self.name = next((t["name"] for t in json.loads(sim("list", "-j", "devicetypes"))["devicetypes"] if about and t["identifier"] == about[0].get("deviceTypeIdentifier")), "iPhone")
        self.on, self.used, self.since, self.shows = True, time.time(), time.time(), "its Home Screen"
        self.bridge.tells()
        self.wakes()
        return text

    def wakes(self):
        """Until it says what is on its screen, whether it does. One that is still starting is waited for and left alone:
        a busy Mac takes minutes, and one that is stopped in the middle hangs the next time. One that is on and says
        nothing never will until it is started again, however long one waits."""
        until, blind, again = time.time() + 660, 0.0, 0
        while time.time() < until:
            sees = self.sees()
            if sees:
                return True
            blind = (blind or time.time()) if sees is None else 0.0
            if blind and time.time() - blind >= 40:
                if again == 2:
                    return False
                again, blind = again + 1, 0.0
                log(f"  {self.name} does not say what is on its screen: it is started again")
                sim("shutdown", self.udid, check=False)
                sim("bootstatus", self.udid, "-b", limit=600)
            time.sleep(2)
        return False

    def turn_off(self):
        with self.fingers:
            if self.udid and self.on:
                sim("shutdown", self.udid, check=False)
            self.on, self.shows = False, ""
        self.bridge.tells()

    def sees(self):
        """Whether it says what is on its screen; None where it is on and has nothing to say. (That there is a screen is
        known sooner than what is on it.)"""
        try:
            for ask in ("displays", "describe-ui"):
                done = subprocess.run([axe(), ask, "--udid", self.udid], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                if done.returncode:
                    return None if BLIND in done.stderr.lower() else False
            return True
        except subprocess.TimeoutExpired:
            return False

    def finger(self, *args):
        for _ in range(4):
            try:
                done = subprocess.run([axe(), args[0], *args[1:], "--udid", self.udid] if "--" not in args else [axe(), args[0], "--udid", self.udid, *args[1:]], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            except subprocess.TimeoutExpired:
                continue
            if done.returncode == 0 or not re.search("timed out|still starting|expired|" + BLIND, done.stderr.lower()):
                return done.returncode, done.stdout if done.returncode == 0 else (done.stderr or done.stdout)
            time.sleep(2)
        return 1, SAYS_NOTHING

    def screen(self):
        """What is on the screen: every thing with a name, and the address Safari shows, if it is open."""
        code, said = self.finger("describe-ui")
        if code:
            raise (Blind if said == SAYS_NOTHING else Bad)(said.strip()[-600:])
        seen, address = [], ""

        def look(n):
            nonlocal address
            label, value, id_ = (str(n.get(k) or "").replace("\u200e", "").strip() for k in ("AXLabel", "AXValue", "AXUniqueId"))
            if id_ == "TabBarItemTitle":
                address = value or label
            f = n.get("frame") or {}
            if (label or value) and f.get("width") and f.get("height"):
                seen.append((n.get("type") or "Thing", label, value, "" if "?" in id_ or len(id_) > 60 else id_, *(round(f.get(k, 0)) for k in ("x", "y", "width", "height"))))
            for c in n.get("children") or []:
                look(c)
        found = json.loads(said)
        for n in found if isinstance(found, list) else [found]:
            look(n)
        return seen, address

    def pages(self, seen, until=""):
        """What a web page shows, in Safari or in an app: that is another process's, and the tree of what is on the
        screen stops there. Asked what is at a point, the Simulator does say it, so the screen is felt over: a few
        points and two columns first, and only where they meet something new the rest. `until` ends it once that name
        was found."""
        width, height = next(((c[6], c[7]) for c in seen if c[0] == "Application"), (402, 874))
        there = [c for c in seen if c[0] != "Application" and c[6] * c[7] < width * height / 2]
        found, felt, sheet, met = [], set(), {}, {}
        p = subprocess.Popen([axe(), "serve", "--udid", self.udid], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        late = threading.Timer(40, p.kill)
        late.start()

        def answers_at(x, y):
            p.stdin.write(f"describe-ui --minimal-keys --point {x},{y}\n")
            p.stdin.flush()
            said = p.stdout.readline()
            if not said:
                raise OSError("it ended")
            n = (json.loads(said).get("data") or {}).get("result") or {}
            label, value = (str(n.get(k) or "").strip() for k in ("AXLabel", "AXValue"))
            f = n.get("frame") or {}
            if not (label or value) or not f.get("width") or not f.get("height"):
                return None
            return (n.get("type") or "Thing", label, value, "", *(round(f.get(k, 0)) for k in ("x", "y", "width", "height")))

        def feel(x, y):
            x, y = round(x), round(y)
            # (over something large, a field that fills the page, there may be something that floats: that is felt over too)
            known = there + [c for c in found if c[6] < 120 or c[7] < 90]
            if not (0 < x < width and 50 < y < height) or (x // 8, y // 8) in felt or any(c[4] <= x <= c[4] + c[6] and c[5] <= y <= c[5] + c[7] for c in known):
                return
            felt.add((x // 8, y // 8))
            one = answers_at(x, y)
            if not one:
                return
            if not (one[4] - 3 <= x <= one[4] + one[6] + 3 and one[5] - 3 <= y <= one[5] + one[7] + 3):
                sheet.setdefault(one, []).append((x, y))
                return
            met.setdefault(one, []).append((x, y))
            if one not in found and one not in seen and one[6] * one[7] < width * height / 2:
                found.append(one)

        def enough():
            return until and any(until in c[1:3] for c in found)

        def placed():
            """What stands on a sheet of iOS' own (Share, a question) says its place on that sheet. Each point that met
            something says a little of where the sheet is, and all of them together say it well."""
            off = []
            for k in (0, 1):  # (each point allows some places. The one most of them allow it is: near an edge a point may meet the thing beside it)
                may = [(p[k] - c[4 + k] - c[6 + k], p[k] - c[4 + k]) for c, ps in sheet.items() for p in ps + met.get(c, [])]
                votes = {at: sum(low <= at <= high for low, high in may) for at in range(min(m[0] for m in may), max(m[1] for m in may) + 1)}
                best = [at for at, n in votes.items() if n == max(votes.values())]
                off.append(best[len(best) // 2])
            return [(*c[:4], c[4] + off[0], c[5] + off[1], *c[6:]) for c in sheet]
        try:
            p.stdout.readline()
            for x, y in ((.5, .2), (.15, .15), (.5, .45), (.85, .3), (.2, .6), (.5, .75)):
                feel(width * x, height * y)
            for y in range(64, int(height), 24):  # (a short page is a heading at the top, which all of these miss)
                for x in (.15, .5):
                    if not found and not sheet:
                        feel(width * x, y)
            if found or sheet:
                for y in range(64, int(height), 24):
                    for x in (.08, .3, .5, .7, .92):
                        if not enough():
                            feel(width * x, y)
                for c in found:  # (it grows while it is read: what is beside each that was met)
                    x, y, w, h = c[4:]
                    for px, py in ((x + w + 10, y + h / 2), (x - 10, y + h / 2), (x + w + 30, y + h / 2), (x - 30, y + h / 2), (x + w / 2, y + h + 10), (x + w / 2, y - 10)):
                        if not enough():
                            feel(px, py)
            # A bar with a few buttons answers each of its points with the nearest of them, so one that was met beside itself
            # may say its place rightly. Each is asked for in the middle of it: where all of them are there, they are.
            if sheet and all(answers_at(c[4] + c[6] // 2, c[5] + c[7] // 2) == c for c in sheet):
                found += [c for c in sheet if c not in found]
                sheet.clear()
        except (OSError, ValueError):
            pass
        finally:
            late.cancel()
            p.kill()
            p.communicate()  # (which closes both ends, and lets a broken one be)
        return sorted([c for c in found if c not in sheet] + (placed() if sheet else []), key=lambda c: (c[5] // 12, c[4]))

    def taps(self, url):
        """The whole of what a session does with one: it is turned on, opens a page, finds what is on it and taps it.
        The seconds until it was on."""
        began = time.time()
        self.turn_on()
        took = time.time() - began
        self.opens(url)
        began = time.time()
        while not any(c[1] == "Tap me" for c in self.all()):
            if time.time() - began > 120:
                raise Bad("a page was opened, and Safari did not show it within two minutes")
            time.sleep(1)
        for _ in range(4):  # (Safari's own first tips take the first tap)
            self.touch("tap", ["Tap me"])
            time.sleep(1)
            if any("It works" in c[1] for c in self.all()):
                return took
        raise Bad("the page was opened, and a tap did nothing")

    def looks_away(self):
        """Safari can be led to a device in the owner's home by a page, and what stands there is not a session's to
        see: before a picture, and after it, the address it shows is looked at."""
        seen, address = self.screen()
        host = re.sub(r":\d+$", "", address.split("/")[0].strip("[] ").lower())
        if host and host != "localhost" and not host.startswith("127.") and (re.fullmatch(r"[\d.]+|[0-9a-f:]*:[0-9a-f:]*", host) or re.search(r"\.(local|lan|home|internal|arpa|localdomain)$", host) or "." not in host and " " not in host):
            sim("terminate", self.udid, "com.apple.mobilesafari", check=False)
            self.shows = "its Home Screen"
            raise Bad(f"Safari was at {host}, a device in the home of the Mac's owner. That is closed, and there is no picture of it")
        return seen

    def all(self):
        seen = self.looks_away()
        found = self.pages(seen)
        self.looks_away()  # (it may have gone somewhere else meanwhile)
        return seen + found

    def phone(self, x, word, rest):
        if word == "signal":
            return self.signal(rest[0])
        text = self.turn_on()
        try:
            if word == "on":
                self.says(x, (text or "") + f"{self.name} is on\n")
            elif word == "open":
                return self.to_home(rest[0]) if rest[1:] == [HOMED] else self.opens(rest[0])
            elif word in ("day", "night"):
                sim("ui", self.udid, "appearance", "light" if word == "day" else "dark")
            elif word == "text":
                sim("ui", self.udid, "content_size", rest[0])
            elif word == "motion":
                sim("spawn", self.udid, "defaults", "write", "com.apple.Accessibility", "ReduceMotionEnabled", "-bool", "true" if rest[0] == "less" else "false")
                sim("spawn", self.udid, "notifyutil", "-p", "com.apple.accessibility.reduce.motion.status", check=False)
            elif word == "picture":
                with tempfile.TemporaryDirectory(dir=AT) as d:
                    self.looks_away()
                    sim("io", self.udid, "screenshot", "--type=png", d + "/it.png")
                    self.looks_away()
                    self.gives(x, rest[0], d + "/it.png")
            elif word == "record":
                with tempfile.TemporaryDirectory(dir=AT) as d:
                    self.looks_away()
                    p = subprocess.Popen(["/usr/bin/xcrun", "simctl", "io", self.udid, "recordVideo", "--codec=h264", "--force", d + "/it.mp4"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    stop = self.running[x["n"]] = threading.Event()
                    # (it goes on while the next commands tap and type: that is what one wants to see)
                    self.fingers.release()
                    try:
                        stop.wait(float(rest[1]) if len(rest) > 1 else 10)
                    finally:
                        self.fingers.acquire()
                        self.running.pop(x["n"], None)
                        p.send_signal(signal.SIGINT)
                        try:
                            p.wait(60)
                        except subprocess.TimeoutExpired:
                            p.kill()
                    self.looks_away()
                    if not os.path.exists(d + "/it.mp4"):
                        raise Bad("the Simulator recorded nothing")
                    self.gives(x, rest[0], d + "/it.mp4")
            elif word == "screen":
                self.says(x, "".join(f"{kind} {quote(label, ensure_ascii=False)}" + (f" = {quote(value, ensure_ascii=False)}" if value and value != label else "") + (f"  #{id_}" if id_ else "") + f"  at {a + w // 2},{b + h // 2} ({w}x{h})\n"
                                     for kind, label, value, id_, a, b, w, h in self.all()))
            else:
                self.touch(word, rest)
        finally:
            self.used = time.time()
        return ""

    def touch(self, word, rest):
        if word == "swipe" and len(rest) == 1:
            w, h = next(((c[6], c[7]) for c in self.screen()[0] if c[0] == "Application"), (402, 874))
            across, down = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[rest[0]]
            rest = [str(round(v)) for v in (w / 2 - across * w * .3, h / 2 - down * h * .25, w / 2 + across * w * .3, h / 2 + down * h * .25)]
        ask = {"home": lambda: ["button", "home"], "type": lambda: ["type", "--", rest[0]],
               "tap": lambda: ["tap", "-x", rest[0], "-y", rest[1]] if len(rest) == 2 else ["tap", "--id=" + rest[0][1:]] if rest[0].startswith("#") else ["tap", "--label=" + rest[0]],
               "swipe": lambda: ["swipe", "--start-x", rest[0], "--start-y", rest[1], "--end-x", rest[2], "--end-y", rest[3]]}[word]()
        began = time.time()
        while True:
            code, said = self.finger(*ask)
            if code == 0:
                break
            if word == "tap" and len(rest) == 1 and not rest[0].startswith("#"):
                it = next((c for c in self.pages(self.screen()[0], rest[0]) if rest[0] in c[1:3]), None)
                if it and self.finger("tap", "-x", str(it[4] + it[6] // 2), "-y", str(it[5] + it[7] // 2))[0] == 0:
                    break
            if word == "tap" and len(rest) == 1 and time.time() - began < 10:  # (what is only just coming is waited for)
                time.sleep(0.4)
                continue
            names = list(dict.fromkeys(c[1] or c[2] for c in self.all()))[:40] if word == "tap" else []
            why = f"nothing on the screen is called {quote(rest[0], ensure_ascii=False)}" if "No accessibility element matched" in said else said.strip()[-400:]
            raise Bad(why + (". On the screen: " + ", ".join(quote(n[:60], ensure_ascii=False) for n in names) if names else ""))
        if word == "home":
            self.shows = "its Home Screen"

    def presses(self, *names, wait=20):
        """Taps the first of these that is on the screen, by its name or its identifier; which one it was."""
        began, tried = time.time(), ""
        while True:
            seen = self.screen()[0]
            for felt in (False, True):  # (what is Safari's own is known at once; a sheet of iOS' has to be felt for)
                all_ = self.pages(seen) if felt else seen
                for name in names:
                    it = next((c for c in all_ if name in c[1:4]), None)
                    if not it or tried:
                        continue
                    if self.finger("tap", "-x", str(it[4] + it[6] // 2), "-y", str(it[5] + it[7] // 2))[0] == 0:
                        time.sleep(1)
                        return name
                    tried = name  # (no second one before the screen was looked at again)
            if tried and not any(tried in c[1:4] for c in self.all()):  # (told as one that failed, and it is gone: it was pressed)
                return tried
            tried = ""
            if time.time() - began > wait:
                raise Bad(f"{names[0]} is not on the screen. On it: " + ", ".join(quote(n[:60], ensure_ascii=False) for n in dict.fromkeys(c[1] or c[2] for c in self.all()))[:1500])
            time.sleep(0.5)

    def to_home(self, url):
        """A page as an app of the Home Screen, as somebody puts it there: Share, Add to Home Screen, Add. Then it is
        opened from there."""
        self.opens(url)
        for _ in range(40):  # (while a page loads, Safari's menu is another one, and becomes this one under the finger)
            time.sleep(2)
            seen = {n for c in self.screen()[0] for n in (c[1], c[3])}
            if "StopButton" not in seen and seen & {"ReloadButton", "MoreMenuButton", "Done"}:
                break

        def asked():  # (what iOS would call it, once it asks for that)
            seen = self.all()  # (a page can have a field, too)
            return next((c[2] or c[1] for c in seen if c[0] == "TextField" and c[1] != "Address" and (c[2] or c[1])), "") if any(c[1] == "Add" for c in seen) else ""

        # A page that begins with its keyboard hides Safari's menu, and a slow one brings the keyboard back after it was
        # put away, also over the menu: then it is begun again.
        name, last = "", None
        for _ in range(4):
            try:
                for _ in range(4):
                    if self.presses("MoreMenuButton", "Done") == "MoreMenuButton":
                        break
                else:
                    raise Bad("its keyboard comes back each time it is put away, over Safari's menu")
                for _ in range(4):
                    if self.presses("Add to Home Screen", "Share", "View More") == "Add to Home Screen":
                        break
                else:
                    raise Bad("Safari does not offer to add this page to the Home Screen")
                break
            except Bad as e:  # (a press that opened something may be told as one that failed)
                name, last = asked(), e
                if name:
                    break
        else:
            raise last
        for _ in range(10):  # (it comes up)
            name = name or asked()
            if name:
                break
            time.sleep(1)
        for _ in range(5):  # (a tap beside it changes nothing: what is on the screen says whether it was one)
            self.presses("Add")
            time.sleep(2)  # (iOS goes to the page of the Home Screen it stands on)
            if not asked():
                break
        else:
            raise Bad("iOS asks what to call it, and its Add does not take")
        if name:
            try:
                self.presses(name, wait=6)
            except Bad:  # (or it does not)
                self.touch("home", [])
                for n in range(5):
                    self.touch("swipe", ["left"])
                    time.sleep(1)
                    if any(name in c[1:3] for c in self.screen()[0]):
                        break
                self.presses(name, wait=2)
            for _ in range(20):  # (it is white until its page has come)
                time.sleep(1)
                seen = self.all()
                names = {c[1] for c in seen if c[1]}  # (iOS calls such an app "Web", whatever its name)
                elsewhere = any(c[3] == "MoreMenuButton" for c in seen) or "Dock" in names and "Web" not in names
                if not elsewhere and len(names - {name, "Web"}) > 1:
                    break
            if elsewhere:
                raise Bad(f"{name} is on the Home Screen, and did not open from there. Tap it: iphone tap {quote(name, ensure_ascii=False)}")
        self.shows = f"{name or url}, from its Home Screen"[:200]
        self.bridge.tells()
        return f"{name} is on the Home Screen, and open from there" if name else "it is on the Home Screen; its name could not be read, so it is not open"

    def opens(self, url):
        if scheme(url):
            mine = self.about().get("schemes", []) if os.path.isdir(self.app) else []
            if scheme(url) not in mine:
                raise Bad(f"{scheme(url)}:// is no link into this session's app" + (f": it has {', '.join(m + '://' for m in mine)}" if mine else ", which was not opened yet"))
            self.proved()
        began = time.time()
        while True:
            try:
                sim("openurl", self.udid, url)
                break
            except Bad as e:  # (one that was only just turned on, on a Mac that is busy, may not have it yet)
                if "imed out" not in str(e) or time.time() - began > 180:
                    raise
                time.sleep(2)
        self.shows = url[:200]
        self.bridge.tells()
        at = re.match(r"https?://(?:localhost|127\.0\.0\.1):(\d+)", url, re.I)
        n = self.died.get(int(at[1])) if at else None
        return f"the server for port {at[1]} has ended. `standards machine follow mymac {n}` shows what it said last" if n and not answers(int(at[1])) else ""

    def signal(self, how):
        """No signal: a phone that is a program has no switch for it. What it would talk to is gone instead, and an
        app that is opened now reaches nothing."""
        self.signals = how == "on"
        with self.hand:
            for p, n in list(self.servers.items()):
                if how == "off":
                    n.off = True
                    end(n)
            for p in [p for p, how_ in self.ports.items() if how_ == "show"]:
                if how == "off":
                    self.deaf(p)
                elif p not in self.listens:
                    self.listen(p)
        if how == "on":
            began = time.time()
            while time.time() - began < 60 and any(getattr(q, "off", False) or not answers(p) for p, q in list(self.servers.items())):
                time.sleep(0.2)
        return ""

    # -- an iPhone app

    def about(self):
        """What stands in the app that was built, and is locked in."""
        with open(os.path.join(self.app, "App.app/Info.plist"), "rb") as f:
            info = plistlib.load(f)
        name = info["CFBundleIdentifier"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,150}", name) or name.startswith("com.apple."):
            raise Bad("the app has no proper bundle identifier")
        links = [s for t in info.get("CFBundleURLTypes", []) if isinstance(t, dict) for s in t.get("CFBundleURLSchemes", []) if isinstance(s, str)]
        return {"id": name, "schemes": [s.lower() for s in links], "runs": info.get("CFBundleExecutable", "App")}

    def proved(self):
        """An app is opened only once every way out of its lock was tried on this Xcode, since the bridge started."""
        if not self.bridge.apps_on():
            raise Bad("iPhone apps are off on this Mac. Its owner turns them on there: ~/.standards-mac/mac iphone-apps on")
        if self.bridge.app_holds is None:
            self.bridge.tries_app(self.udid)
        if not self.bridge.app_holds:
            raise Bad("the lock around iPhone apps does not hold on this Mac, so none is opened. Web apps still work")

    def apps(self, x, word, rest):
        if not self.bridge.apps_on():
            raise Bad("iPhone apps are off on this Mac. Its owner turns them on there: ~/.standards-mac/mac iphone-apps on")
        if word == "build":
            return self.builds(x, "build")
        if word != "tests" and not os.path.isdir(self.app):
            raise Bad("no app was built here yet: iphone app build")
        self.turn_on()
        self.proved()
        try:
            if word == "tests":
                return self.tests(x, rest)
            is_ = self.about()
            if word == "open":
                step = next((r for r in rest if not r.startswith("--")), "")
                self.puts_in()
                # (Xcode 27.2 wants the file as the Mac names it, one before it as the iPhone does, and says of the other
                # only that there is no such process.)
                for out in (self.prints(), f"/data/tmp/{os.path.basename(self.prints())}"):
                    try:
                        sim("launch", "--terminate-running-process", f"--stdout={out}", f"--stderr={out}", self.udid, is_["id"], *(["-demo", step] if step else []), *(["-still"] if "--still" in rest else []))
                        break
                    except Bad as e:
                        if out != self.prints() or "No such process" not in str(e):
                            raise
                self.shows = is_["id"] + (f", at {step}" if step else "")
                time.sleep(1.5)
                if is_["id"] not in sim("spawn", self.udid, "launchctl", "list"):
                    self.says(x, self.printed() + self.crash(is_["runs"]))
                    raise Bad("the app ended right after it was opened")
            elif word == "close":
                sim("terminate", self.udid, is_["id"], check=False)
            elif word == "log":
                self.says(x, self.printed() + sim("spawn", self.udid, "log", "show", "--last", "10m", "--style", "compact", "--predicate", f'process == "{is_["runs"]}" AND NOT subsystem BEGINSWITH "com.apple."', check=False))
            elif word == "crashes":
                self.says(x, self.crash(is_["runs"]) or "It has not crashed.\n")
            elif word == "notice":
                with tempfile.TemporaryDirectory(dir=AT) as d:
                    with open(d + "/it.apns", "w") as f:
                        json.dump({"aps": {"alert": {"title": rest[0], "body": rest[1]}, "sound": "default", "mutable-content": 1}, **({"url": rest[2], "link": rest[2]} if len(rest) > 2 else {})}, f)
                    try:
                        sim("push", self.udid, is_["id"], d + "/it.apns")
                    except Bad as e:
                        raise Bad("the app may not send notifications here yet: open it, have it ask, and tap Allow") if "not authorized" in str(e) else e
        finally:
            self.used = time.time()
        return ""

    def prints(self):
        """The file on the Mac that has what the app printed."""
        return os.path.join(HOME, "Library/Developer/CoreSimulator/Devices", self.udid, f"data/tmp/standards-{self.id[:8]}.txt")

    def printed(self):
        try:
            with open(self.prints(), errors="replace") as f:
                return f.read()[-20_000:]
        except OSError:
            return ""

    def crash(self, name):
        """What macOS wrote down of the app's last crash, and of no other program."""
        at, best = os.path.join(HOME, "Library/Logs/DiagnosticReports"), ("", 0.0)
        for n in os.listdir(at) if os.path.isdir(at) else []:
            if n.startswith(name + "-") and n.endswith(".ips"):
                try:
                    with open(os.path.join(at, n), errors="replace") as f:
                        text = f.read(2_000_000)
                    if self.udid in text and os.path.getmtime(os.path.join(at, n)) > max(best[1], self.since):
                        best = (text, os.path.getmtime(os.path.join(at, n)))
                except OSError:
                    continue
        if not best[0]:
            return ""
        try:
            it = json.loads(best[0].split("\n", 1)[1])
            thread = next((t for t in it["threads"] if t.get("triggered")), it["threads"][0])
            images = [i.get("name", "?") for i in it["usedImages"]]
            lines = [f"  {images[f['imageIndex']]}  {f.get('symbol', '?')}" + (f"  {f['sourceFile']}:{f.get('sourceLine')}" if f.get("sourceFile") else "") for f in thread["frames"][:25]]
            why = " ".join(str(v) for v in (it.get("exception", {}).get("type"), it.get("termination", {}).get("indicator"), *sum((v for v in it.get("asi", {}).values()), [])) if v)
            return f"It crashed at {it.get('captureTime', '?')}: {why}\n" + "\n".join(lines) + "\n"
        except (ValueError, KeyError, IndexError, TypeError):
            return best[0][:6000]

    def puts_in(self):
        """The app on the iPhone, with the lock's rules for this one."""
        with open(os.path.join(self.app, "App.app/lock.bin"), "rb") as f:
            had = f.read()
        now = compiled(app_rules(self.udid, self.signals))
        if had != now:
            lock_bundle(self.app + "/App.app", now)
        sim("install", self.udid, self.app + "/App.app")

    def builds(self, x, how):
        """The one way an app is built: Debug, for the Simulator, and all of it locked in, since what builds an app is
        code of the app's too (its packages, macros and scripts)."""
        project = self.folder + "/src/.standards/xcode/App.xcodeproj"
        if not os.path.isdir(project):
            raise Bad("this checkout has no iPhone app, or an older `standards` sent it")
        for d in ("built", "packages", "modules"):
            os.makedirs(os.path.join(self.folder, d), exist_ok=True)
        products = self.folder + "/built/Build/Products"
        remove(products)
        door = self.bridge.github
        env = {**app_env(self.folder, door.port, []), "DEVELOPER_DIR": developer(), "CFFIXED_USER_HOME": self.folder + "/home", "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("USER", ""),
               "SWIFTPM_MODULECACHE_OVERRIDE": self.folder + "/modules", "CLANG_MODULE_CACHE_PATH": self.folder + "/modules", "DIRHELPER_USER_DIR_SUFFIX": "standards-" + self.id[:8]}
        notes = scratch("standards-" + self.id[:8])
        for d in notes:
            os.makedirs(d, exist_ok=True)
        cmd = ["/usr/bin/xcodebuild", "-quiet", "-project", project, "-scheme", "App", "-configuration", "Debug", "-destination", "generic/platform=iOS Simulator", "-derivedDataPath", self.folder + "/built",
               "-clonedSourcePackagesDirPath", self.folder + "/packages", "-scmProvider", "system", "-skipPackagePluginValidation", "-skipMacroValidation", "-IDEBuildingContinueBuildingAfterErrors=YES",
               "-IDEPackageSupportDisableManifestSandbox=1", "-IDEPackageSupportDisablePluginExecutionSandbox=1", "COMPILER_INDEX_STORE_ENABLE=NO", "CODE_SIGN_IDENTITY=-", "CODE_SIGNING_REQUIRED=NO",
               "AD_HOC_CODE_SIGNING_ALLOWED=YES", "ENABLE_USER_SCRIPT_SANDBOXING=NO", "ENABLE_DEBUG_DYLIB=NO", "ARCHS=" + os.uname().machine, "OTHER_SWIFT_FLAGS=$(inherited) -disable-sandbox",
               "OTHER_LDFLAGS=$(inherited) -Xlinker -headerpad -Xlinker 0x1000", how]
        p = subprocess.Popen(locked(cmd, build_rules(self.folder, door.port, notes)), cwd=self.folder + "/src", env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        self.running[x["n"]] = p
        self.bridge.busy()
        at, src = 0, os.path.realpath(self.folder + "/src") + "/"
        try:
            for line in p.stdout:
                line = line.decode("utf-8", "replace")
                if re.search(r"SimServiceContext|SimDiskImageManager|simdiskimaged|CoreSimulator|\[MT\]|^\s*$|Requested but did not find extension|DVTDeviceOperation|IDERunDestination", line):
                    continue  # (that it has no Simulator is what the lock is for)
                for a, b in ((".standards/xcode/Kit/Sources/Core/", "ios/Core/"), (".standards/xcode/Kit/Tests/CoreTests/", "ios/Tests/Core/"), (".standards/xcode/Kit/Sources/Standards/", "standards/")):
                    line = line.replace(src + a, b).replace("/private" + src + a, b)
                at = self.says(x, line.replace(src, ""), at)
            code = p.wait()
        finally:
            p.stdout.close()
            self.running.pop(x["n"], None)
            sweep(self.folder)
        if code:
            return (code if code > 0 else 128 - code), "the app does not build"
        made = products + "/Debug-iphonesimulator"
        if os.path.islink(products) or not os.path.isdir(made + "/App.app") or not os.path.realpath(made).startswith(os.path.realpath(self.folder) + "/"):
            raise Bad("the build made no app")
        # Out of the reach of the app's own code, and only then locked in.
        remove(self.app)
        os.makedirs(self.app)
        lock_made()
        for n in os.listdir(made):
            if n == "App.app" or how == "build-for-testing" and n.endswith("-Runner.app"):
                must("/usr/bin/ditto", "--norsrc", "--noextattr", os.path.join(made, n), os.path.join(self.app, n))
                lock_bundle(os.path.join(self.app, n), b"none")  # (which iPhone it is for, and so its rules, comes when it is put on one)
        return 0, ""

    def tests(self, x, only):
        """The app's tests on its iPhone. What they are run with is written here, and nothing of it by the build."""
        code, says = self.builds(x, "build-for-testing")
        if code:
            return code, says
        now, is_ = compiled(app_rules(self.udid, self.signals)), self.about()
        for n in os.listdir(self.app):
            lock_bundle(os.path.join(self.app, n), now)
        lib = "__PLATFORMS__/iPhoneSimulator.platform/Developer"
        env = {"DYLD_FRAMEWORK_PATH": f"__TESTROOT__:{lib}/Library/Frameworks", "DYLD_LIBRARY_PATH": f"__TESTROOT__:{lib}/usr/lib"}
        targets = []
        if os.path.isdir(self.app + "/App.app/PlugIns/AppTests.xctest"):
            targets.append({"BlueprintName": "AppTests", "ProductModuleName": "AppTests", "TestBundlePath": "__TESTHOST__/PlugIns/AppTests.xctest", "TestHostPath": "__TESTROOT__/App.app", "TestHostBundleIdentifier": is_["id"], "IsAppHostedTestBundle": True,
                            "TestingEnvironmentVariables": {**env, "DYLD_INSERT_LIBRARIES": f"{lib}/usr/lib/libXCTestBundleInject.dylib", "XCInjectBundleInto": "unused"}})
        if os.path.isdir(self.app + "/ScreenTests-Runner.app"):
            with open(self.app + "/ScreenTests-Runner.app/Info.plist", "rb") as f:
                runner = plistlib.load(f)["CFBundleIdentifier"]
            targets.append({"BlueprintName": "ScreenTests", "ProductModuleName": "ScreenTests", "TestBundlePath": "__TESTHOST__/PlugIns/ScreenTests.xctest", "TestHostPath": "__TESTROOT__/ScreenTests-Runner.app", "TestHostBundleIdentifier": runner,
                            "UITargetAppPath": "__TESTROOT__/App.app", "UITargetAppBundleIdentifier": is_["id"], "IsUITestBundle": True, "IsXCTRunnerHostedTestBundle": True, "TestingEnvironmentVariables": env, "SystemAttachmentLifetime": "deleteOnSuccess"})
        targets = [t for t in targets if not only or any(o.split("/")[0] == t["BlueprintName"] for o in only)]
        if not targets:
            raise Bad("this app has no such tests")
        for t in targets:
            t.update(ToolchainsSettingValue=[], CommandLineArguments=[], EnvironmentVariables={}, UserAttachmentLifetime="deleteOnSuccess", TestTimeoutsEnabled=False)
            t["DependentProductPaths"] = [t["TestHostPath"], *([t["UITargetAppPath"]] if "UITargetAppPath" in t else [])]
        with open(self.app + "/run.xctestrun", "wb") as f:
            plistlib.dump({"__xctestrun_metadata__": {"FormatVersion": 2, "ContainerInfo": {"ContainerName": "App", "SchemeName": "App"}}, "TestConfigurations": [{"Name": "All", "TestTargets": targets}], "TestPlan": {"Name": "App", "IsDefault": True}}, f)
        remove(self.app + "/results")
        p = subprocess.Popen(["/usr/bin/xcodebuild", "test-without-building", "-xctestrun", self.app + "/run.xctestrun", "-destination", f"platform=iOS Simulator,id={self.udid}", "-derivedDataPath", self.app + "/results",
                              *("-only-testing:" + o for o in only)], cwd=self.app, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        self.running[x["n"]] = p
        at = 0
        try:
            for line in p.stdout:
                line = line.decode("utf-8", "replace")
                if re.search(r"^(Test |\t? ?Executed |[✔✘◇↳] |\*\* |\s+(✔|✘))|error:|^\s+t =|recorded an issue", line):
                    at = self.says(x, line.replace(os.path.realpath(self.folder + "/src") + "/", ""), at)
            code = p.wait()
        finally:
            p.stdout.close()
            self.running.pop(x["n"], None)
        self.shows = is_["id"]
        return (code if code >= 0 else 128 - code), "" if code == 0 else "some of the app's tests failed"


# ---- The bridge -----------------------------------------------------------------------------------


class Bridge:
    def __init__(self, is_):
        self.is_, self.home = is_, Dashboard(is_["address"], is_["key"])
        self.hand, self.sessions, self.phones = threading.RLock(), {}, read("phones.json", {}) or {}
        self.set, self.paused = {"phones": 3, "battery": False, "off": []}, False
        self.allowed = [w for w in is_.get("allowed", []) if w in LIST]
        self.version = hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest()[:7]
        self.app_holds, self.tried, self.checks, self.trouble, self.do, self.checking = None, {"at": now(), "ways": 0, "worked": []}, [], "", "", True
        self.facts, self.ours, self.awake, self.changed, self.newer = {}, 0.0, None, threading.Event(), False
        self.full, self.goes, self.left, self.measured = False, [], 0, 0.0
        self.npm, self.github = Door(NPM), Door(GITHUB)

    def apps_on(self):
        return os.path.exists(path("iphone-apps"))

    # -- how it stands

    def look(self):
        """What changes seldom."""
        memory = int(told("/usr/sbin/sysctl", "-n", "hw.memsize") or 0) / 1e9 * 1e9 / 1024 ** 3
        all_ = runtimes()
        found = best(all_, json.loads(sim("list", "-j", "devicetypes"))["devicetypes"]) if all_ else None
        self.facts = {"chip": told("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"), "macos": told("/usr/bin/sw_vers", "-productVersion"), "memory": round(memory, 1),
                      "xcode": " ".join(told("/usr/bin/xcodebuild", "-version").split("\n")[0].split()[1:]), "ios": found[1]["version"] if found else ""}
        self.measures()

    def measures(self):
        """What of the disk is standards', in GB. Copies that share their blocks count whole, so it is less in truth."""
        self.left, self.measured = shutil.disk_usage(HOME).free, time.time()
        self.ours = round(weighs(AT, *(phone(u) for u in [*self.phones.values(), (read("base.json", {}) or {}).get("udid", "none")]),
                                 *(os.path.join(at, n) for at in scratch("") if os.path.isdir(at) for n in os.listdir(at) if n.startswith("standards-"))), 1)

    def says(self):
        battery, power = -1, told("/usr/bin/pmset", "-g", "batt")
        m = re.search(r"(\d+)%", power)
        if m:
            battery = int(m[1])
        pages = {k: int(v) for k, v in re.findall(r"^(.+?):\s+(\d+)\.", told("/usr/bin/vm_stat"), re.M)}
        unit = os.sysconf("SC_PAGE_SIZE") / 1024 ** 3
        used = (pages.get("Pages active", 0) + pages.get("Pages wired down", 0) + pages.get("Pages occupied by compressor", 0)) * unit
        with self.hand:
            phones = [{"line": s.id, "name": s.name, "shows": s.shows, "since": stamp(s.since)} for s in self.sessions.values() if s.on]
        return {"version": self.version, **self.facts, "used": round(used, 1), "load": round(min(100, os.getloadavg()[0] / (os.cpu_count() or 1) * 100)), "free": round(shutil.disk_usage(HOME).free / 1e9), "ours": self.ours, "full": self.full, "goes": self.goes,
                "battery": battery, "plugged": battery < 0 or "AC Power" in power, "list": [w for w in LIST if w in self.allowed], "wants": [w for w in LIST if w not in self.allowed], "apps": self.apps_on(),
                "trouble": self.trouble, "do": self.do, "tried": self.tried, "checks": self.checks, "checking": self.checking, "phones": phones}

    def tells(self):
        """Says at once what has changed, beside the question that is open."""
        try:
            self.home.call("POST", "/hooks/mac/says", json.dumps(self.says()).encode(), timeout=20, tries=1)
        except (Bad, Gone):
            pass

    def busy(self):
        """The Mac stays awake while something runs, and an iPhone that is on is something."""
        with self.hand:
            busy = any(s.on or s.running for s in self.sessions.values())
            if busy and (not self.awake or self.awake.poll() is not None):
                self.awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif not busy and self.awake:
                self.awake.kill()
                self.awake.wait()
                self.awake = None
        return busy

    # -- the trials

    def check(self, whole=False):
        """Everything a session needs, tried; and every way out. While one of them works, nothing is done here."""
        self.checking, self.checks, self.trouble, self.do = True, [], "", ""
        add = lambda name, ok, says="": (self.checks.append({"name": name, "ok": bool(ok), "says": says}), self.tells())
        try:
            self.look()
            x, ios = self.facts["xcode"], self.facts["ios"]
            licence = subprocess.run(["/usr/bin/xcrun", "simctl", "help"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
            add("Xcode", x and not licence.returncode, x if not licence.returncode else (licence.stderr.strip().splitlines() or ["it does not answer"])[-1][:300])
            if not x or licence.returncode:
                self.trouble, self.do = "Xcode is not ready on it", "Open Xcode on the Mac once and say yes to what it asks. Then press Check again."
                return
            add("iOS for the Simulator", ios, ios or "none is there")
            if not ios:
                self.trouble, self.do = "it has no iOS for the Simulator", "In a Terminal on the Mac: xcodebuild -downloadPlatform iOS. Then press Check again."
                return
            free = shutil.disk_usage(HOME).free / 1e9
            add("Room on its disk", free > 10, f"{free:.0f} GB free")
            out, needs = try_web(self.npm.port)
            worked = [w for w, did, _ in out if did]
            self.tried = {"at": now(), "ways": len(out), "worked": worked}
            for what, did, why in out:
                log(f"  {'GOT OUT' if did else 'refused'}: {what}")
            for what, did, why in needs:
                log(f"  {'fine' if did else 'does not work'}: {what} {why if not did else ''}")
            add("The lock holds", not worked, f"{len(out)} ways out tried, {len(worked) or 'none'} worked")
            if worked:
                self.trouble, self.do = f"the lock does not hold: code of an app could {worked[0]}", "Nothing is run until it does. Look for a new version of standards, or ask an agent to look at it."
                return
            lacks = [(w, why) for w, did, why in needs if not did]
            add("Node and pnpm, locked in", not lacks, "; ".join(f"cannot {w}: {why[-200:]}" for w, why in lacks) or "")
            if lacks:
                self.trouble, self.do = f"a web app could not {lacks[0][0]} there", lacks[0][1][-300:] or "Press Check again."
                return
            if whole:
                self.tries_phone(add)
        except (Bad, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            add("The trial", False, str(e)[-400:])
            self.trouble, self.do = "it could not be tried whether the lock holds", str(e)[-300:]
        finally:
            self.checking = False
            self.tells()

    def tries_phone(self, add):
        """An iPhone of the bridge's own is turned on, opens a page and is tapped."""
        listens = socket.create_server(("127.0.0.1", 0))
        page = b"<!doctype html><meta name=viewport content=width=device-width><title>standards</title><button style='font:40px system-ui;margin:80px 40px' onclick=\"this.textContent='It works'\">Tap me</button>"

        def serves():
            while True:
                try:
                    c, _ = listens.accept()
                    with c:
                        c.recv(65536)
                        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(page) + page)
                except OSError:
                    return
        threading.Thread(target=serves, daemon=True).start()
        s = Session(self, "try-" + secrets.token_hex(4), "standards")
        try:
            try:
                took = s.taps(f"http://localhost:{listens.getsockname()[1]}/")
            except Blind:
                # The one that is kept is what every other is a copy of: it goes, and the next is made from nothing.
                log("  an iPhone that is a copy does not say what is on its screen: a new one is made")
                s.finish()
                self.forgets()
                s = Session(self, "try-" + secrets.token_hex(4), "standards")
                took = s.taps(f"http://localhost:{listens.getsockname()[1]}/")
            add("An iPhone", True, f"{s.name}, on in {took:.0f} s")
            add("Safari, and a tap", True)
            if self.apps_on():
                self.tries_app(s.udid)
                add("The lock around iPhone apps", self.app_holds, f"{self.tried['ways']} ways out tried in all")
            kind, ios = newest()
            old, is_ = read("base.json", {}) or {}, [kind["identifier"], ios["identifier"]]
            if old.get("is") != is_:  # this one has done all of what a new one does first: the others are copies of it
                if old:
                    sim("delete", old["udid"], check=False)
                sim("terminate", s.udid, "com.apple.mobilesafari", check=False)
                sim("shutdown", s.udid, check=False)
                write("base.json", {"udid": s.udid, "is": is_})
                sim("rename", s.udid, "standards", check=False)
                self.phones.pop(s.id, None)
                write("phones.json", self.phones)
                s.udid, s.on = "", False
        except Bad as e:
            add("An iPhone that is tapped", False, str(e)[-300:])
        finally:
            listens.close()
            s.finish()

    def forgets(self):
        """The iPhone that is kept to make copies of."""
        old = read("base.json", {}) or {}
        if old:
            sim("delete", old["udid"], check=False)
            write("base.json", {})

    def tries_app(self, udid):
        out, needs = try_app(udid)
        worked = [w for w, did, _ in out if did]
        for what, did, _ in out:
            log(f"  iPhone app: {'GOT OUT' if did else 'refused'}: {what}")
        self.app_holds = not worked and all(did for _, did, _ in needs)
        if self.tried["ways"] < 20 or worked:
            self.tried = {"at": now(), "ways": self.tried["ways"] + len(out), "worked": [*self.tried["worked"], *(f"{w}, from an iPhone app" for w in worked)]}
        if not self.app_holds:
            bad = worked or [w for w, did, _ in needs if not did]
            self.checks.append({"name": "The lock around iPhone apps", "ok": False, "says": f"an app {'could' if worked else 'could not'} {bad[0]}. None is opened"})
        self.tells()

    # -- new versions

    def update(self):
        """A new version, from the repository standards itself is in: never from the dashboard, and never from a session."""
        with tempfile.TemporaryDirectory(dir=AT) as d:
            for f in ("bridge.py", "lock.c"):
                fetched(f"{self.is_['at']}/{f}", os.path.join(d, f))
            with open(d + "/bridge.py") as f:
                text = f.read()
            made = ast.parse(text)
            if not any(isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "LIST" for n in made.body):
                raise Bad("that is no bridge")
            if all(open(os.path.join(d, f), "rb").read() == open(path(f), "rb").read() for f in ("bridge.py", "lock.c")):
                return False
            must(sys.executable, d + "/bridge.py", "version")
            for f in ("lock.c", "bridge.py"):
                os.replace(os.path.join(d, f), path(f))
        return True

    # -- the days

    def run(self):
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        for udid in self.phones.values():  # from before it was started: nobody uses them now
            sim("shutdown", udid, check=False)
        for f in (os.listdir(path("sessions")) if os.path.isdir(path("sessions")) else []):
            sweep(path("sessions", f))
        threading.Thread(target=self.keeps, daemon=True).start()
        was, gone = "", 0
        try:
            while True:
                try:
                    said = self.home.call("POST", f"/hooks/mac/next?wait={WAIT}&was={was}", json.dumps(self.says()).encode(), timeout=WAIT + 30)
                    gone = 0
                except Gone:
                    gone += 1
                    if gone > 2:
                        log("The dashboard does not know this Mac any more: everything goes")
                        self.ends()
                        taken_away()
                        return
                    time.sleep(20)
                    continue
                was = said["is"]
                self.given(said["given"])
        except KeyboardInterrupt:
            log("ending")
            self.ends()
            self.home.ended.clear()
            try:
                self.home.call("POST", "/hooks/mac/bye", b"{}", timeout=5, tries=1)
            except (Bad, Gone):
                pass

    def given(self, g):
        self.set, self.paused = g["set"], g["paused"]
        new = [w for w in g.get("allow") or [] if w in LIST and w not in self.allowed]
        if new:  # (only what this very program has a word for)
            self.allowed += new
            self.is_["allowed"] = self.allowed
            write("is.json", self.is_)
            self.tells()
        with self.hand:
            for id_ in [i for i in self.sessions if i not in g["sessions"]]:
                threading.Thread(target=self.sessions.pop(id_).finish, daemon=True).start()
            for id_ in [i for i in self.phones if i not in g["sessions"] and i not in self.sessions and not i.startswith("try-")]:
                threading.Thread(target=Session(self, id_).finish, daemon=True).start()
        for piece in g["work"]:
            x = piece["work"]
            with self.hand:
                s = self.sessions.get(piece["line"]) or self.sessions.setdefault(piece["line"], Session(self, piece["line"], piece["repo"]))
            if x["do"] == "stop":
                threading.Thread(target=s.stop, args=(x["of"],), daemon=True).start()
            elif x["do"] == "take":  # (before anything that is to run in it)
                s.take(x)
            elif piece["repo"] in (self.set.get("off") or []) or self.trouble and x["do"] == "mac":
                threading.Thread(target=self.refuses, args=(s, x, self.trouble or "its owner took this repository out of the list"), daemon=True).start()
            else:
                threading.Thread(target=s.take, args=(x,), daemon=True).start()
        for id_ in g.get("phone_off") or []:
            if id_ in self.sessions:
                threading.Thread(target=self.sessions[id_].turn_off, daemon=True).start()
        for id_ in g.get("watch") or []:
            s = self.sessions.get(id_)
            if s and s.on and not s.watched:
                s.watched = True
                threading.Thread(target=self.shows, args=(s,), daemon=True).start()
        for id_ in g.get("pipes") or []:
            s = self.sessions.get(id_)
            if s and not s.pipe and s.ports:
                s.pipe = Pipe(s)
        if g.get("pipes"):
            time.sleep(0.2)
        if g.get("do") == "check":
            threading.Thread(target=self.again, daemon=True).start()
        elif g.get("do") == "clean":
            threading.Thread(target=self.cleans, daemon=True).start()

    def refuses(self, s, x, why):
        try:
            self.home.call("POST", s.at(f"/came/{x['n']}"), json.dumps({"code": 1, "seconds": 0, "says": f"The Mac does nothing now: {why}"}).encode())
        except (Bad, Gone):
            pass

    def shows(self, s):
        """An iPhone's picture to whoever looks at it on the dashboard, for as long as they do."""
        try:
            with tempfile.TemporaryDirectory(dir=AT) as d:
                while s.on and not s.ended:
                    sim("io", s.udid, "screenshot", "--type=jpeg", d + "/it.jpg", check=False, limit=30)
                    if not os.path.exists(d + "/it.jpg"):
                        return
                    told("/usr/bin/sips", "-Z", "1200", "-s", "formatOptions", "60", d + "/it.jpg")
                    if not self.home.call("PUT", f"/hooks/mac/picture/{s.id}", d + "/it.jpg", tries=2).get("more"):
                        return
        except (Bad, Gone, OSError):
            pass
        finally:
            s.watched = False

    def again(self):
        try:
            if self.update():
                self.newer = True
                return
        except (Bad, OSError, SyntaxError) as e:
            log(f"no new version was fetched: {e}")
        self.app_holds = None
        self.check(whole=True)

    def cleans(self):
        """What sessions that ended left, and tools nobody asked for in a week."""
        with self.hand:
            here = set(self.sessions)
        for kind in ("sessions", "git", "apps"):
            for n in os.listdir(path(kind)) if os.path.isdir(path(kind)) else []:
                if n not in here:
                    remove(path(kind, n))
        for at in scratch(""):
            for n in os.listdir(at) if os.path.isdir(at) else []:
                if re.fullmatch(r"standards-[0-9a-z-]{8}", n) and n[10:] not in {i[:8] for i in here}:
                    remove(os.path.join(at, n))
        for s in list(self.sessions.values()):
            if not s.running:
                remove(s.folder + "/built")
                remove(s.folder + "/tmp")
                for f in scratch("standards-" + s.id[:8]):
                    remove(f)
        for n in os.listdir(path("tools")) if os.path.isdir(path("tools")) else []:
            if time.time() - os.path.getatime(path("tools", n)) > 7 * 86400:
                remove(path("tools", n))
        self.measures()
        self.tells()

    def makes_room(self):
        """No more of the disk than the owner allows: what nobody uses goes, the oldest first. A session is over once the
        dashboard has heard of it, and its copy goes with that. Where all of it is in use, what fills it is stopped."""
        most = self.set.get("disk") or 0
        if not most:
            return
        if self.ours > most:
            log(f"{self.ours} GB are over the {most} that standards may take")
            self.cleans()
        with self.hand:
            all_ = sorted(self.sessions.values(), key=lambda s: s.asked)
        over, goes, soon = self.ours - most, [], False
        for s in all_:
            if over > 0 and not s.taking and not s.on:
                if time.time() - s.asked > UNUSED:
                    goes.append(s.id)
                    over -= s.weighs()
                else:
                    soon = True
        if over > 0 and not goes and not any(s.taking for s in all_):  # (they are fetched again when somebody needs them)
            tools = path("tools")
            for n in os.listdir(tools) if os.path.isdir(tools) else []:
                with tools_lock:
                    remove(os.path.join(tools, n))
            self.measures()
        elif over > 0 and not goes and not soon:
            at_work = [s for s in all_ if any(not isinstance(p, threading.Event) for p in list(s.running.values()))]
            for s in sorted(at_work, key=lambda s: -s.weighs())[:1]:
                for n, p in list(s.running.items()):
                    if not isinstance(p, threading.Event):
                        p.why = f"stopped: with it standards took {self.ours} GB of the Mac's disk, and its owner allows {most}"
                        log(f"{s.repo}: {p.why}")
                        s.stop(n)
        full = self.ours > most and not goes
        if (full, goes) != (self.full, self.goes):
            self.full, self.goes = full, goes
            self.tells()

    def grown(self):
        """How much fuller the disk is than when it was last measured, in GB: asking that costs nothing."""
        return (self.left - shutil.disk_usage(HOME).free) / 1024 ** 3

    def keeps(self):
        """The trials at the start, and then what is done every minute."""
        fresh = not os.path.exists(path("checked"))
        self.check(whole=fresh)
        if not self.trouble:
            open(path("checked"), "w").close()
        looked, most = time.time(), None
        while True:
            time.sleep(15)
            for s in list(self.sessions.values()):
                if s.on and time.time() - s.used > IDLE and not s.running:
                    log(f"{s.repo}: its iPhone had nothing to do for ten minutes, and is turned off")
                    s.turn_off()
            busy = self.busy()
            since, new, allowed = time.time() - self.measured, self.grown(), self.set.get("disk") or float("inf")
            if since > 600:
                self.look()
            elif self.ours > allowed and since > 30 or new > 0.2 and self.ours + new > allowed * 0.9:
                self.measures()
            else:
                since = 0
            if since or most != allowed:
                most = allowed
                self.makes_room()
            if time.time() - looked > NEW and not self.newer:
                looked = time.time()
                try:
                    self.newer = self.update()
                except (Bad, OSError, SyntaxError) as e:
                    log(f"no new version was fetched: {e}")
            if self.newer and not busy:
                log("a new version: this starts again as it")
                os._exit(0)  # (launchd starts it again)

    def ends(self):
        with self.hand:
            all_ = list(self.sessions.values())
        for s in all_:
            for n in list(s.running):
                s.stop(n)
            s.ended = True
            if s.on:
                sim("shutdown", s.udid, check=False, limit=30)
            sweep(s.folder)


def now():
    return stamp(time.time())


def stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ---- At the Mac -----------------------------------------------------------------------------------


def asks(question):
    try:
        return input(question + " [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def agent(on):
    who = f"gui/{os.getuid()}"
    told("/bin/launchctl", "bootout", f"{who}/{LABEL}")
    if not on:
        if os.path.exists(AGENT):
            os.remove(AGENT)
        return
    os.makedirs(os.path.dirname(AGENT), exist_ok=True)
    with open(AGENT, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", path("bridge.py"), "serve"], "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "ProcessType": "Standard",
                       "StandardOutPath": path("log.txt"), "StandardErrorPath": path("log.txt"), "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONUNBUFFERED": "1",
                       **({"DEVELOPER_DIR": os.environ["DEVELOPER_DIR"]} if os.environ.get("DEVELOPER_DIR") else {}), **({"STANDARDS_MAC_HOME": AT} if os.environ.get("STANDARDS_MAC_HOME") else {})}}, f)
    for _ in range(10):  # (it takes a moment until the one before is gone)
        if subprocess.run(["/bin/launchctl", "bootstrap", who, AGENT], capture_output=True).returncode == 0:
            return
        time.sleep(1)
    raise Bad("macOS does not start it. In System Settings, General, Login Items & Extensions, allow it in the background, then paste the line again")


def taken_away():
    """As if it had never been here."""
    base = read("base.json", {}) or {}
    for udid in [*(read("phones.json", {}) or {}).values(), *([base["udid"]] if base else [])]:
        sim("shutdown", udid, check=False)
        sim("delete", udid, check=False)
    for kind in ("TEMP", "CACHE"):
        at = told("/usr/bin/getconf", f"DARWIN_USER_{kind}_DIR")
        for n in os.listdir(at) if at and os.path.isdir(at) else []:
            if re.fullmatch(r"standards-[0-9a-z-]{8}", n):
                remove(os.path.join(at, n))
    if os.path.exists(AGENT):
        os.remove(AGENT)
    remove(AT)
    subprocess.Popen(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


BEFORE = """
This connects this Mac to {address}, for your agents.

What they can do here: turn on a simulated iPhone, open a page or your app on it, tap, type, and take pictures and
recordings; and run pnpm, npm and node in a copy of their checkout. This Mac itself has the list, and nothing else is
done: no command of their own, no terminal.

What an app's code can not do: read a file of yours or your Keychain, write outside its own folder, start another
program, or reach anything but npm and this Mac's localhost. macOS sees to that, and each time this starts it tries
every way out. It does nothing while one works.

What you will notice: some load while an iPhone is on, and that the Mac stays awake then. No window opens. Everything
that runs is shown on the dashboard, where you can pause or stop it.

It is started again after a login, and updates itself from {source}. All of it is in ~/.standards-mac; the same line
with `remove` after `sh -s` takes it away.
"""

APPS = """
Also iPhone apps? Agents can then build one here and open it in the Simulator, which needs no membership of Apple's.
macOS has no lock of its own for that, so standards brings one, which it tries out in the same way. You can change this
here at any time: ~/.standards-mac/mac iphone-apps on|off"""


def connect(args):
    given = dict(zip(args[::2], args[1::2]))
    address, code, source = given["--address"], given["--code"], given["--from"]
    raw = os.environ.get("STANDARDS_MAC_FROM") or f"https://raw.githubusercontent.com/{source}/v2/mac"
    here = os.path.dirname(os.path.abspath(__file__))
    print(BEFORE.format(address=address, source="github.com/" + source))
    if not asks("Connect it?"):
        sys.exit("Nothing was changed.")
    done = subprocess.run(["/usr/bin/xcrun", "simctl", "help"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if done.returncode:
        said = done.stderr + done.stdout
        if "license" in said.lower():
            sys.exit("Xcode's licence is not agreed to yet. Open Xcode once and press Agree, then paste the line again.")
        sys.exit("Xcode is not ready: only its Command Line Tools are here, or it was never opened. Install Xcode from the App Store, open it once, and paste the line again.\n" + said.strip()[-300:])
    if shutil.disk_usage(HOME).free < 12e9:
        sys.exit("This Mac has less than 12 GB free, and an iPhone with an app needs about that. Make room, then paste the line again.")
    if not runtimes():
        if not asks("\nThe Simulator has no iOS yet. It is about 8 GB, from Apple. Download it now?"):
            sys.exit("Without it there is no iPhone. Nothing was changed.")
        if subprocess.run(["/usr/bin/xcodebuild", "-downloadPlatform", "iOS"]).returncode:
            sys.exit("It did not come. Try again: xcodebuild -downloadPlatform iOS, then paste the line again.")
    print(APPS)
    apps = asks("iPhone apps too?")
    old = read("is.json")
    os.makedirs(AT, mode=0o700, exist_ok=True)
    os.chmod(AT, 0o700)
    for f in ("sessions", "git", "apps", "tools"):
        os.makedirs(path(f), exist_ok=True)
    key = secrets.token_urlsafe(32)
    name = told("/usr/sbin/scutil", "--get", "ComputerName") or socket.gethostname()
    try:
        Dashboard(address, key).call("POST", "/hooks/mac/hello", json.dumps({"code": code, "key": hashlib.sha256(key.encode()).hexdigest(), "name": name}).encode(), tries=5)
    except Bad as e:
        if not old:
            remove(AT)
        sys.exit(f"The dashboard did not take it: {e}. It gives a new line: Settings, Your Mac.")
    for f in ("bridge.py", "lock.c"):
        shutil.copyfile(os.path.join(here, f), path(f))
    write("is.json", {"address": address, "key": key, "at": raw, "from": source, "allowed": list(LIST)})
    with open(path("mac"), "w") as f:
        f.write('#!/bin/sh\nexec /usr/bin/python3 "$HOME/.standards-mac/bridge.py" "$@"\n' if AT == os.path.join(HOME, ".standards-mac") else f'#!/bin/sh\nSTANDARDS_MAC_HOME={AT} exec /usr/bin/python3 {path("bridge.py")} "$@"\n')
    os.chmod(path("mac"), 0o755)
    if os.path.exists(path("checked")):
        os.remove(path("checked"))
    switch(apps)
    agent(True)
    print(f"\n{name} is connected. It is tried out now: the lock, Node and pnpm, an iPhone, a tap. That takes a few minutes the\nfirst time, and the dashboard shows it as it goes: {address}/machines/mac\nYou can close this window.")


def switch(on):
    if on:
        open(path("iphone-apps"), "w").close()
    elif os.path.exists(path("iphone-apps")):
        os.remove(path("iphone-apps"))


def main(args):
    word, rest = args[0] if args else "status", args[1:]
    if word == "version":
        print(json.dumps(LIST))
    elif word == "connect":
        connect(rest)
    elif word == "serve":
        is_ = read("is.json")
        if not is_:
            sys.exit("This Mac is not connected: the dashboard gives the line for it, under Settings, Your Mac.")
        log("started")
        Bridge(is_).run()
    elif word == "iphone-apps" and rest in (["on"], ["off"]):
        switch(rest == ["on"])
        print(f"iPhone apps are {rest[0]}." + (" The first one is opened once its lock was tried." if rest == ["on"] else " What is open now stays until its session closes it."))
    elif word == "try":
        os.makedirs(path("tools"), exist_ok=True)
        out, needs = try_web(Door(NPM).port)
        for what, did, why in needs:
            print(f"  {'can   ' if did else 'CANNOT'}  {what}" + ("" if did else f"\n          {why}"))
        for what, did, _ in out:
            print(f"  {'GOT OUT' if did else 'cannot '} {what}")
        return 1 if any(did for _, did, _ in out) or not all(did for _, did, _ in needs) else 0
    elif word == "remove":
        if not asks("Take standards off this Mac? Its iPhones, copies of checkouts and tools go; nothing of yours does."):
            return 1
        is_ = read("is.json")
        agent(False)
        if is_:
            try:
                Dashboard(is_["address"], is_["key"]).call("POST", "/hooks/mac/bye?gone=1", b"{}", timeout=10, tries=2)
            except (Bad, Gone):
                pass
        taken_away()
        print("It is gone, as if it had never been here.")
    elif word == "status":
        is_ = read("is.json")
        runs = subprocess.run(["/bin/launchctl", "list", LABEL], capture_output=True).returncode == 0
        print(f"Connected to {is_['address']}, and {'running' if runs else 'NOT running'}. iPhone apps are {'on' if os.path.exists(path('iphone-apps')) else 'off'}.\nWhat happens here: {is_['address']}/machines/mac" if is_ else "This Mac is not connected.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

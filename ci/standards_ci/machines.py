"""Virtual machines for tests (ARCHITECTURE.md § Virtual machines): each is a whole system as its installer leaves
it, made on the runner with Incus, reached without a network, gone after the run. A machine that does not
come up or cannot be prepared is standards' failure; what a scenario does in it is the repository's."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import shell
from .providers import Failed, must

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import gateway  # noqa: E402
IMAGES = {  # the distribution's own cloud image, from Incus's image server
    "ubuntu": "images:ubuntu/24.04/cloud", "debian": "images:debian/13/cloud", "fedora": "images:fedora/44/cloud",
    "rocky": "images:rockylinux/10/cloud", "arch": "images:archlinux/current/cloud", "opensuse": "images:opensuse/16.0/cloud",
}
BRIDGE, ADDRESS, PORT = "standards0", "10.87.0.1", 8098  # always the same: a machine keeps what it is told of it
OUTSIDE = f"http://{ADDRESS}:{PORT}/outside"
BOOT = 900        # seconds a machine may take to answer
SETTLE = 60       # after a restart it asked for: SELinux labels the whole disk and boots once more
REBOOT, WAIT = 100, 101  # prepare.sh's words
QUIET = 20_000
MADE = "standards.made"  # when a kept machine was prepared
FRESH = 3                # days a kept machine is used: a rolling system's mirrors forget what it knows of


def tag(system: str) -> str:
    """The store's name for a prepared machine: another one when what prepares it changes."""
    how = hashlib.sha256(IMAGES[system].encode())
    for name in ("standards.sh", "prepare.sh"):
        how.update((HERE / "machine" / name).read_bytes())
    return f"machine-{system}-{how.hexdigest()[:12]}"


def called(name: str) -> str:
    """What Incus calls the machine a scenario calls `name`."""
    return f"standards-{name}"


def inside(name: str, command: str) -> str:
    """The command line that runs a command as root in a machine that is up, as a step of its scenario would."""
    return shlex.join(["sudo", "incus", "exec", called(name), "--cwd", "/root", "--env", f"OUTSIDE={OUTSIDE}", "--", "bash", "-o", "pipefail", "-c", command])


class Host:
    """The runner's side: Incus, its bridge, and the gateway on it."""

    def __init__(self, ctx, store: str = ""):
        self.ctx, self.store = ctx, store
        self.made: list[Machine] = []
        self.have: dict[str, str] = {}

    def ready(self) -> None:
        """Incus with a bridge whose machines get out, whatever firewall Docker put on the runner."""
        ctx = self.ctx
        if sys.platform != "linux" or not os.path.exists("/dev/kvm"):
            raise Failed("virtual machines need Linux with /dev/kvm; `--on ci` runs this suite on GitHub's machines")
        if not shutil.which("incus"):
            if not os.environ.get("GITHUB_ACTIONS"):
                raise Failed("Incus is not installed here; `--on ci` runs this suite on GitHub's machines")
            # genisoimage: Incus builds the disk with its agent's files with it (`agent:config`)
            must(ctx, "sudo apt-get update -qq && sudo apt-get install -y -qq incus qemu-system-x86 genisoimage", limit=900)
        if not self.incus("network", "show", BRIDGE).ok:
            if not self.incus("profile", "device", "get", "default", "root", "path").ok:
                must(ctx, "sudo incus admin init --auto", limit=300)
            must(ctx, f"sudo incus network create {BRIDGE} ipv4.address={ADDRESS}/24 ipv4.nat=true ipv6.address=none", limit=60)
        if ctx.shell("sudo iptables -S DOCKER-USER", limit=20).ok:  # Docker drops what is not its own
            for way in ("-i", "-o"):
                ctx.shell(f"sudo iptables -C DOCKER-USER {way} {BRIDGE} -j ACCEPT 2>/dev/null || sudo iptables -I DOCKER-USER {way} {BRIDGE} -j ACCEPT", limit=20)
        self.gateway()

    def gateway(self) -> None:
        if self.ctx.shell(f"curl -fsS -m 3 {OUTSIDE}", limit=10).ok:
            return
        cache = Path(os.environ.get("STANDARDS_GATEWAY") or self.ctx.out / "gateway")
        cache.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, str(HERE / "gateway.py"), "--at", f"{ADDRESS}:{PORT}", "--cache", str(cache), "--store", self.store, "--stats", str(cache / "machines.json")]
        self.ctx.shell(f"setsid nohup {shlex.join(command)} >{shlex.quote(str(self.ctx.out / 'gateway.log'))} 2>&1 </dev/null &", limit=20)
        must(self.ctx, f"for n in $(seq 20); do curl -fsS -m 3 {OUTSIDE} && exit; sleep 1; done; exit 1", limit=90)

    def kept(self, system: str) -> str:
        """The machine of this system that was prepared last night (ci/supply.py), as an image Incus has
        now; empty when there is none, it is old, or it may not be read. Then one is prepared here."""
        if system not in self.have:
            self.have[system] = ""
            file = self.ctx.out / f"{system}.machine"
            try:
                if self.store and fetch(self.store, tag(system), file):
                    alias = f"standards-{system}"
                    self.incus("image", "delete", alias)
                    if self.incus("image", "import", str(file), "--alias", alias, limit=600).ok:
                        self.have[system] = alias
            except (OSError, ValueError, KeyError, gateway.Gone, tarfile.TarError) as e:
                print(f"standards: no prepared {system} to start from ({e}); one is prepared here", flush=True)
            finally:
                file.unlink(missing_ok=True)
        return self.have[system]

    def incus(self, *args: str, limit: float = 120, **kw) -> shell.Done:
        return self.ctx.shell(["sudo", "incus", *args], limit=limit, **kw)

    def machine(self, name: str, system: str) -> Machine:
        m = Machine(self, name, system)
        self.made.append(m)
        return m

    def close(self) -> None:
        for m in self.made:
            m.remove()


class Machine:
    def __init__(self, host: Host, name: str, system: str):
        if system not in IMAGES:
            raise Failed(f"no image is known for {system}; there are {', '.join(IMAGES)}")
        self.host, self.name, self.system = host, name, system
        self.id = called(name)

    # ---- making it

    def make(self) -> None:
        """A new one, as its installer leaves it: last night's, or else prepared now."""
        kept = self.host.kept(self.system)
        if kept:
            try:
                self.start(kept)
                self.itself()
                return
            except Failed as e:
                print(f"standards: last night's {self.system} did not start ({e}); one is prepared here", flush=True)
                self.host.have[self.system] = ""
        self.prepare()

    def itself(self) -> None:
        """Not the machine it is a copy of: two copies in one network must differ in what they are known by."""
        done = self.run("""
            rm -f /etc/machine-id /etc/ssh/ssh_host_*
            systemd-machine-id-setup && ssh-keygen -A
            [ ! -e /var/lib/dbus/machine-id ] || ln -sf /etc/machine-id /var/lib/dbus/machine-id
            ! command -v restorecon >/dev/null || restorecon -R /etc/machine-id /etc/ssh
        """, limit=60)
        if not done.ok:
            raise Failed(shell.tail(done.output, 10))
        self.reboot()

    def save(self, folder: Path) -> Path:
        """Its disk as a file, for `kept`. The machine is stopped by it."""
        self.run("cloud-init clean --logs; journalctl --rotate; journalctl --vacuum-size=1M; fstrim -a; sync; true", limit=300)
        for step in (("stop", self.id), ("config", "device", "remove", self.id, "agent"), ("publish", self.id, "--alias", "standards-kept", "--reuse", "--compression", "zstd"),
                     ("image", "export", "standards-kept", str(folder / "machine"))):
            done = self.host.incus(*step, limit=1200)
            if not done.ok:
                raise Failed(f"incus {step[0]}: {shell.tail(done.output, 10)}")
        file = max(folder.glob("machine*"), key=lambda p: p.stat().st_size)
        must(self.host.ctx, f"sudo chown $(id -u) {shlex.quote(str(file))}", limit=20)
        return file

    def start(self, image: str) -> None:
        """One of this name from a try before is gone first."""
        incus = self.host.incus
        incus("delete", "--force", self.id)
        # Secure Boot off: not every image is signed for it, and nothing a test does is about the boot loader.
        done = incus("init", image, self.id, "--vm", "--network", BRIDGE, "-c", "limits.cpu=2", "-c", "limits.memory=3GiB",
                     "-c", "security.secureboot=false", "-d", "root,size=14GiB", limit=1200)
        if not done.ok:
            raise Failed(f"{self.name} could not be made: {shell.tail(done.output, 10)}")
        # The agent's files on a disk of their own: a kernel without 9p (Rocky's) finds them nowhere else.
        for step in (("config", "device", "add", self.id, "agent", "disk", "source=agent:config"), ("start", self.id)):
            done = incus(*step, limit=300)
            if not done.ok:
                raise Failed(f"{self.name} did not start: {shell.tail(done.output, 10)}")
        self.up()

    def prepare(self) -> None:
        """From the distribution's own image."""
        incus = self.host.incus
        self.start(IMAGES[self.system])
        self.ways_out()
        for name in ("standards.sh", "prepare.sh"):
            self.put(HERE / "machine" / name, f"/root/{name}")
        for _ in range(6):
            done = self.run("/root/prepare.sh", limit=2400)
            if done.ok:
                break
            if done.code == REBOOT:
                incus("restart", self.id, limit=300)
                time.sleep(SETTLE)
            elif done.code == WAIT:
                time.sleep(75)
            else:
                raise Failed(f"{self.name} ({self.system}) could not be prepared: {shell.tail(done.output, 40)}")
            self.up()
        else:
            raise Failed(f"{self.name} ({self.system}) was not ready after six tries")

    def ways_out(self) -> None:
        """Package managers and Docker ask the gateway first: what it has kept, or another mirror."""
        proxy = f"http://{ADDRESS}:{PORT}"
        self.run(f"""
            if [ -d /etc/apt/apt.conf.d ]; then echo 'Acquire::http::Proxy "{proxy}"; Acquire::https::Proxy "{proxy}"; Acquire::Retries "3";' > /etc/apt/apt.conf.d/99-standards; fi
            if [ -f /etc/dnf/dnf.conf ]; then grep -q '^proxy=' /etc/dnf/dnf.conf || printf 'proxy={proxy}\\nretries=5\\n' >> /etc/dnf/dnf.conf; fi
            mkdir -p /etc/docker
            [ -s /etc/docker/daemon.json ] || printf '{{\\n  "registry-mirrors": ["{proxy}", "https://mirror.gcr.io"]\\n}}\\n' > /etc/docker/daemon.json
        """, limit=60)

    def up(self) -> None:
        """Until it answers and has finished starting."""
        started = time.monotonic()
        while not self.host.incus("exec", self.id, "--", "true", limit=30).ok:
            if time.monotonic() - started > BOOT:
                seen = self.host.incus("console", self.id, "--show-log", limit=30).output  # why, in its own words
                raise Failed(f"{self.name} ({self.system}) did not come up:\n{shell.tail(seen, 60)}")
            time.sleep(3)
        self.run("command -v cloud-init >/dev/null && cloud-init status --wait; systemctl is-system-running --wait; true", limit=600)

    # ---- using it

    def run(self, command: str, limit: float | None = None, env: dict[str, str] | None = None) -> shell.Done:
        """A command in it, as root, in /root."""
        with_ = [x for k, v in {"OUTSIDE": OUTSIDE, **(env or {})}.items() for x in ("--env", f"{k}={v}")]
        return self.host.incus("exec", self.id, "--cwd", "/root", *with_, "--", "bash", "-o", "pipefail", "-c", command, limit=limit)

    def put(self, file: Path, to: str, mode: str | None = None) -> None:
        mode = mode or ("0755" if os.access(file, os.X_OK) or file.suffix in (".sh", ".py") else "0644")
        done = self.host.incus("file", "push", str(file), f"{self.id}{to}", "--create-dirs", "--mode", mode, "--uid", "0", "--gid", "0")
        if not done.ok:
            raise Failed(f"{file.name} did not reach {self.name}: {shell.tail(done.output, 5)}")

    def reboot(self) -> None:
        self.host.incus("restart", self.id, limit=300)
        self.up()

    def remove(self) -> None:
        self.host.incus("delete", "--force", self.id)
        if self in self.host.made:
            self.host.made.remove(self)

    def said(self) -> str:
        """What it says of itself, for the report of a step that failed in it."""
        done = self.run("systemctl --failed --no-legend --no-pager; journalctl -b -p warning --no-pager -n 60; df -h / | tail -n 1; free -m | sed -n 2p", limit=60)
        return f"== {self.name} ({self.system})\n{shell.tail(done.output, 90, QUIET)}\n"


def fetch(store: str, name: str, to: Path) -> bool:
    """The file of an image of one layer in a registry, unless it is older than FRESH."""
    base, repository = gateway.home(store)
    at = f"/v2/{repository}"
    way = gateway.Gateway(to.parent / "store")
    with way.registry(base, f"{at}/manifests/{name}", {"Accept": gateway.MANIFESTS}) as r:
        about = json.load(r)
    with way.registry(base, f"{at}/blobs/{about['config']['digest']}", {}) as r:
        made = json.load(r)["config"]["Labels"][MADE]
    if (datetime.now(timezone.utc) - datetime.fromisoformat(made.replace("Z", "+00:00"))).days >= FRESH:
        return False
    with way.registry(base, f"{at}/blobs/{about['layers'][-1]['digest']}", {}) as r, tarfile.open(fileobj=r, mode="r|*") as t:
        for entry in t:
            if entry.isfile() and entry.name == "machine":
                with to.open("wb") as f:
                    shutil.copyfileobj(t.extractfile(entry), f, 1 << 20)
                return True
    return False


def carry(source: Machine, to: Machine, path: str) -> shell.Done:
    """A file or a folder of one machine, at the same place in another."""
    folder, name = os.path.split(path.rstrip("/"))
    q = shlex.quote
    return source.host.ctx.shell(f"sudo incus exec {source.id} -- tar -C {q(folder)} -cf - {q(name)} | sudo incus exec {to.id} -- sh -c {q(f'mkdir -p {q(folder)} && tar -C {q(folder)} -xf -')}", limit=1200)

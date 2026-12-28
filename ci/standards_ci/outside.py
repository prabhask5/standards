"""What a machine of another service than GitHub lacks (docs/machines.md, Other services). A runner of GitHub's has every
language, and actions/job brings the versions a repository asks for; here both are done by hand, on any Debian or Ubuntu.
What cannot be had is one of the things the machine lacks, and it is there all the same."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

from . import providers, shell

PACKAGES = ["build-essential", "pkg-config", "libssl-dev", "cmake", "clang", "jq", "zip", "unzip", "xz-utils", "rsync", "python3-pip", "python3-venv"]
NODE = "https://nodejs.org/dist"
GO = "https://go.dev/dl"
RUSTUP = "https://static.rust-lang.org/rustup/dist"
BINSTALL = "https://github.com/cargo-bins/cargo-binstall/releases/latest/download"
CPU = {"x86_64": ("x64", "amd64", "x86_64"), "aarch64": ("arm64", "arm64", "aarch64")}  # as Node, Go and Rust call it


def fetched(url: str, limit: float = 300) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "standards-machine"}), timeout=limit) as r:
            return r.read()
    except (OSError, ValueError) as e:
        raise providers.Failed(f"{url} could not be fetched ({getattr(e, 'reason', e)})") from None


def checked(data: bytes, want: str, name: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != want.strip().lower():
        raise providers.Failed(f"{name} is not what its maker says it is")
    return data


def unpacked(data: bytes, name: str, to: Path) -> Path:
    """A packed program's one folder, in `to`."""
    to.mkdir(parents=True, exist_ok=True)
    file = to / name
    file.write_bytes(data)
    with tarfile.open(file) as t:
        top = t.getnames()[0].split("/")[0]
        t.extractall(to, filter="data")
    file.unlink()
    return to / top


def wanted(text: str) -> str:
    """The major version of Node a file asks for ("" for the newest that is kept up for long)."""
    text = text.strip()
    if text.startswith("{"):
        about = json.loads(text)
        text = str((about.get("volta") or {}).get("node") or (about.get("engines") or {}).get("node") or "")
    elif m := re.search(r"^\s*nodejs?\s+(\S+)", text, re.M):  # .tool-versions
        text = m[1]
    return (re.search(r"\d+", text) or [""])[0]


def node(root: Path, file: str, to: Path) -> Path | None:
    """The folder with the Node the repository asks for, where the machine has another."""
    major = wanted((root / file).read_text())
    has = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip() if shutil.which("node") else ""
    if has and (not major or has.startswith(f"v{major}.")):
        return None
    all_ = [v for v in json.loads(fetched(f"{NODE}/index.json")) if v["version"].startswith(f"v{major}.") or not major and v["lts"]]
    if not all_:
        raise providers.Failed(f"there is no Node {major}")
    version = all_[0]["version"]
    name = f"node-{version}-linux-{CPU[platform.machine()][0]}.tar.gz"
    sums = dict(reversed(line.split()) for line in fetched(f"{NODE}/{version}/SHASUMS256.txt").decode().splitlines() if len(line.split()) == 2)
    return unpacked(checked(fetched(f"{NODE}/{version}/{name}"), sums.get(name, ""), name), name, to) / "bin"


def go(to: Path) -> Path | None:
    """The newest Go: it fetches the one a go.mod asks for by itself."""
    if shutil.which("go"):
        return None
    file = next(f for f in json.loads(fetched(f"{GO}/?mode=json"))[0]["files"] if (f["os"], f["arch"], f["kind"]) == ("linux", CPU[platform.machine()][1], "archive"))
    return unpacked(checked(fetched(f"{GO}/{file['filename']}"), file["sha256"], file["filename"]), file["filename"], to) / "bin"


def rust(to: Path) -> Path:
    bin_ = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "bin"
    if not shutil.which("rustup") and not (bin_ / "rustup").exists():
        at = f"{RUSTUP}/{CPU[platform.machine()][2]}-unknown-linux-gnu/rustup-init"
        to.mkdir(parents=True, exist_ok=True)
        file = to / "rustup-init"
        file.write_bytes(checked(fetched(at), fetched(at + ".sha256").decode().split()[0], "rustup-init"))
        file.chmod(0o755)
        done = subprocess.run([str(file), "-y", "--no-modify-path", "--profile", "minimal", "--default-toolchain", "none"], capture_output=True, text=True, timeout=600)
        if done.returncode:
            raise providers.Failed(shell.tail(done.stderr or done.stdout))
    return bin_


def cargo_tools(names: list[str], to: Path) -> None:
    """Programs built already, as the action a runner of GitHub's uses has them."""
    packed = to / "cargo-binstall.tgz"
    to.mkdir(parents=True, exist_ok=True)
    packed.write_bytes(fetched(f"{BINSTALL}/cargo-binstall-{CPU[platform.machine()][2]}-unknown-linux-musl.tgz"))
    with tarfile.open(packed) as t:
        t.extractall(to, filter="data")
    done = subprocess.run([str(to / "cargo-binstall"), "-y", "--no-symlinks", *names], capture_output=True, text=True, timeout=900)
    if done.returncode:
        raise providers.Failed(shell.tail(done.stderr or done.stdout))


def packages() -> None:
    there = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Status} ${Package}\n", *PACKAGES], capture_output=True, text=True).stdout
    missing = [p for p in PACKAGES if f"installed {p}\n" not in there]
    if missing:
        for words in (["update"], ["install", "-y", "--no-install-recommends", *missing]):
            done = subprocess.run(["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=300", "-qq", *words], capture_output=True, text=True, timeout=900)
            if done.returncode:
                raise providers.Failed(shell.tail(done.stderr or done.stdout))


def docker() -> None:
    """It runs, and whoever is on the machine may use it, as on a runner of GitHub's."""
    if shutil.which("docker"):
        done = subprocess.run(["sudo", "sh", "-c", "systemctl start docker && chmod 666 /var/run/docker.sock"], capture_output=True, text=True, timeout=120)
        if done.returncode:
            raise providers.Failed(shell.tail(done.stderr or "Docker does not start"))


def tools(root: Path, needs: dict, uses_rust: bool, bench, env: dict[str, str], to: Path) -> None:
    """Everything of this file that the repository needs, onto the PATH of `env`."""
    def add(folder: Path | None) -> None:
        if folder:
            env["PATH"] = os.pathsep.join([str(folder), env["PATH"]])
            os.environ["PATH"] = os.pathsep.join([str(folder), os.environ.get("PATH", "")])
    bench.step("the system's packages", packages)
    bench.step("Docker", docker)
    if needs["node"]:
        bench.step("Node", lambda: add(node(root, needs["node"], to)))
    if needs["go"]:
        bench.step("Go", lambda: add(go(to)))
    if uses_rust:
        bench.step("Rust", lambda: add(rust(to)))
        if names := [t for t in needs["tools"].split(",") if t.startswith("cargo-")]:
            bench.step(", ".join(n.partition("@")[0] for n in names), lambda: cargo_tools(names, to))

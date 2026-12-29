"""What a suite needs before it can run (ARCHITECTURE.md § Providers): toolchains, dependencies, browsers,
services. Every step here is standards' own: it is tried again when it fails, and a failure that
stays is a framework failure, never the repository's. The one exception says so itself: a lockfile
that does not match its manifest is the repository's to fix (`Theirs`)."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import release, shell
from .adapters import Context

TRIES = 3
NODE = {"package-scripts", "vitest", "jest", "node-test", "playwright"}
RUST = {"rust-lint", "cargo-deny", "nextest"}
GO = {"go-lint", "go", "secrets", "go-vuln", "go-fuzz"}
PYTHON = {"pytest", "ruff"}
CMAKE = {"cmake-lint", "ctest", "fuzz"}
CCACHE = "build/.ccache"


class Failed(Exception):
    """A provider could not do its part, after its tries."""


class Theirs(Exception):
    """What the repository has to put right: (what is wrong, the output, the command)."""

    def __init__(self, message: str, output: str, command: str):
        super().__init__(message)
        self.message, self.output, self.command = message, output, command


@dataclass
class Step:
    name: str
    seconds: float
    ok: bool
    attempts: int = 1
    owner: str = "standards"
    error: str | None = None

    def record(self) -> dict:
        out = {"name": self.name, "owner": self.owner, "seconds": round(self.seconds, 2), "ok": self.ok, "attempts": self.attempts}
        return {**out, "error": self.error} if self.error else out


@dataclass
class Bench:
    """What was set up for one job, and how to take it down."""
    steps: list[Step] = field(default_factory=list)
    undo: list = field(default_factory=list)
    live: object = None  # who is told of each step as it happens (live.Live)

    def note(self, step: Step) -> None:
        self.steps.append(step)
        if self.live:
            self.live.stepped(step)

    def step(self, name: str, work, tries: int = TRIES, pause: float = 5) -> object:
        started, error = time.monotonic(), ""
        if self.live:
            self.live.does(name)
        for n in range(1, tries + 1):
            try:
                got = work()
                self.note(Step(name, time.monotonic() - started, True, n))
                return got
            except Theirs:
                self.note(Step(name, time.monotonic() - started, True, n))
                raise
            except (Failed, OSError) as e:
                error = str(e)
                if n < tries:
                    print(f"standards: {name} failed, trying again in {pause * n:.0f} s ({n} of {tries}): {error.splitlines()[-1] if error else ''}", flush=True)
                    time.sleep(pause * n)
        self.note(Step(name, time.monotonic() - started, False, tries, error=shell.tail(error, 20, 2000)))
        raise Failed(f"{name}: {error}")

    def close(self) -> None:
        for undo in reversed(self.undo):
            try:
                undo()
            except (Failed, OSError) as e:
                print(f"standards: could not take something down: {e}", flush=True)


def must(ctx: Context, command, limit: float = 900, **kw) -> shell.Done:
    done = ctx.shell(command, limit=limit, **kw)
    if not done.ok:
        raise Failed(shell.tail(done.output, 30, 3000) or f"`{command}` ended with {done.code}")
    return done


def provide(ctx: Context, bench: Bench, install: bool = True) -> None:
    """Everything the suite needs. `install` is false on a developer's machine: what is there is used."""
    runner = ctx.suite.runner
    if ctx.container or ctx.suite.builds and ctx.suite.builds_in:
        container(ctx, bench, ctx.container or ctx.suite.builds_in)
    if runner in NODE or (runner in ("generated", "command", "bench") and (ctx.dir / "package.json").is_file()):
        node(ctx, bench, install)
    if runner == "secrets":
        bench.step("gitleaks", lambda: go_tool(ctx, "gitleaks", GO_TOOLS["secrets"]["gitleaks"]))
    if runner in GO - {"secrets"}:
        bench.step("Go modules", lambda: modules(ctx))
    if runner in ("go-lint", "go-vuln"):
        for name, module in GO_TOOLS[runner].items():
            if {"golangci-lint": any(ctx.dir.glob(".golangci.*")), "deadcode": (ctx.dir / "cmd").is_dir()}.get(name, True):
                bench.step(name, lambda name=name, module=module: go_tool(ctx, name, module))
    if runner in RUST or (runner in ("generated", "command", "bench") and (ctx.dir / "Cargo.toml").is_file()):
        if install:
            bench.step("Rust toolchain", lambda: rust(ctx))
        bench.step("crates", lambda: crates(ctx))
        if runner == "cargo-deny":
            bench.step("advisory database", lambda: must(ctx, "cargo deny fetch db", limit=300))
    if runner in PYTHON and install and not ctx.container:
        bench.step("Python packages", lambda: python(ctx))
    if runner == "playwright":
        browsers(ctx, bench, install)
    if (runner or "").startswith("iphone-"):
        from .adapters import iphone
        iphone.prepare(ctx, bench)
    for name, b in ctx.suite.builds.items():
        build(ctx, bench, name, b, install)
    if isinstance(ctx.suite.machines, str):
        from . import machines
        ctx.host = machines.Host(ctx, os.environ.get("STANDARDS_STORE", ""))
        bench.undo.append(ctx.host.close)
    if os.path.exists("/dev/kvm") and not os.access("/dev/kvm", os.R_OK | os.W_OK) and (ctx.suite.machines or "android" in ctx.suite.devices):
        bench.step("virtual machines", lambda: must(ctx, "sudo chmod 666 /dev/kvm", limit=20))
    if ctx.suite.release:
        release_files(ctx, bench, install)
    if ctx.host:
        bench.step("virtual machines", ctx.host.ready)
    if ctx.suite.services:
        services(ctx, bench)


def container(ctx: Context, bench: Bench, image: str) -> None:
    """The repository's own image, and a compiler cache in the checkout that the runner keeps."""
    here = replace(ctx, container=None)
    bench.step("the repository's image", lambda: here.shell(["docker", "image", "inspect", image], limit=60).ok or must(here, ["docker", "pull", "--quiet", image], limit=900))
    inside = replace(ctx, container=image)
    if inside.shell("command -v ccache", limit=120).ok:
        ctx.env.update({"CCACHE_DIR": str(ctx.root / CCACHE), "CCACHE_BASEDIR": str(ctx.root), "CCACHE_MAXSIZE": "600M", "CMAKE_C_COMPILER_LAUNCHER": "ccache", "CMAKE_CXX_COMPILER_LAUNCHER": "ccache"})


def cargo_project(root: Path, script: str) -> Path | None:
    """The folder of the Cargo project a build's command builds, or None when it is not Cargo's."""
    m = re.search(r"\bcargo\b.*?--manifest-path[ =](\S+)", script)
    folder = root / (Path(m.group(1)).parent if m else ".")
    return folder if re.search(r"\bcargo\b", script) and (folder / "Cargo.toml").is_file() else None


def build(ctx: Context, bench: Bench, name: str, b: dict, install: bool) -> None:
    """[build.<name>]: what it downloads is standards' to get; that it compiles is the repository's."""
    if b.get("fetch"):  # a download the repository declares: tried again, and never its failure
        if not install and b.get("files") and all((ctx.root / f).exists() for f in b["files"]):
            return
        bench.step(f"download of {name}", lambda: must(ctx, b["fetch"], cwd=ctx.root))
    script = b.get("script", "")
    if not script:
        return
    ctx = replace(ctx, container=ctx.suite.builds_in)
    cargo = cargo_project(ctx.root, script)
    if cargo:
        there = replace(ctx, dir=cargo)
        if install:
            bench.step("Rust toolchain", lambda: rust(there))
            target = re.search(r"\b\w+-unknown-linux-musl\b", script)
            if target:
                bench.step("musl", lambda: musl(there, target[0]))
        bench.step("crates", lambda: crates(there))
    done = ctx.shell(script, cwd=ctx.root)
    if not done.ok:
        raise Theirs(f"{name} does not build", shell.tail(done.output, 80, 8000), script)
    for f in b.get("files", []):
        if not (ctx.root / f).exists():
            raise Theirs(f"the build of {name} did not make {f}", shell.tail(done.output), script)


def musl(ctx: Context, target: str) -> None:
    """What a static Linux program is linked with, and the C compiler of the crates that bring C."""
    must(ctx, f"rustup target add {target}")
    if shutil.which("apt-get") and not shutil.which("musl-gcc"):
        must(ctx, "sudo apt-get update -qq && sudo apt-get install -y -qq musl-tools", limit=600)


def release_files(ctx: Context, bench: Bench, install: bool) -> None:
    """The files a release of this commit would have, for this machine, in dist/: what a suite installs."""
    arch = release.host_arch()
    if (ctx.root / "Cargo.toml").is_file():
        there = replace(ctx, dir=ctx.root)
        if install:
            bench.step("Rust toolchain", lambda: rust(there))
            bench.step("musl", lambda: musl(there, release.TARGETS[arch]))
        bench.step("crates", lambda: crates(there))
    out = ctx.root / "dist"
    shutil.rmtree(out, ignore_errors=True)
    version = release.manifest_version(ctx.root) or "0.0.0"
    try:
        release.build(ctx.root, ctx.suite.release, version, arch, out, stamped=False)
        release.collect(ctx.root, ctx.suite.release, f"v{version}", out)
    except release.Refused as e:
        raise Theirs("the release's files cannot be made", str(e), "standards release build") from None


# ---- Node -----------------------------------------------------------------------------------------

LOCK_WRONG = re.compile(r"ERR_PNPM_OUTDATED_LOCKFILE|ERR_PNPM_LOCKFILE_CONFIG_MISMATCH|npm error code EUSAGE|are not in sync|ERR_PNPM_NO_LOCKFILE")


def workspace(ctx: Context) -> Path | None:
    """The folder of the pnpm workspace that names this project from beside it ("../tests/web")."""
    for f in ctx.root.glob("*/pnpm-workspace.yaml"):
        for path in re.findall(r"""^\s*-\s+["']?([^"'\s#]+)""", f.read_text(), re.M):
            if "*" not in path and (f.parent / path).resolve() == ctx.dir.resolve():
                return f.parent
    return None


def node(ctx: Context, bench: Bench, install: bool) -> None:
    pnpm = next((d for d in (ctx.dir, ctx.root) if (d / "pnpm-lock.yaml").is_file()), None) or workspace(ctx)
    home = pnpm or ctx.dir
    if not (home / "package.json").is_file():
        return  # plain scripts, nothing to install
    package = json.loads((home / "package.json").read_text())
    ctx.env.setdefault("PATH", os.environ.get("PATH", ""))
    if pnpm and install:
        wanted = (re.match(r"pnpm@([\w.-]+)", package.get("packageManager", "")) or [None, "latest"])[1]
        bin_ = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"pnpm-{wanted}"
        if not (bin_ / "node_modules/.bin/pnpm").exists():
            bench.step(f"pnpm {wanted}", lambda: must(ctx, f"npm install --silent --no-audit --no-fund --prefix {bin_} pnpm@{wanted}", cwd=ctx.root))
        # pnpm 12's own `pnpm` is a script without a first line until its install step puts the program in
        # its place: a shell runs it, and a program that starts it (turbo) cannot. The program itself first.
        real = [p.parent for p in sorted((bin_ / "node_modules/@pnpm").glob("exe.*/pnpm")) if os.access(p, os.X_OK) and shell.run([str(p), "--version"], ctx.root, limit=30).ok]
        ctx.env["PATH"] = os.pathsep.join([*map(str, real[:1]), str(bin_ / "node_modules/.bin"), ctx.env["PATH"]])
    if not install and (home / "node_modules").is_dir():
        return
    if not (home / "package-lock.json").is_file() and not pnpm:
        if {**package.get("dependencies", {}), **package.get("devDependencies", {})}:
            raise Theirs("package.json has dependencies and no lockfile", "", "npm install")
        return
    command = "pnpm install --frozen-lockfile --prefer-offline" if pnpm else "npm ci --no-audit --no-fund --prefer-offline"

    def work():
        done = ctx.shell(command, cwd=home, limit=900)
        if done.ok:
            return
        if LOCK_WRONG.search(done.output):
            raise Theirs("the lockfile does not match package.json", shell.tail(done.output), "pnpm install" if pnpm else "npm install")
        raise Failed(shell.tail(done.output, 30, 3000))

    bench.step("JavaScript packages", work)
    if ctx.suite.runner == "package-scripts" and any((ctx.dir / n).is_file() for n in ("wrangler.jsonc", "wrangler.toml")):
        bench.step("wrangler", lambda: must(ctx, "npx --yes wrangler@4 --version", limit=300))


def engines(ctx: Context) -> list[str]:
    """The browsers a Playwright suite uses: the ones it names, else the ones its configuration does."""
    named = sorted({d.partition(":")[2] for d in ctx.suite.devices if d.startswith("browser:")})
    if named:
        return named
    text = "".join(p.read_text(errors="replace") for p in {*ctx.dir.glob("playwright*.config.*"), *ctx.dir.glob("tests/*.config.*")})
    used = {"webkit": r"webkit|Safari|iPhone|iPad", "firefox": r"firefox|Firefox", "chromium": r"chromium|Chrome|Edge|Pixel|Galaxy"}
    return sorted(n for n, words in used.items() if re.search(words, text)) or ["chromium"]


def browsers(ctx: Context, bench: Bench, install: bool) -> None:
    if install:
        names = engines(ctx)
        bench.step(f"browsers ({', '.join(names)})", lambda: must(ctx, f"npx playwright install --with-deps {' '.join(names)}", limit=900))


# ---- Rust, Python ---------------------------------------------------------------------------------


def rust(ctx: Context) -> None:
    pinned = any((d / n).is_file() for d in (ctx.dir, ctx.root) for n in ("rust-toolchain.toml", "rust-toolchain"))
    if pinned:
        must(ctx, "rustup show active-toolchain || rustup toolchain install")
        must(ctx, "rustup component add rustfmt clippy")
    else:
        must(ctx, "rustup toolchain install stable --profile minimal -c rustfmt,clippy && rustup default stable")
    if ctx.suite.runner == "rust-lint":
        for version in sorted(set(re.findall(r'^rust-version\s*=\s*"([\d.]+)"', "\n".join(p.read_text() for p in [ctx.dir / "Cargo.toml", *ctx.dir.glob("crates/*/Cargo.toml"), *ctx.dir.glob("*/Cargo.toml")] if p.is_file()), re.M))):
            must(ctx, f"rustup toolchain install {version} --profile minimal --no-self-update")


def crates(ctx: Context) -> None:
    """The dependencies' code, so that no compile downloads anything."""
    locked = (ctx.dir / "Cargo.lock").is_file()
    done = ctx.shell("cargo fetch" + (" --locked" if locked else ""), limit=900)
    if done.ok:
        return
    if re.search(r"needs to be updated but --locked|cannot update the lock file", done.output):
        raise Theirs("Cargo.lock does not match Cargo.toml", shell.tail(done.output), "cargo update --workspace")
    if re.search(r"candidate versions found which didn't match", done.output):  # (the registry answered, and has no such version: waiting makes none)
        raise Theirs("Cargo.toml asks for a version nobody has published", shell.tail(done.output), "cargo fetch")
    if re.search(r"failed to parse manifest|failed to load manifest|invalid type|no matching package named", done.output):
        raise Theirs("Cargo cannot read the manifest", shell.tail(done.output), "cargo metadata")
    raise Failed(shell.tail(done.output, 30, 3000))


def modules(ctx: Context) -> None:
    done = ctx.shell("go mod download", limit=600)
    if done.ok:
        return
    if re.search(r"go: errors parsing|invalid version|unknown revision|checksum mismatch|missing go.sum", done.output):
        raise Theirs("go.mod names what cannot be had", shell.tail(done.output), "go mod tidy")
    raise Failed(shell.tail(done.output, 30, 3000))


GO_TOOLS = {
    "secrets": {"gitleaks": "github.com/zricethezav/gitleaks/v8@v8.30.1"},
    "go-lint": {"golangci-lint": "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.15.0", "deadcode": "golang.org/x/tools/cmd/deadcode@v0.53.0"},
    "go-vuln": {"govulncheck": "golang.org/x/vuln/cmd/govulncheck@v1.10.0"},
}


def go_tool(ctx: Context, name: str, module: str) -> None:
    """Built from its source at a fixed version: the module's checksum is Go's to verify. With the
    repository's Go or a newer one, when the tool asks for it: whatever the runner was told to use."""
    bin_ = Path(os.environ.get("RUNNER_TEMP") or Path.home() / ".cache") / "standards-bin"
    if not (bin_ / name).exists():
        ours = ctx.shell("go env GOVERSION", limit=60).output.strip() if (ctx.dir / "go.mod").is_file() else ""
        must(ctx, f"go install {module}", cwd=ctx.root, env={"GOBIN": str(bin_), "GOTOOLCHAIN": f"{ours}+auto" if ours.startswith("go1") else "auto"}, limit=900)
    ctx.env["PATH"] = f"{bin_}{os.pathsep}{ctx.env.get('PATH', os.environ.get('PATH', ''))}"


def python(ctx: Context) -> None:
    pip = f"{sys.executable} -m pip install --quiet --disable-pip-version-check --break-system-packages"
    if ctx.suite.runner == "ruff":
        must(ctx, f"{pip} ruff")
        return
    files = [f for f in ("requirements-dev.txt", "requirements.txt", "tests/requirements.txt") if (ctx.dir / f).is_file()]
    must(ctx, f"{pip} pytest {' '.join('-r ' + f for f in files)}")


# ---- Services -------------------------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# What a suite may name instead of a compose file: its image, its port, how it says that it is ready, and
# the address the tests read. Nothing in them is worth a real password.
NAMED = {
    "postgres": ("postgres:17", 5432, {"POSTGRES_PASSWORD": "test", "POSTGRES_USER": "test", "POSTGRES_DB": "test"}, "pg_isready -U test -h 127.0.0.1", "DATABASE_URL", "postgres://test:test@127.0.0.1:{port}/test"),
    "mysql": ("mysql:8.4", 3306, {"MYSQL_ROOT_PASSWORD": "test", "MYSQL_USER": "test", "MYSQL_PASSWORD": "test", "MYSQL_DATABASE": "test"}, "mysqladmin ping -h 127.0.0.1 -utest -ptest --silent", "DATABASE_URL", "mysql://test:test@127.0.0.1:{port}/test"),
    "redis": ("redis:8", 6379, {}, "redis-cli ping", "REDIS_URL", "redis://127.0.0.1:{port}"),
    "mongo": ("mongo:8", 27017, {}, "mongosh --quiet --eval 1", "MONGODB_URL", "mongodb://127.0.0.1:{port}"),
}


def composed(ctx: Context) -> list[str]:
    """The suite's compose files, with the one written for the services it names (`postgres`, `redis:7`)."""
    files = [f for f in ctx.suite.services if f.endswith((".yml", ".yaml"))]
    services = {}
    for name in (f for f in ctx.suite.services if f.partition(":")[0] in NAMED):
        kind, _, tag = name.partition(":")
        image, port, env, ready, address, url = NAMED[kind]
        if f"{kind.upper()}_PORT" not in ctx.env:
            ctx.env[f"{kind.upper()}_PORT"] = str(free_port())
        at = ctx.env[f"{kind.upper()}_PORT"]
        ctx.env.setdefault(address, url.format(port=at))
        services[kind] = {"image": f"{kind}:{tag}" if tag else image, "environment": env, "ports": [f"127.0.0.1:{at}:{port}"],
                          "healthcheck": {"test": ["CMD-SHELL", ready], "interval": "1s", "timeout": "5s", "retries": 90}}
    if services:
        ours = ctx.out / "services.yml"
        ours.write_text(json.dumps({"services": services}))  # (JSON is YAML)
        files.append(str(ours))
    return files


def program(ctx: Context, bench: Bench, file: str) -> None:
    """Services a compose file cannot describe: a program of the repository's tests that answers to `up`
    (start them and wait until each answers), `env` (the variables the tests read, as `export NAME=value`)
    and `down`. That they start is standards' concern like any service's: tried again from nothing."""
    path = ctx.root / file
    down = lambda: ctx.shell([str(path), "down"], cwd=ctx.root, limit=300)

    def up():
        done = ctx.shell([str(path), "up"], cwd=ctx.root, limit=1200)
        if not done.ok:
            down()
            raise Failed(shell.tail(done.output, 60))

    bench.undo.append(down)
    bench.step("services", up)
    said = must(ctx, [str(path), "env"], cwd=ctx.root, limit=60)
    ctx.env.update({m[1]: m[2].strip("\"'") for m in re.finditer(r"(?m)^export ([A-Za-z_]\w*)=(.*)$", said.output)})


def services(ctx: Context, bench: Bench) -> None:
    """The suite's compose files, up and healthy, each on ports nobody else has.

    A port a compose file publishes as `${NAME:-5432}:5432` gets a free one through NAME, which the
    tests read too. A fixed port (`5432:5432`) is left as the file says."""
    if not shutil.which("docker"):
        raise Failed("Docker is not here")
    for f in ctx.suite.services:
        if not f.endswith((".yml", ".yaml")) and f.partition(":")[0] not in NAMED:
            program(ctx, bench, f)
    if not composed(ctx):
        return
    files = " ".join(f"-f {ctx.root / f}" for f in composed(ctx))
    project = re.sub(r"[^a-z0-9]", "", f"standards{ctx.out.name}".lower())[:40]
    for f in composed(ctx):
        for name in re.findall(r"""["'\s-](?:127\.0\.0\.1:)?\$\{([A-Z][A-Z0-9_]*)(?::?-\d+)?\}:\d+""", (ctx.root / f).read_text()):
            if name not in ctx.env and name not in os.environ:
                ctx.env[name] = str(free_port())
    fixed = [p for f in composed(ctx) for p in re.findall(r"""["'\s-](?:[\d.]+:)?(\d{4,5}):\d+["'\s\]]""", (ctx.root / f).read_text())]
    if fixed and os.environ.get("GITHUB_ACTIONS") and sys.platform == "linux":
        # A port the file fixes may lie in the range the kernel gives to outgoing connections.
        ctx.shell(f"sudo sysctl -qw net.ipv4.ip_local_reserved_ports={','.join(sorted(set(fixed)))}", limit=20)
    compose = f"docker compose -p {project} {files}"
    down = f"{compose} down -v --remove-orphans --timeout 5"
    bench.undo.append(lambda: ctx.shell(down, cwd=ctx.root, limit=120))

    bench.step("service images", lambda: must(ctx, f"{compose} pull --quiet --ignore-buildable", cwd=ctx.root))

    def up():
        done = ctx.shell(f"{compose} up -d --wait --wait-timeout 180", cwd=ctx.root, limit=600)
        if not done.ok:
            logs = ctx.shell(f"{compose} logs --no-color --tail 40", cwd=ctx.root, limit=60)
            ctx.shell(down, cwd=ctx.root, limit=120)
            raise Failed(shell.tail(done.output, 15) + "\n" + shell.tail(logs.output, 60))

    bench.step("services", up)


def service_logs(ctx: Context) -> str:
    """The end of the services' logs, for the report of a test that failed beside them."""
    if not ctx.suite.services:
        return ""
    if not composed(ctx):
        return ctx.shell("for c in $(docker ps -aq); do echo \"== $(docker inspect -f '{{.Name}}' $c)\"; docker logs --tail 60 $c 2>&1; done", cwd=ctx.root, limit=60).output if os.environ.get("GITHUB_ACTIONS") else ""
    files = " ".join(f"-f {ctx.root / f}" for f in composed(ctx))
    project = re.sub(r"[^a-z0-9]", "", f"standards{ctx.out.name}".lower())[:40]
    return ctx.shell(f"docker compose -p {project} {files} logs --no-color --tail 200", cwd=ctx.root, limit=60).output

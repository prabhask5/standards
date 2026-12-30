"""Releases (ARCHITECTURE.md § Releases): which version is next, its files, and publishing them.

The version is never written into the default branch: it is worked out from the tags, and stamped into
the manifests of the checkout that is built. The version a manifest carries is the lowest the next
release may have, which is how a major is started: raise it in the pull request that breaks something."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from .discover import image_file

KINDS = ("patch", "minor", "major", "pre")
FINAL = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
TAG = re.compile(r"^v(\d+\.\d+\.\d+)(-[0-9A-Za-z.]+)?$")
NOT_SHIPPED = re.compile(r"^(tests|docs|\.github|\.githooks|\.claude|scripts)/|(^|/)[^/]*\.md$|^(LICENSE|\.gitignore|budgets\.toml|deny\.toml|clippy\.toml|rustfmt\.toml)$")
TARGETS = {"amd64": "x86_64-unknown-linux-musl", "arm64": "aarch64-unknown-linux-musl"}
RUNNERS = {"amd64": "ubuntu-24.04", "arm64": "ubuntu-24.04-arm"}


class Refused(Exception):
    """A release that cannot be made, said to whoever asked for it."""


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True).stdout.strip()


def numbers(v: str) -> tuple[int, int, int]:
    return tuple(int(x) for x in v.split("-")[0].split("."))  # type: ignore[return-value]


# ---- the version ----------------------------------------------------------------------------------


def manifest_version(root: Path) -> str | None:
    """The version the repository's manifest carries: Cargo's workspace or package, or npm's."""
    try:
        cargo = tomllib.loads((root / "Cargo.toml").read_text())
        for table in (cargo.get("workspace", {}).get("package", {}), cargo.get("package", {})):
            if isinstance(table.get("version"), str):
                return table["version"]
    except (OSError, tomllib.TOMLDecodeError):
        pass
    try:
        return json.loads((root / "package.json").read_text()).get("version")
    except (OSError, ValueError):
        return None


def last(root: Path) -> str | None:
    """The final release this commit comes after: the nearest one in its history, not the highest number.
    A repository that began to count again has higher numbers behind it, and after a major that a button
    made the manifest still says the one before."""
    for line in _git(root, "log", "--topo-order", "--simplify-by-decoration", "--decorate=full", "--format=%D", "HEAD").split("\n"):
        here = [t for ref in line.split(", ") if FINAL.match(t := ref.removeprefix("tag: refs/tags/"))]
        if here:
            return max((t[1:] for t in here), key=numbers)
    return None


def free(root: Path, version: str, kind: str) -> str:
    """The version, or the next one no tag has: a tag and a published crate are for ever. Its major stays,
    also where that was used in an earlier count: it is the one that was asked for."""
    used = {t[1:] for t in _git(root, "tag", "--list", "v*").split() if FINAL.match(t)}
    while version in used:
        version = bumped(version, "patch" if kind == "patch" else "minor")
    return version


def bumped(version: str, kind: str) -> str:
    a, b, c = numbers(version)
    return {"patch": f"{a}.{b}.{c + 1}", "major": f"{a + 1}.0.0"}.get(kind, f"{a}.{b + 1}.0")


def shipped(root: Path, since: str) -> list[str]:
    """The files changed since a release that go into one."""
    return [f for f in _git(root, "diff", "--name-only", f"v{since}", "HEAD").split("\n") if f and not NOT_SHIPPED.search(f)]


def wanted(root: Path, release: dict, mode: str, kind: str | None = None, ref: str = "", under_way: list[str] = ()) -> dict:
    """The release a run makes, or {}: {version, tag, last, pre, commit}. A tag somebody pushed is
    released as it is; `when = "merge"` releases what a merge changed; else one is asked for. `under_way`
    is the kinds of the releases that others are making now: their numbers are theirs."""
    if not release:
        return {}
    tag = re.fullmatch(r"refs/tags/(.+)", ref or "")
    commit = _git(root, "rev-parse", "HEAD")
    if tag:
        m = TAG.match(tag[1])
        return {"version": tag[1][1:], "tag": tag[1], "last": last_before(root, tag[1]), "pre": bool(m[2]), "commit": commit} if m else {}
    if mode == "main" and release.get("when") == "merge":
        kind = "minor"
    elif mode != "release" or not kind:
        return {}
    if kind not in KINDS:
        raise Refused(f"a release is one of {', '.join(KINDS)}, not {kind!r}")
    floor = release.get("version") or manifest_version(root)
    before = last(root)
    if mode == "main":
        if not before:
            return {}  # the first release is asked for
        if not shipped(root, before):
            return {}
    from_ = before
    for other in under_way if before else ():
        from_ = bumped(from_, other)
    version = bumped(from_, kind) if from_ else (floor or "0.1.0")
    if floor and numbers(floor) > numbers(version):
        version = floor.split("-")[0]
    version = free(root, version, kind)
    if kind == "pre":
        n = max([int(m[1]) for t in _git(root, "tag", "--list", f"v{version}-rc.*").split() if (m := re.search(r"-rc\.(\d+)$", t))] or [0])
        version = f"{version}-rc.{n + 1}"
    return {"version": version, "tag": f"v{version}", "last": before, "pre": kind == "pre", "commit": commit}


RELEASES = re.compile(r"^Release \((\w+)\)$")  # what templates/ci.yml calls a run that was asked for


def under_way(runs: list[dict], me: int, when: str, planned) -> list[str]:
    """The kinds of the releases that runs of now make beside this one. Of two that begin together the
    older run is first; one that has `planned` already has its number, whichever is older."""
    out = []
    for r in sorted(runs, key=lambda r: r["id"]):
        asked = RELEASES.match(r.get("display_title") or "")
        kind = asked[1] if asked else "minor" if when == "merge" and r.get("event") == "push" else None
        if kind in KINDS and r["id"] != me and (r["id"] < me or planned(r["id"])):
            out.append(kind)
    return out


def last_before(root: Path, tag: str) -> str | None:
    known = [t[1:] for t in _git(root, "tag", "--list", "v*", "--merged", "HEAD").split() if FINAL.match(t) and t != tag and numbers(t[1:]) < numbers(tag[1:])]
    return max(known, key=numbers, default=None)


# ---- the files ------------------------------------------------------------------------------------


def packages(root: Path) -> list[dict]:
    done = subprocess.run(["cargo", "metadata", "--no-deps", "--format-version", "1"], cwd=root, capture_output=True, text=True)
    return json.loads(done.stdout)["packages"] if done.returncode == 0 else []


def stamp(root: Path, version: str, crates: dict[str, str] | None = None) -> None:
    """The version, written into the checkout's Cargo manifests and lockfile. `crates` is what the crates
    of the repository are published as: a crate that needs another names that version."""
    if not (root / "Cargo.toml").is_file():
        return
    ours = {p["name"]: Path(p["manifest_path"]) for p in packages(root)}
    crates = crates or {}
    for file in dict.fromkeys([root / "Cargo.toml", *ours.values()]):
        out, table, name = [], "", next((n for n, p in ours.items() if p == file), None)
        for line in file.read_text().split("\n"):
            t = re.match(r"^\[([^\]]+)\]", line)
            table = t[1] if t else table
            if table in ("package", "workspace.package") and re.match(r'^version\s*=\s*"', line):
                own = crates.get(name or "", version) if table == "package" else version
                line = re.sub(r'"[^"]*"', f'"{own}"', line, count=1)
            dep = re.match(r"^([\w-]+)\s*=\s*\{.*\bpath\s*=", line)
            if dep and "dependencies" in table and dep[1] in ours:
                line = re.sub(r'(\bversion\s*=\s*)"[^"]*"', rf'\1"{crates.get(dep[1], version)}"', line)
            out.append(line)
        file.write_text("\n".join(out))
    # Only the repository's own entries change. A machine that has built nothing yet has no index to
    # look the others up in, and gets it first.
    lock = ["cargo", "update", "--workspace", "--quiet"]
    if subprocess.run([*lock, "--offline"], cwd=root, capture_output=True).returncode:
        _run(root, lock)


def host_arch() -> str:
    return {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(os.uname().machine, "amd64")


def _run(root: Path, command: list[str], **env: str) -> None:
    print("$ " + " ".join(command), flush=True)
    done = subprocess.run(command, cwd=root, env={**os.environ, **env})
    if done.returncode:
        raise Refused(f"`{' '.join(command)}` ended with {done.returncode}")


def compile_(root: Path, release: dict, version: str, arch: str) -> dict[str, Path]:
    """Each of the release's programs, static, for one architecture: Go's from cmd/<name>, else Cargo's
    binary of that name."""
    target, out, cargo = TARGETS[arch], {}, []
    bins = {t["name"]: p["name"] for p in packages(root) for t in p["targets"] if "bin" in t["kind"]} if (root / "Cargo.toml").is_file() else {}
    for name in release.get("binaries", []):
        if (root / "cmd" / name).is_dir():
            made = root / "target" / "release-go" / arch / name
            _run(root, ["go", "build", "-trimpath", "-ldflags", f"-s -w -X main.version={version}", "-o", str(made), f"./cmd/{name}"], CGO_ENABLED="0", GOOS="linux", GOARCH=arch)
            out[name] = made
        elif name in bins:
            cargo.append(name)
            out[name] = root / "target" / target / "release" / name
        else:
            raise Refused(f"release.binaries: there is neither cmd/{name} nor a Cargo binary {name}")
    if cargo:
        _run(root, ["rustup", "target", "add", target])
        _run(root, ["cargo", "build", "--release", "--locked", "--target", target, *[x for n in cargo for x in ("-p", bins[n])]], RUSTFLAGS="")
    for name, path in out.items():
        said = subprocess.run(["file", "-b", str(path)], capture_output=True, text=True).stdout
        if said and not re.search(r"statically linked|static-pie linked", said):
            raise Refused(f"{name} is not a static program: {said.strip()}")
    return out


def program(root: Path, name: str) -> Path:
    """Where `build` left one of the release's programs for this machine."""
    arch = host_arch()
    cargo = root / "target" / TARGETS[arch] / "release" / name
    return cargo if cargo.is_file() else root / "target" / "release-go" / arch / name


def _add(tar: tarfile.TarFile, path: Path, name: str) -> None:
    info = tar.gettarinfo(str(path), name)
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    if path.is_dir():
        tar.addfile(info)
        for child in sorted(path.iterdir()):
            _add(tar, child, f"{name}/{child.name}")
        return
    with path.open("rb") as f:
        tar.addfile(info, f)


def build(root: Path, release: dict, version: str, arch: str, out: Path, stamped: bool = True) -> list[Path]:
    """The release's files for one architecture, in `out`."""
    out.mkdir(parents=True, exist_ok=True)
    if stamped:
        stamp(root, version)
    made, target, files = compile_(root, release, version, arch), TARGETS[arch], []
    if stamped and arch == host_arch():
        for name, path in made.items():  # (a program without --version says nothing, and that is fine)
            said = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            if said.returncode == 0 and version not in said.stdout + said.stderr:
                raise Refused(f"`{name} --version` says {(said.stdout + said.stderr).strip()[:100]!r}, not {version}")
    named = {k.format(arch=arch, target=target, version=version): v for k, v in release.get("files", {}).items()}
    for name, binary in named.items():
        if name.endswith(".sha256"):
            continue  # of the file it is named after, below
        to = out / name
        if name.endswith(".tar.gz"):
            with tarfile.open(to, "w:gz") as tar:
                _add(tar, made[binary], binary)
        else:
            shutil.copyfile(made[binary], to)
            to.chmod(0o755)
        files.append(to)
    for name in release.get("mac", []) if arch == "amd64" else []:  # (one of the two builds them; Go signs them as a Mac asks)
        to = out / f"{name}-darwin-arm64"
        _run(root, ["go", "build", "-trimpath", "-ldflags", f"-s -w -X main.version={version}", "-o", str(to.resolve()), f"./cmd/{name}"], CGO_ENABLED="0", GOOS="darwin", GOARCH="arm64")
        files.append(to)
    if not named:
        for binary, path in made.items():
            folder = f"{binary}-{version}-{target}"
            to = out / f"{folder}.tar.gz"
            with tarfile.open(to, "w:gz") as tar:
                _add(tar, path, f"{folder}/{binary}")
                for extra in release.get("include", ["README.md", "LICENSE"]):
                    _add(tar, root / extra, f"{folder}/{Path(extra).name}")
            files.append(to)
    if release.get("run") and arch == "amd64":  # (what it makes is of no architecture)
        there = set(out.iterdir())
        _run(root, ["bash", "-euo", "pipefail", "-c", release["run"]], OUT=str(out.resolve()), VERSION=version)
        new = sorted(p for p in out.iterdir() if p.is_file() and p not in there and p.name != "SHA256SUMS")
        if not new:
            raise Refused(f"release.run made no file in $OUT: `{release['run']}`")
        files += new
    for name in named:
        if name.endswith(".sha256"):
            of = out / name.removesuffix(".sha256")
            (out / name).write_text(f"{digest(of)}  {of.name}\n")
            files.append(out / name)
    for kind in release.get("packages", []):
        # (both read the program from where Cargo put it for the target)
        _run(root, ["cargo", "deb", "--no-build", "--no-strip", "--target", target, "--output", f"{out}/"] if kind == "deb" else ["cargo", "generate-rpm", "--target", target, "--output", f"{out}/"])
        files += sorted(out.glob(f"*.{kind}"))
    return files


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while part := f.read(1 << 20):
            h.update(part)
    return h.hexdigest()


def collect(root: Path, release: dict, tag: str, out: Path) -> list[Path]:
    """What belongs to no architecture: the installer, knowing its release, and the sums of everything."""
    installer = release.get("installer")
    if installer:
        text = (root / installer).read_text()
        if re.search(r"(?m)^VERSION=''$", text):  # an installer that has no such line asks for the latest
            text = re.sub(r"(?m)^VERSION=''$", f"VERSION='{tag}'", text)
        to = out / Path(installer).name
        to.write_text(text)
        to.chmod(0o644)
    files = sorted(p for p in out.iterdir() if p.is_file() and p.name != "SHA256SUMS")
    (out / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.name}\n" for p in files))
    return [*files, out / "SHA256SUMS"]


def like(name: str, version: str) -> str:
    """A file's name without its version, to compare two releases' files."""
    return name.replace(version, "<version>")


def missing(files: list[Path], version: str, before: list[str], last_version: str) -> list[str]:
    """The files of the last release that this one lacks: installers and updaters look for them by name."""
    have = {like(p.name, version) for p in files}
    return sorted(n for n in before if like(n, last_version) not in have)


def declared(release: dict, version: str, name: str) -> bool:
    """Whether `[release]` says a release of this version has a file of this name. A package's name is its crate's,
    so of packages the kind is what is said."""
    names = {"SHA256SUMS", Path(release.get("installer") or "").name}
    if release.get("binaries"):
        for arch, target in TARGETS.items():
            names |= {k.format(arch=arch, target=target, version=version) for k in release.get("files", {})} or {f"{b}-{version}-{target}.tar.gz" for b in release["binaries"]}
        names |= {f"{n}-darwin-arm64" for n in release.get("mac", [])}
    return name in names or name.rpartition(".")[2] in release.get("packages", [])


def dropped(root: Path, release: dict, last_version: str, gone: list[str]) -> list[str]:
    """Those of the files `gone` that are gone on purpose: tests/ci.toml said of them at the last release, and does
    not any more."""
    try:
        before = tomllib.loads(_git(root, "show", f"v{last_version}:tests/ci.toml")).get("release", {})
        return [n for n in gone if declared(before, last_version, n) and not declared(release, last_version, n)]
    except (tomllib.TOMLDecodeError, AttributeError, KeyError, IndexError, ValueError, TypeError):
        return []  # written for another standards: nothing is known of what it said


# ---- images ---------------------------------------------------------------------------------------

REGISTRY = "ghcr.io"
PAUSE = 15  # seconds before a download or an upload that failed is tried again


def _thrice(root: Path, command: list[str]) -> None:
    """For what goes over the network: a registry that did not answer once is not the end of a release."""
    for n in range(1, 4):
        try:
            return _run(root, command)
        except Refused:
            if n == 3:
                raise
            time.sleep(PAUSE * n)


def image_jobs(release: dict) -> list[dict]:
    """Each image on a machine of each architecture's own kind."""
    return [{"image": name, "arch": arch, "runs_on": on} for name in release.get("images", {}) for arch, on in RUNNERS.items()]


def build_image(root: Path, release: dict, about: dict, name: str, arch: str, out: Path) -> Path:
    """One image for one architecture as a file, built as the suite `image` builds it (its image.toml says from
    where), and told its version. Nothing of it is public yet."""
    folder = root / release["images"][name]
    file = image_file(folder)
    conf = tomllib.loads((folder / file).read_text()) if file else {}
    stamp(root, about["version"])
    out.mkdir(parents=True, exist_ok=True)
    made = out / f"{name}-{arch}.tar"
    labels = {"version": about["version"], "revision": about["commit"]}
    if repo := os.environ.get("GITHUB_REPOSITORY"):  # (what ties a package to its repository, and shows its README)
        labels["source"] = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}"
    _thrice(folder, ["docker", "buildx", "build", "--platform", f"linux/{arch}", "--build-arg", f"VERSION={about['version']}",
                     "--provenance=false", "--sbom=false", *[x for k, v in labels.items() for x in ("--label", f"org.opencontainers.image.{k}={v}")],
                     *(["--target", conf["target"]] if "target" in conf else []), "--output", f"type=oci,dest={made}", "-f", "Dockerfile", conf.get("context", ".")])
    return made


def join(archives: dict[str, Path], to: Path) -> str:
    """One image of several architectures out of an archive of each, as a folder in OCI's layout. Returns its digest."""
    blobs = to / "blobs" / "sha256"
    blobs.mkdir(parents=True)
    manifests = []
    for arch, archive in sorted(archives.items()):
        with tarfile.open(archive) as tar:
            index = json.load(tar.extractfile("index.json"))
            for member in tar:
                if member.isfile() and re.fullmatch(r"blobs/sha256/[0-9a-f]{64}", member.name):
                    with tar.extractfile(member) as f, (blobs / Path(member.name).name).open("wb") as g:
                        shutil.copyfileobj(f, g)
        if len(index["manifests"]) != 1:
            raise Refused(f"{archive.name} holds {len(index['manifests'])} images, not one")
        one = index["manifests"][0]
        manifests.append({"mediaType": one["mediaType"], "digest": one["digest"], "size": one["size"], "platform": {"os": "linux", "architecture": arch}})
    kind = "application/vnd.oci.image.index.v1+json"
    whole = json.dumps({"schemaVersion": 2, "mediaType": kind, "manifests": manifests}).encode()
    sha = hashlib.sha256(whole).hexdigest()
    (blobs / sha).write_bytes(whole)
    (to / "oci-layout").write_text('{"imageLayoutVersion": "1.0.0"}')
    (to / "index.json").write_text(json.dumps({"schemaVersion": 2, "manifests": [{"mediaType": kind, "digest": f"sha256:{sha}", "size": len(whole)}]}))
    return f"sha256:{sha}"


def push_images(root: Path, release: dict, about: dict, owner: str, archives: Path) -> dict[str, str]:
    """Every image under its version, and the digest of each. `latest` stays where it is until the release is public."""
    out = {}
    for name in release.get("images", {}):
        of = {arch: archives / f"{name}-{arch}.tar" for arch in RUNNERS}
        if lost := [f.name for f in of.values() if not f.is_file()]:
            raise Refused(f"the image {name} was not built: {', '.join(lost)}")
        with tempfile.TemporaryDirectory() as d:
            image = f"{REGISTRY}/{owner.lower()}/{name}"
            out[image] = join(of, Path(d) / "image")
            _thrice(root, ["skopeo", "copy", "--all", "--preserve-digests", f"oci:{d}/image", f"docker://{image}:{about['version']}"])
    return out


def latest_images(root: Path, release: dict, about: dict, owner: str) -> None:
    for name in release.get("images", {}):
        image = f"docker://{REGISTRY}/{owner.lower()}/{name}"
        _thrice(root, ["skopeo", "copy", "--all", "--preserve-digests", f"{image}:{about['version']}", f"{image}:latest"])


# ---- crates.io ------------------------------------------------------------------------------------

INDEX = "https://index.crates.io"


def published(crate: str, index: str = INDEX) -> list[str]:
    """The versions crates.io has of a crate, oldest first."""
    n = crate.lower()
    path = f"{len(n)}/{n}" if len(n) < 3 else f"3/{n[0]}/{n}" if len(n) == 3 else f"{n[:2]}/{n[2:4]}/{n}"
    for n_try in range(4):
        try:
            with urllib.request.urlopen(f"{index}/{path}", timeout=30) as r:
                return [d["vers"] for line in r.read().decode().splitlines() if (d := json.loads(line)) and not d.get("yanked")]
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 451):
                return []
            error = e
        except OSError as e:
            error = e
        time.sleep(5 * (n_try + 1))
    raise Refused(f"crates.io's index did not answer: {error}")


def crates(root: Path, release: dict, version: str, index: str = INDEX) -> tuple[list[str], dict[str, str]]:
    """The crates this release publishes, and the version each crate of the release has afterwards. One
    whose files did not change since it was last published is not published again, unless one it needs is."""
    ours = {p["name"]: p for p in packages(root)}
    names, new, now = release.get("crates", []), [], {}
    for name in names:
        if name not in ours:
            raise Refused(f"release.crates: no crate {name} here")
        have = [v for v in published(name, index) if FINAL.match(f"v{v}")]
        latest = max(have, key=numbers, default=None)
        if version in have:
            now[name] = version  # a release that goes on where it stopped
            continue
        folder = os.path.relpath(Path(ours[name]["manifest_path"]).parent, root.resolve())
        tag = next((t for t in (f"v{latest}", f"crates-v{latest}") if latest and _git(root, "tag", "--list", t)), None)
        needs = {d["name"] for d in ours[name]["dependencies"] if d.get("kind") in (None, "build")} & set(new)
        same = tag and not needs and subprocess.run(["git", "diff", "--quiet", tag, "HEAD", "--", folder], cwd=root).returncode == 0
        if same:
            now[name] = latest
        else:
            new.append(name)
            now[name] = version
    return new, now


def rehearsed() -> str:
    """Newer than anything on crates.io, and another one each time: cargo never looks again at a crate of a
    version it has built, and the last rehearsal's builds and packs lie in the caches."""
    return f"9999.0.{time.time_ns() // 1_000_000}"


def rehearse(root: Path, release: dict) -> None:
    """Publishes the crates as far as it goes without publishing: packed, and each built from its pack.
    In a copy of the checkout, with a version nobody published: with the one in the manifests, a crate
    is built against the last published version of another, which lacks what this change adds to it."""
    names = release.get("crates", [])
    if not names:
        return
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True, check=True).stdout
    with tempfile.TemporaryDirectory(prefix="standards-crates-") as d:
        copy = Path(d)
        for name in filter(None, listed.split("\0")):
            if (root / name).is_file():
                (copy / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / name, copy / name)
        stamp(copy, rehearsed())
        for name in names:  # what the last one built of them is never used again, and the cache keeps all it finds
            for old in (root / "target/crates").glob(f"debug/*/*{re.sub('[-_]', '[-_]', name)}-*"):
                shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)
        locked = ["--locked"] if (copy / "Cargo.lock").is_file() else []
        _run(copy, ["cargo", "publish", "--dry-run", "--allow-dirty", *locked, "--target-dir", str(root / "target/crates"), *[x for n in names for x in ("-p", n)]])


def can_publish(root: Path, release: dict, version: str) -> None:
    """Before anything of the release exists: a release that says it has crates and cannot publish them would
    be out without them, and nobody would notice."""
    if not release.get("crates") or "-" in version or os.environ.get("CARGO_REGISTRY_TOKEN"):
        return
    new, _ = crates(root, release, version)
    if new:
        raise Refused(f"{', '.join(new)} cannot be published: there is no secret CARGO_REGISTRY_TOKEN. Make a token on https://crates.io/settings/tokens "
                      "(scopes publish-new and publish-update), add it on GitHub under the repository's Settings, Environments, crates-io, and run the failed jobs again. Nothing was released.")


def publish_crates(root: Path, release: dict, version: str) -> str:
    """What was published, in a sentence. A pre-release publishes none."""
    if not release.get("crates"):
        return "no crates"
    if "-" in version:
        return "a pre-release publishes no crates"
    new, now = crates(root, release, version)
    if not new:
        return "no crate changed"
    stamp(root, version, now)
    # One command: Cargo orders them by what needs what, and waits for each to be there.
    _run(root, ["cargo", "publish", "--locked", "--allow-dirty", *[x for n in new for x in ("-p", n)]])
    return "published " + ", ".join(f"{n} {version}" for n in new)


# ---- GitHub ---------------------------------------------------------------------------------------


def _gh(*args: str, ok: bool = True) -> str:
    for n in range(4):
        done = subprocess.run(["gh", *args], capture_output=True, text=True)
        if done.returncode == 0:
            return done.stdout.strip()
        if not re.search(r"HTTP 5\d\d|timeout|connection|EOF", done.stderr, re.I):
            break
        time.sleep(5 * (n + 1))
    if ok:
        raise Refused(f"gh {args[0]} {args[1]}: {done.stderr.strip()}")
    return ""


def draft(root: Path, release: dict, repo: str, about: dict, files: list[Path]) -> None:
    """The release with its files, not public yet. One that stopped here before is made again: it may
    have been another commit's, and nobody has seen it."""
    tag, notes = about["tag"], []
    if about.get("last"):
        before = json.loads(_gh("release", "view", f"v{about['last']}", "-R", repo, "--json", "assets", ok=False) or '{"assets": []}')
        gone = missing(files, about["version"], [a["name"] for a in before["assets"]], about["last"])
        meant = dropped(root, release, about["last"], gone)
        if set(gone) - set(meant):
            raise Refused(f"v{about['last']} had files this release lacks, and installers may look for them: {', '.join(n for n in gone if n not in meant)}")
        if meant:
            print(f"No longer in [release] of tests/ci.toml, so gone on purpose: {', '.join(meant)}")
            notes = ["--notes", f"**No longer part of a release**, since v{about['last']}: {', '.join(f'`{n}`' for n in meant)}."]
    is_draft = json.loads(_gh("release", "view", tag, "-R", repo, "--json", "isDraft", ok=False) or "{}").get("isDraft")
    if is_draft is False:
        raise Refused(f"{tag} is released already")
    if is_draft:
        _gh("release", "delete", tag, "-R", repo, "--yes")
    _gh("release", "create", tag, "-R", repo, "--draft", "--target", about["commit"], "--title", tag, "--generate-notes", *notes,  # (these stand before the generated ones)
        *(["--notes-start-tag", f"v{about['last']}"] if about.get("last") else []), *(["--prerelease"] if about["pre"] else []))
    _gh("release", "upload", tag, "-R", repo, "--clobber", *map(str, files))


def publish(repo: str, about: dict, files: list[Path]) -> bool:
    """Public, and then looked at as a stranger sees it. Says whether it is the latest release."""
    tag = about["tag"]
    # Two releases can be made at once, and the one of the newer commit is the latest whichever ends last.
    latest = json.loads(_gh("release", "view", "-R", repo, "--json", "tagName", ok=False) or "{}").get("tagName")
    newer = latest and _gh("api", f"repos/{repo}/compare/{about['commit']}...{latest}", "--jq", ".status", ok=False) == "ahead"
    _gh("release", "edit", tag, "-R", repo, "--draft=false", *(["--prerelease"] if about["pre"] else ["--latest=false"] if newer else ["--latest"]))
    with tempfile.TemporaryDirectory() as d:
        _gh("release", "download", tag, "-R", repo, "-D", d)
        wrong = [p.name for p in files if not (Path(d) / p.name).is_file() or digest(Path(d) / p.name) != digest(p)]
    if wrong:
        raise Refused(f"{tag} is public, but these files are not what was built: {', '.join(wrong)}")
    return not about["pre"] and not newer



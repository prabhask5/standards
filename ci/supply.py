#!/usr/bin/env python3
"""Standards' own store of what tests download, filled every night (ARCHITECTURE.md § The supply).

    supply.py images  --store ghcr.io/OWNER/standards-supply [--ask OWNER/REPOSITORY]
    supply.py machine --store ghcr.io/OWNER/standards-supply --system fedora

`images` copies each image of Docker Hub that a test asked for lately, as the runs' records name them.
`machine` prepares a virtual machine of one system and keeps it, so that a test starts from it instead
of preparing its own. One package of GitHub's registry holds everything, a tag for each thing. Nothing
waits for it: what the store does not have, or nobody may read, is fetched from where it came from."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gateway import slug  # noqa: E402
from standards_ci import github, machines, shell  # noqa: E402
from standards_ci.providers import Failed  # noqa: E402

RUNS = 6         # of the default branch, for each repository: the last nightly is among them
TRIES = 3


def docker(*args: str, limit: float = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=limit)


def asked() -> set[str]:
    """Every image of Docker Hub that the last runs of the owner's repositories asked for by name."""
    found: set[str] = set()
    for repo in github.every("user/repos", affiliation="owner"):
        if repo["archived"] or repo["fork"]:
            continue
        name = repo["full_name"]
        called = "a private repository" if repo["private"] else name  # this log is public
        try:
            runs = github.get(f"repos/{name}/actions/workflows/ci.yml/runs", branch=repo["default_branch"], status="completed", per_page=RUNS)["workflow_runs"]
        except github.Error as e:
            if e.status != 404:
                print(f"{called}: its runs cannot be read ({e})")
            continue  # it has no CI
        for run in runs:
            try:
                kept = [a["id"] for a in github.every(f"repos/{name}/actions/runs/{run['id']}/artifacts", "artifacts", name="standards-record") if not a["expired"]]
                record = json.loads(github.artifact(name, kept[0])["record.json"])
            except github.Error as e:
                print(f"{called}: a record cannot be read ({e})")
                break
            except (IndexError, KeyError, ValueError):
                continue
            found |= {i for j in record.get("jobs", []) for i in j.get("images", [])}
    return found


def digest(ref: str) -> str:
    done = docker("buildx", "imagetools", "inspect", "--format", "{{.Manifest.Digest}}", ref, limit=120)
    return done.stdout.strip() if done.returncode == 0 else ""


def keep_images(names: set[str], store: str) -> list[str]:
    """Copy what is new or has changed, for every platform it has. Returns what could not be."""
    missed = []
    for name in sorted(names):
        image, _, tag = name.rpartition(":")
        to, source = f"{store}:{slug(image, tag)}", f"docker.io/{name}"
        now = digest(source)
        if not now and digest(to):
            print(f"= {name}, as it was: Docker Hub does not answer for it")
            continue
        if now and now == digest(to):
            print(f"= {name}")
            continue
        for n in range(TRIES):
            done = docker("buildx", "imagetools", "create", "-t", to, source)
            if done.returncode == 0:
                print(f"+ {name}")
                break
            time.sleep(20 * (n + 1))
        else:
            print(f"! {name}: {shell.tail(done.stderr, 4)}")
            missed.append(name)
    return missed


def keep_machine(system: str, store: str, work: Path, source: str) -> None:
    """Prepare a machine as a test would, and keep its disk, in a file an image of one layer holds."""
    ctx = SimpleNamespace(shell=lambda c, limit=None, **kw: shell.run(c, cwd=work, env=dict(os.environ), limit=limit, **kw), out=work)
    host = machines.Host(ctx)
    try:
        host.ready()
        machine = host.machine("supply", system)
        machine.prepare()
        file = machine.save(work)
    finally:
        host.close()
    made = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (work / "Dockerfile").write_text(f"FROM scratch\nCOPY {file.name} /machine\nLABEL {machines.MADE}={made} org.opencontainers.image.source={source}\n")
    (work / ".dockerignore").write_text(f"*\n!{file.name}\n")
    tag = f"{store}:{machines.tag(system)}"
    for n in range(TRIES):
        done = docker("buildx", "build", "--provenance=false", "-t", tag, "--push", str(work))
        if done.returncode == 0:
            print(f"+ {tag}, {file.stat().st_size // 1_000_000} MB")
            return
        time.sleep(30 * (n + 1))
    raise Failed(f"{tag} could not be pushed: {shell.tail(done.stderr, 10)}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("images", "machine"))
    ap.add_argument("--store", required=True)
    ap.add_argument("--system", choices=sorted(machines.IMAGES))
    ap.add_argument("--source", default="", help="the repository the package belongs to")
    args = ap.parse_args(argv)
    if args.what == "images":
        names = asked()
        print(f"{len(names)} images")
        missed = keep_images(names, args.store)
        return 1 if missed and len(missed) == len(names) else 0  # one image less is one night's, all of them is ours
    work = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "supply"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        keep_machine(args.system, args.store, work, args.source)
    except Failed as e:
        print(f"{args.system} was not kept: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

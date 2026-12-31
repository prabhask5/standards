"""A copy of the framework in somebody's own standards repository (ARCHITECTURE.md § Setting it up): the pipeline, the
reconciler and what agents are told, pointed at that repository, beside the owner's settings. `standards setup` makes
the first; from then on the repository takes each new version itself (ci/update.py).

    own.py --into FOLDER --name OWNER/REPOSITORY --commit SHA --version 2026.12.29"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
ABOUT = "framework.json"
FOLDERS = ("actions", "agents", "ci", "docs", "iphone", "mac", "reconcile", "templates", "tests/fakes/machine")
FILES = ("ARCHITECTURE.md", "LICENSE", "agent-kit.toml", "defaults.toml",
         *(f".github/workflows/{x}.yml" for x in ("canary", "iphone", "machine", "nights", "reconcile", "standards")))
LAID = {"templates/own/update.yml": ".github/workflows/update.yml", "templates/own/README.md": "README.md"}
# Where a file says which repository it calls. (Links to the framework's own page, and its installer, stay as they are.)
POINTS = re.compile(r"(?:(?<=uses: )|(?<=repository: )|(?<=Ref of )|(?<=Managed by ))prabhask5/standards\b")
SETTINGS = "standard.toml"


def copied(name: str, root: Path = HERE) -> dict[str, tuple[str, str]]:
    """Every file of the copy: its mode and its text."""
    paths = [p for f in FOLDERS for p in sorted((root / f).rglob("*")) if p.is_file() and "__pycache__" not in p.parts] + [root / f for f in FILES]
    out = {}
    for p in paths:
        at = str(p.relative_to(root))
        out[at] = ("100755" if p.stat().st_mode & 0o111 else "100644", POINTS.sub(lambda _: name, p.read_text()))
    for at, to in LAID.items():
        out[to] = ("100644", (root / at).read_text().replace("OWNER/NAME", name).replace("](../../", "]("))
    return out


def about(framework: str, commit: str, version: str, files) -> str:
    return json.dumps({"from": framework, "commit": commit, "version": version, "files": sorted(files)}, indent=1) + "\n"


def write(into: Path, name: str, framework: str, commit: str, version: str, root: Path = HERE) -> None:
    """Puts this version over the one that is there: what it no longer has goes, and what is the owner's stays."""
    try:
        had = set(json.loads((into / ABOUT).read_text())["files"])
    except (OSError, ValueError, KeyError):
        had = set()
    new = copied(name, root)
    for gone in had - new.keys():
        (into / gone).unlink(missing_ok=True)
    for made in [d for f in FOLDERS for d in (into / f).rglob("__pycache__")]:  # (what Python left there would be committed)
        shutil.rmtree(made, ignore_errors=True)
    for at, (mode, text) in new.items():
        to = into / at
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(text)
        to.chmod(int(mode[-3:], 8))
    (into / ABOUT).write_text(about(framework, commit, version, new))


def first(owner: str, **more: str) -> str:
    """The settings a new one begins with."""
    lines = [f"# What is {owner}'s own, over what the framework says (defaults.toml). `standards settings` changes it with questions,",
             "# the dashboard with switches; both write it here.", f'owner = "{owner}"', ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for x in ("into", "name", "commit", "version"):
        ap.add_argument(f"--{x}", required=True)
    ap.add_argument("--framework", default="prabhask5/standards")
    a = ap.parse_args()
    write(Path(a.into), a.name, a.framework, a.commit, a.version)
    return 0


if __name__ == "__main__":
    sys.exit(main())

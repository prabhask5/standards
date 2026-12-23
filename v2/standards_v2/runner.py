"""What the workflow has to know about a job to prepare its runner (actions/job): which toolchain files
to read, what to cache and under which key, which tools to install. All worked out here from the
repository; a repository says none of it."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from .providers import GO, NODE, RUST

TOOLS = {"nextest": "cargo-nextest@0.9.154", "cargo-deny": "cargo-deny@0.22.1"}
NODE_FILES = (".node-version", ".nvmrc", ".tool-versions")
LOCKS = {"node": ("package-lock.json", "pnpm-lock.yaml"), "rust": ("Cargo.lock", "Cargo.toml", "rust-toolchain.toml", "rust-toolchain"), "go": ("go.sum", "go.mod")}
PATHS = {"node": ["~/.npm", "~/.local/share/pnpm/store"], "go": ["~/go/pkg/mod", "~/.cache/go-build"],
         "rust": ["~/.cargo/registry/index", "~/.cargo/registry/cache", "~/.cargo/git/db"]}


def _rel(root: Path, folder: str, names: tuple[str, ...]) -> str:
    """The first of these files in the project's folder, else at the repository's root."""
    for d in (folder, "."):
        for n in names:
            if (root / d / n).is_file():
                return n if d == "." else f"{d}/{n}"
    return ""


def language(root: Path, job: dict) -> str:
    runner = job["runner"]
    if runner in NODE:
        return "node"
    if runner in RUST:
        return "rust"
    if runner in GO:
        return "go"
    if runner in ("generated", "command"):  # the repository's own tooling: whatever its manifests show
        return next((lang for lang, f in (("node", "package.json"), ("rust", "Cargo.toml"), ("go", "go.mod")) if (root / job["dir"] / f).is_file()), "")
    return ""


def entry(root: Path, job: dict, today: date | None = None) -> dict:
    """The job's entry of the workflow's matrix."""
    lang, folder = language(root, job), job["dir"]
    node = (_rel(root, folder, NODE_FILES) or _rel(root, folder, ("package.json",))) if lang == "node" else ""
    go = _rel(root, folder, ("go.mod",)) if lang == "go" else ""
    paths = list(PATHS.get(lang, []))
    if lang == "rust":
        paths.append("target" if folder == "." else f"{folder}/target")
    if job["runner"] == "playwright":
        paths.append("~/.cache/ms-playwright")
    if job["runner"] == "secrets":
        paths = PATHS["go"]
    h = hashlib.sha256()
    for n in LOCKS.get(lang, ()):
        f = root / folder / n
        h.update(f.read_bytes() if f.is_file() else b"-")
    # By the week too: compiled code goes stale while its lockfile stays the same.
    week = "w".join(str(x) for x in (today or date.today()).isocalendar()[:2])
    return {"id": job["id"], "tier": job["tier"], "runs_on": job["runs_on"], "node": node, "go": go,
            "tools": TOOLS.get(job["runner"], ""), "docker": job["runner"] == "image" or bool(job["services"]) or bool(job["machines"]),
            "cache": f"{h.hexdigest()[:16]}-{week}" if paths else "", "cache_paths": "\n".join(paths), "minutes": job["limit_s"] // 60 + 15}

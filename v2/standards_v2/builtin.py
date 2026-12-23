"""The checks every repository gets without a word (docs/v2/spec.md § 3.4): hygiene, links, pinned
actions, and that no test file is left out of CI. Pure functions of a checkout."""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

BIG = 2_000_000  # bytes
STRAY = ("*.orig", "*.rej", "*.swp", "*~", ".DS_Store", "Thumbs.db", "npm-debug.log*", "*.pyc", "nohup.out")
TEST_FILES = ("*.test.*", "*.spec.*", "*_test.go", "test_*.py", "*_test.py", "*_test.cpp", "*_test.cc")
LANGUAGE = {".go": ("go",), ".py": ("pytest", "unittest"), ".rs": ("nextest",), ".cpp": ("ctest",), ".cc": ("ctest",),
            ".ts": ("vitest", "jest", "node-test", "playwright"), ".tsx": ("vitest", "jest", "playwright"), ".js": ("vitest", "jest", "node-test", "playwright"),
            ".mjs": ("node-test", "vitest", "jest", "playwright"), ".cjs": ("node-test", "vitest", "jest"), ".mts": ("node-test", "vitest"), ".jsx": ("vitest", "jest")}


@dataclass
class Finding:
    message: str
    file: str | None = None
    line: int | None = None


def tracked(root: Path) -> list[str]:
    got = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True)
    return sorted(x for x in got.stdout.split("\0") if x and (root / x).is_file())


def settings(root: Path) -> dict:
    """[hygiene] of tests/ci.toml: `forbid` (words a tracked file may not hold) and `allow` (files
    these checks leave alone, as globs)."""
    try:
        return tomllib.loads((root / "tests" / "ci.toml").read_text()).get("hygiene", {})
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def allowed(path: str, rules: dict) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in rules.get("allow", []))


def texts(root: Path):
    for f in tracked(root):
        p = root / f
        if p.is_symlink() or p.stat().st_size > BIG:
            continue
        data = p.read_bytes()
        if b"\0" not in data[:8000]:
            yield f, data.decode("utf-8", "replace")


def leftovers(root: Path) -> list[Finding]:
    rules, out = settings(root), []
    for f in tracked(root):
        if allowed(f, rules):
            continue
        if any(fnmatch.fnmatch(os.path.basename(f), g) for g in STRAY):
            out.append(Finding("a leftover of a tool, not a file of the repository", f))
        elif (root / f).stat().st_size > BIG:
            out.append(Finding(f"{(root / f).stat().st_size // 1_000_000} MB: a large file stays in the history for good ([hygiene] allow lists the ones that belong)", f))
    return out


def conflicts(root: Path) -> list[Finding]:
    out = []
    for f, text in texts(root):
        if "<<<<<<< " not in text:
            continue
        lines = text.splitlines()
        for n, line in enumerate(lines, 1):
            if line.startswith("<<<<<<< ") and any(x.startswith("=======") for x in lines[n:]) and any(x.startswith(">>>>>>> ") for x in lines[n:]):
                if not allowed(f, settings(root)):
                    out.append(Finding("a merge conflict was committed", f, n))
                break
    return out


def forbidden(root: Path) -> list[Finding]:
    """The words of [hygiene] forbid, and of the STANDARDS_FORBID secret, one a line, which are not
    repeated in what is said: a denied name must not reach a public log."""
    rules = settings(root)
    own = [Words(re.compile(w), f"holds {w!r}, which [hygiene] forbids") if isinstance(w, str) else
           Words(re.compile(w["match"]), w["why"], _some(w.get("in", "*")), _some(w.get("not-in", [])), re.compile(w["unless"]) if "unless" in w else None)
           for w in rules.get("forbid", [])]
    return (search(root, own, rules) if own else []) + private(root)


IDENTITY = {"LICENSE", "Cargo.toml", "Cargo.lock", "package.json", "CODEOWNERS"}  # where a project says whose it is


def private(root: Path) -> list[Finding]:
    """The words of the owner's private deny list (names, hosts, addresses of real people and servers), in
    files and in their paths. A word may stand where it is the project's own identity: its files, an
    address on GitHub, the address of an installer (get.…), and its name as a published crate."""
    words = {w.strip().lower() for w in re.split(r"[\n,]", os.environ.get("STANDARDS_FORBID", "")) if w.strip()}
    if not words:
        return []
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True).stdout
    owner = re.search(r"[:/]([\w.-]+)/[\w.-]+?(?:\.git)?\s*$", url)
    out, why = [], "holds a word of the private deny list: use an invented name"
    for w in sorted(words):
        word = re.escape(w)
        name = rf"[\w.-]*{word}[\w.-]*"
        own = re.compile("|".join([rf"(?:github\.com|ghcr\.io|githubusercontent\.com)[/:]{name}\S*", rf"\bget\.{name}\S*", rf"\b(?:use|extern crate|cargo install) {word}\b", rf"\b{word}::",
                                   rf"crates\.io/crates/{word}\b", rf"`{word}`", *([rf"\b{re.escape(owner[1])}/[\w.-]+"] if owner else [])]), re.I)
        for f, text in texts(root):
            if w in f.lower():
                out.append(Finding(why, f))
            if os.path.basename(f) in IDENTITY or w not in text.lower():
                continue
            out += [Finding(why, f, n) for n, line in enumerate(text.splitlines(), 1) if w in line.lower() and w in own.sub("", line).lower()]
    return out


def _some(v) -> list[str]:
    return [v] if isinstance(v, str) else v


@dataclass
class Words:
    """Something no line may hold: where it counts, and what makes a line fine all the same."""
    match: re.Pattern
    why: str
    within: list[str] = field(default_factory=lambda: ["*"])
    without: list[str] = field(default_factory=list)
    unless: re.Pattern | None = None


ALLOW = re.compile(r"hygiene: allow \([^)]+\)")  # on the line itself, with the reason


def search(root: Path, words: list[Words], rules: dict) -> list[Finding]:
    out = []
    for f, text in texts(root):
        if f == "tests/ci.toml" or allowed(f, rules):
            continue
        here = [w for w in words if any(fnmatch.fnmatch(f, g) for g in w.within) and not any(fnmatch.fnmatch(f, g) for g in w.without)]
        if not here or not any(w.match.search(text) for w in here):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for w in here:
                if w.match.search(line) and not (w.unless and w.unless.search(line)) and not ALLOW.search(line):
                    out.append(Finding(w.why, f, n))
    return out


NOT_CODE = ["*/fixtures/*", "*/testdata/*", "*.md", "*.lock", "*pnpm-lock.yaml", "*package-lock.json", "reference/*", "*/generated/*"]
UNFINISHED = [
    Words(re.compile(r"(#|//|/\*|--|<!--|\*)\s*.*\b(TODO|FIXME|XXX|HACK)\b"), "work left to do: open an issue instead", without=NOT_CODE),  # hygiene: allow (the rule itself)
    Words(re.compile(r"\b(dbg|todo|unimplemented)!\("), "a placeholder or debug output", ["*.rs"], NOT_CODE),
    Words(re.compile(r"^\s*debugger;?\s*$"), "a breakpoint", ["*.ts", "*.tsx", "*.js", "*.mjs", "*.svelte"], NOT_CODE),
    Words(re.compile(r"\b(test|it|describe|suite)\.only\("), "`.only` leaves every other test out", ["*.ts", "*.tsx", "*.js", "*.mjs"], NOT_CODE),
    Words(re.compile(r"#\[ignore\]"), "an ignored test says why: #[ignore = \"…\"]", ["*.rs"], NOT_CODE),
    Words(re.compile(r"\bt\.Skip\(\)|\bt\.SkipNow\(\)"), "a skipped test says why: t.Skip(\"…\")", ["*.go"], NOT_CODE),
    Words(re.compile(r"@(unittest|pytest\.mark)\.skip\s*$"), "a skipped test says why", ["*.py"], NOT_CODE),
]


def unfinished(root: Path) -> list[Finding]:
    return search(root, UNFINISHED, settings(root))


ACTION = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^\s'\"#]+)")


def pinned(root: Path) -> list[Finding]:
    """Third-party Actions by commit: a tag can be moved to other code. The owner's own are not third-party."""
    out = []
    own = _owner(root)
    for f in tracked(root):
        if not re.match(r"^(\.github/(workflows|actions)/|actions/|templates/).*\.ya?ml$", f):
            continue
        for n, line in enumerate((root / f).read_text(errors="replace").splitlines(), 1):
            m = ACTION.match(line)
            if not m or m.group(1).startswith(("./", "docker://")) or (own and m.group(1).startswith(own + "/")):
                continue
            if not re.search(r"@[0-9a-f]{40}$", m.group(1)):
                out.append(Finding(f"{m.group(1)} is not pinned by commit", f, n))
    return out


def _owner(root: Path) -> str:
    if os.environ.get("GITHUB_REPOSITORY_OWNER"):
        return os.environ["GITHUB_REPOSITORY_OWNER"]
    got = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True).stdout
    m = re.search(r"[:/]([^/:]+)/[^/]+?(\.git)?$", got.strip())
    return m.group(1) if m else ""


LINK = re.compile(r"(?<!\\)\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^\s*(```|~~~)")


def anchor(heading: str) -> str:
    """GitHub's anchor of a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip().rstrip("#").strip())
    text = re.sub(r"[*`]|(?<!\w)_{1,3}(?=\S)|(?<=\S)_{1,3}(?!\w)", "", text).lower()
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", text))


def anchors(text: str) -> set[str]:
    out: set[str] = set()
    seen: dict[str, int] = {}
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        m = None if fenced else re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
        if m:
            a = anchor(m.group(1))
            n = seen.get(a, 0)
            seen[a] = n + 1
            out.add(a if n == 0 else f"{a}-{n}")
        out.update(x.lower() for x in re.findall(r"<a\s+(?:id|name)=[\"']([^\"']+)", line))
    return out


def links(root: Path) -> list[Finding]:
    """Every relative link of the Markdown files leads to a file, and to a heading it has."""
    rules, out = settings(root), []
    files = set(tracked(root))
    folders = {str(Path(f).parent) for f in files} | {str(p) for f in files for p in Path(f).parents}
    heads: dict[str, set[str]] = {}
    for f in sorted(x for x in files if x.endswith(".md")):
        if allowed(f, rules) or "/fixtures/" in f"/{f}":
            continue
        fenced = False
        for n, line in enumerate((root / f).read_text(errors="replace").splitlines(), 1):
            if FENCE.match(line):
                fenced = not fenced
            if fenced:
                continue
            for target in LINK.findall(re.sub(r"`[^`]*`", "", line)):
                if re.match(r"^[a-z][a-z0-9+.-]*:|^//|^\{", target, re.I):
                    continue
                path, _, wanted = target.partition("#")
                path = path.split("?")[0]
                if path.startswith("../../") and (f.count("/") < 2 or path.startswith("../../" * 2)):
                    continue  # GitHub's own pages, relative to the repository (../../tree/…)
                to = os.path.normpath(os.path.join(os.path.dirname(f), path)) if path and not path.startswith("/") else path.lstrip("/") or f
                if to not in files and to not in folders and to != ".":
                    if (root / f"{to}.md").is_file():
                        continue  # a site's clean address
                    out.append(Finding(f"the link to {target} leads nowhere", f, n))
                elif wanted and to in files and to.endswith(".md"):
                    if to not in heads:
                        heads[to] = anchors((root / to).read_text(errors="replace"))
                    if wanted.lower() not in heads[to] and not re.match(r"^L\d+", wanted):
                        out.append(Finding(f"{to} has no heading #{wanted}", f, n))
    return out


HYGIENE = {"no leftovers and no large files": leftovers, "no merge conflict committed": conflicts, "nothing unfinished": unfinished, "no forbidden words": forbidden,
           "Actions are pinned by commit": pinned, "links lead somewhere": links}


def sync(root: Path) -> list[Finding]:
    """A test file that no suite would run is a test nobody runs."""
    from . import config, discover
    try:
        suites = discover.suites(root, config.load(root))
    except config.ConfigError as e:
        return [Finding(p, "tests/ci.toml") for p in e.problems]
    out = []
    runners = {(s.dir, s.runner) for s in suites.values()}
    ignore = settings(root).get("not-tests", [])
    # A project in a folder whose runner's settings send it to the repository's own tests/.
    away = {(d, r) for d, r in runners if d != "." and "tests/" in "".join(p.read_text(errors="replace") for p in (root / d).glob("*.config.*"))}
    for f in tracked(root):
        if not any(fnmatch.fnmatch(os.path.basename(f), g) for g in TEST_FILES) or re.search(r"(^|/)(fixtures|testdata|examples|templates|node_modules|reference)/", f):
            continue
        if any(fnmatch.fnmatch(f, g) for g in ignore) or not Path(f).suffix in LANGUAGE:
            continue
        if not any(r in LANGUAGE[Path(f).suffix] and (d == "." or f.startswith(d + "/") or (d, r) in away and f.startswith("tests/")) for d, r in runners):
            out.append(Finding("no suite runs this test file: standards finds a suite from the project's manifest, or tests/ci.toml declares one", f))
    return out

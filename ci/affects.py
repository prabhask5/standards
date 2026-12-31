"""What a change of standards can matter to (ARCHITECTURE.md § The canary).

standards reads its own code: which functions differ between two versions, and from the records of the repositories' runs
which suites ran them (`uses`). Nothing is kept by hand, here or in a repository."""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# What of standards runs in a repository. The rest of it is this repository's own.
PIPELINE = re.compile(r"^(ci/(?!(affects|blame|canary|neighbours|supply)\.py$)|actions/|\.github/workflows/standards\.yml$)")
MACHINES = "ci/machine/"  # what is put into a virtual machine: for the suites that have some
WORKFLOW = ".github/workflows/standards.yml"
JOB = "matrix.job.id"  # a job of the workflow with this in it is one for each job of the plan; every other one is there once in a run
# The commands of standards by their names. Who gives one is not in this code, but in the workflow or a person: what only
# a command leads to that no run was given is run by none.
COMMANDS = {"standards.py:COMMANDS", "standards.py:STAGES"}


def _git(root: Path, *args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


class Code:
    """The functions of standards at one commit: what each is, and what each names."""

    def __init__(self, files: dict[str, str]):
        self.source: dict[str, str] = {}
        self.names: dict[str, set[str]] = {}  # what a node may lead to, as nodes
        self.loose: dict[str, str] = {}       # code of a module that runs when it is loaded
        self.starts: dict[str, str] = {}      # and what one does that is a program of its own
        self.programs = {p.rsplit("/", 1)[-1]: f"{p}:main" for p in files}
        modules = {p.removesuffix(".py").replace("/", ".").removesuffix(".__init__"): p for p in files}
        trees = {p: ast.parse(t) for p, t in files.items()}
        self.methods: dict[str, set[str]] = {}
        raw: dict[str, tuple[str, str, list[ast.AST]]] = {}
        for path, tree in trees.items():
            for n in tree.body:
                self._top(path, n, raw)
        for node, (path, _, _) in raw.items():
            name = node.split(":")[1]
            if "." in name:
                self.methods.setdefault(name.split(".")[-1], set()).add(node)
        imports = {p: self._imports(p, t, modules) for p, t in trees.items()}
        for node, (path, owner, parts) in raw.items():
            self.names[node] = {x for part in parts for x in self._leads(part, path, owner, imports[path], raw)}

    def _top(self, path: str, n: ast.stmt, raw: dict) -> None:
        def add(name: str, *parts: ast.AST, owner: str = "") -> None:
            node = f"{path}:{name}"
            self.source[node] = self.source.get(node, "") + "".join(ast.dump(p) for p in parts)
            raw[node] = (path, owner, [*(raw[node][2] if node in raw else []), *parts])
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(n.name, _bare(n))
        elif isinstance(n, ast.ClassDef):
            rest = []
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(f"{n.name}.{m.name}", _bare(m), owner=n.name)
                elif not (isinstance(m, ast.Expr) and isinstance(m.value, ast.Constant)):
                    rest.append(m)
            add(n.name, *n.bases, *n.keywords, *n.decorator_list, *rest)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            named = [x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)]
            for name in named:
                add(name, n)
            if not named:
                self.loose[path] = self.loose.get(path, "") + ast.dump(n)
        elif isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'":
            self.starts[path] = ast.dump(n)
        elif not isinstance(n, (ast.Import, ast.ImportFrom)) and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
            self.loose[path] = self.loose.get(path, "") + ast.dump(n)

    @staticmethod
    def _imports(path: str, tree: ast.Module, modules: dict[str, str]) -> dict[str, tuple[str, str]]:
        """What a name stands for in a file: (the file it is from, its name there, or nothing for a whole module)."""
        out = {}
        package = path.removesuffix(".py").replace("/", ".").removesuffix(".__init__").split(".")
        inside = package if path.endswith("__init__.py") else package[:-1]
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                base = ".".join([*(inside[: len(inside) - n.level + 1] if n.level else []), *([n.module] if n.module else [])])
                for a in n.names:
                    whole = f"{base}.{a.name}" if base else a.name
                    if whole in modules:
                        out[a.asname or a.name] = (modules[whole], "")
                    elif base in modules:
                        out[a.asname or a.name] = (modules[base], a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name in modules:
                        out[a.asname or a.name] = (modules[a.name], "")
        return out

    def _leads(self, part: ast.AST, path: str, owner: str, imports: dict, raw: dict):
        for name in self._named(part, path, owner, imports, raw):
            yield name
            # Whoever has one of a class may run what Python itself calls of it.
            yield from (n for n in raw if n.startswith(name + ".__"))

    def _named(self, part: ast.AST, path: str, owner: str, imports: dict, raw: dict):
        for n in ast.walk(part):
            if isinstance(n, ast.Constant) and n.value in self.programs:
                yield self.programs[n.value]  # a program of standards' that is started by its file
            if isinstance(n, ast.Name):
                if f"{path}:{n.id}" in raw:
                    yield f"{path}:{n.id}"
                elif n.id in imports and imports[n.id][1]:
                    yield ":".join(imports[n.id])
            elif isinstance(n, ast.Attribute):
                if isinstance(n.value, ast.Name) and n.value.id in imports and not imports[n.value.id][1]:
                    yield f"{imports[n.value.id][0]}:{n.attr}"
                elif isinstance(n.value, ast.Name) and n.value.id == "self" and f"{path}:{owner}.{n.attr}" in raw:
                    yield f"{path}:{owner}.{n.attr}"
                else:  # of whom is not known here: any that has one
                    yield from self.methods.get(n.attr, ())


def _bare(n):
    """A function without its words of explanation."""
    if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str):
        n.body = n.body[1:] or [ast.Pass()]
    return n


@lru_cache(maxsize=64)
def at(root: Path, commit: str) -> Code:
    files = [f for f in (_git(root, "ls-tree", "-r", "--name-only", commit, "ci") or "").split() if f.endswith(".py") and PIPELINE.match(f)]
    return Code({f.removeprefix("ci/"): _git(root, "show", f"{commit}:{f}") or "" for f in files})


class Change:
    """What differs from one version of standards to another: `functions`, `machines` for what is in a virtual machine,
    in `everything` the reasons why nothing may be left out, and in `once` those why each repository is run: what a run
    does once, whichever suites it has."""

    def __init__(self, root: Path, old: str, new: str):
        listed = _git(root, "diff", "--name-status", "--no-renames", old, new)
        self.functions: set[str] = set()
        self.everything: list[str] = []
        self.once: list[str] = []
        self.machines = False
        self.callers: dict[str, set[str]] = {}
        self.any = True
        if listed is None:
            self.everything = [f"{old} is not known here"]
            return
        files = {f: how for how, f in (line.split("\t", 1) for line in listed.splitlines()) if PIPELINE.match(f) and "__pycache__" not in f}
        self.any = bool(files)
        if not files:
            return
        before, after = at(root, old), at(root, new)
        for f, how in files.items():
            name = f.removeprefix("ci/")
            if f.startswith(MACHINES):
                self.machines = True
            elif f == WORKFLOW and how == "M":
                for part, whole in _parts(_git(root, "show", f"{old}:{f}") or "", _git(root, "show", f"{new}:{f}") or ""):
                    (self.everything if whole else self.once).append(f"the workflow's {part} is part of every {'job' if whole else 'run'}")
            elif not f.endswith(".py"):
                self.everything.append(f"{f} is part of every job")
            else:
                # (Who uses a new file has changed, too: one that nothing leads to is used by nobody.)
                if before.loose.get(name) != after.loose.get(name) or how == "M" and before.starts.get(name) != after.starts.get(name):
                    self.everything.append(f"{f} does something else as it is loaded")
                both = {n for c in (before, after) for n in c.source if n.startswith(name + ":")}
                self.functions |= {n for n in both if before.source.get(n) != after.source.get(n)}
        # What a class is made of, beside its methods, is every method's.
        self.functions |= {n for n in after.source for c in list(self.functions) if n.startswith(c + ".")}
        for c in (before, after):  # (one that is gone had its callers before)
            for node, names in c.names.items():
                for n in names:
                    self.callers.setdefault(n, set()).add(node)

    def reach(self, steady: set[str], used: set[str]) -> set[str]:
        """The functions of `used` through which the change can be felt.

        `used` is what any suite of any repository ran lately, `steady` those of them that a suite runs each time. A
        changed function that is steady is felt by who runs it, and by nobody else. One that ran now and then, or never,
        may run at any time where something could call it (a second try after a failure): then whoever steadily runs a
        caller feels it too. What neither ran nor has such a caller would not run in a trial of everything either."""
        # Whose method `x.get()` is cannot be told, so it leads to every class that has one. But only who has a class
        # made can have one of it, and then its methods can run: `had` grows until there is no such class more.
        of = lambda n: n.rpartition(".")[0] if "." in n.partition(":")[2] else ""  # noqa: E731

        def up(first: str) -> set[str]:
            found, seen, todo = set(), set(), [first]
            while todo:
                n = todo.pop()
                if n in seen or of(n) and of(n) not in had:
                    continue
                seen.add(n)
                if n in used:
                    found.add(n)
                if n not in steady and n not in COMMANDS:
                    todo += self.callers.get(n, ())
            return found

        classes = {of(n) for n in (*self.functions, *self.callers, *(c for names in self.callers.values() for c in names)) if of(n)}
        had = {of(n) for n in used if of(n)}
        while more := {c for c in classes - had if up(c)}:
            had |= more
        return set().union(*(up(n) for n in self.functions))


def _parts(old: str, new: str) -> list[tuple[str, bool]]:
    """What of the workflow differs, and whether that is every job's: a job that runs suites, what stands above all of
    them (its environment, its permissions), but not what the workflow can be given."""
    def split(text: str) -> dict[str, str]:
        out: dict[str, str] = {}
        name = ""
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if top := re.match(r"(\S[^:]*):", line):
                name = top[1].strip("\"'")
            elif name.split(".")[0] == "jobs" and (job := re.match(r"  ([\w-]+):", line)):
                name = f"jobs.{job[1]}"
            out[name] = out.get(name, "") + line + "\n"
        return out
    a, b = split(old), split(new)
    differs = [n for n in {**a, **b} if a.get(n) != b.get(n)]
    return [(f"job `{n[5:]}`" if n.startswith("jobs.") else f"`{n}`", JOB in a.get(n, "") + b.get(n, "") if n.startswith("jobs.") else n != "on") for n in differs]


@dataclass
class Seen:
    """What the suites of a repository ran of standards lately, by the records of their runs."""

    uses: dict[str, set[str]] = field(default_factory=dict)
    version: dict[str, str] = field(default_factory=dict)  # of standards, when it was last seen
    stages: set[str] = field(default_factory=set)  # what plan and report ran, which every run has
    now_and_then: set[str] = field(default_factory=set)  # what a job ran one time and not another, with the same version
    seconds: dict[str, float] = field(default_factory=dict)  # how long a suite's longest job took, the last time


def seen(records: list[dict]) -> Seen:
    """`records` as `uses.unfold` gives them, the newest first."""
    out, runs = Seen(), {}
    for r in records:
        out.stages |= set(r.get("uses", ()))
        if r.get("uses"):
            runs.setdefault(("", r["mode"], r.get("standards")), []).append(set(r["uses"]))
        fresh: dict[str, str] = {}
        took: dict[str, float] = {}
        for j in r["jobs"]:
            if not j.get("uses") or not j.get("standards"):
                continue
            out.uses.setdefault(j["suite"], set()).update(j["uses"])
            took[j["suite"]] = max(took.get(j["suite"], 0), j.get("runner_seconds") or 0)
            if j["suite"] not in out.version:
                fresh[j["suite"]] = j["standards"]
            if not j.get("reused"):
                runs.setdefault((j["id"], r["mode"], j["standards"]), []).append(set(j["uses"]))
        out.version |= fresh
        out.seconds = took | out.seconds
    for some in runs.values():
        out.now_and_then |= set.union(*some) - set.intersection(*some)
    return out


class Trial:
    """What of the repositories' suites a version of standards has to be tried on, beside the one they call now."""

    def __init__(self, root: Path, old: str, new: str, lately: list[Seen]):
        self.root, self.old, self.new = root, old, new
        self.used = {n for s in lately for some in (*s.uses.values(), s.stages) for n in some}
        self.steady = self.used - {n for s in lately for n in s.now_and_then}
        each = [some for s in lately for some in s.uses.values()]
        self.core = set.intersection(*each) if each else set()  # what every suite there is ran
        self.changes: dict[str, Change] = {}

    def change(self, since: str) -> Change:
        if since not in self.changes:
            self.changes[since] = Change(self.root, since, self.new)
        return self.changes[since]

    def suites(self, planned: dict[str, dict], lately: Seen, differs: set[str] | None = None) -> tuple[dict[str, str], str]:
        """({suite: why it is tried}, why all of them are, or nothing) of one repository. `planned` is its suites and a
        job of each, as the new version plans them, and `differs` those it plans in another way than the one before. A
        suite is compared with the version it was last seen with, too: what it uses may have changed since."""
        once = ""
        out: dict[str, str] = {}
        if not lately.uses:
            return dict.fromkeys(planned, "all"), "no run has shown yet what its suites use"
        for name, job in planned.items():
            if name not in lately.uses:
                out[name] = "no run has shown yet what it uses"
                continue
            if name in (differs or ()):
                out[name] = "it is planned in another way"
            for since in dict.fromkeys((self.old, lately.version[name])):
                c = self.change(since)
                felt = c.reach(self.steady, self.used)
                core = [*c.everything, *([f"every suite uses {said(sorted(felt & self.core))}"] if felt & self.core else [])]
                if core:
                    return dict.fromkeys(planned, "all"), core[0] + (f", and {len(core) - 1} more" if len(core) > 1 else "")
                if stages := [*c.once, *([f"every run uses {said(sorted(felt & lately.stages))}"] if felt & lately.stages else [])]:
                    once = once or stages[0]
                if felt & lately.uses[name]:
                    out[name] = f"it uses {said(sorted(felt & lately.uses[name]))}"
                elif c.machines and job.get("machines"):
                    out[name] = "it has virtual machines"
        if once and not out and planned:  # its shortest suite shows a run from its plan to its report
            out[min(planned, key=lambda n: (lately.seconds.get(n, float("inf")), n))] = once
        return out, ""


def said(names: list[str], most: int = 2) -> str:
    short = [n.removeprefix("standards_ci/").replace(".py:", ".") for n in names]
    return ", ".join(short[:most]) + (f" and {len(short) - most} more" if len(short) > most else "")

"""Where a job runs: GitHub-hosted runners or the owner's own server (ARCHITECTURE.md § Where jobs run).

The core never asks where it runs; only the plan says, through `runs_on`, which the scheduler of
the chosen backend reads. Settings come from standard.toml's `[ci.backends]`; with none, every
job goes to GitHub-hosted runners, as today.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BACKENDS = ("github", "self-hosted")
HOSTED_LABEL = "ubuntu-24.04"
HOSTED_ARM_LABEL = "ubuntu-24.04-arm"
HOSTED_BROWSER_LABEL = "ubuntu-26.04"
HOSTED_MAC_LABEL = "macos-15"
NEEDS = ("machines", "services", "devices", "any")  # what a `prefer` key may name


class BackendError(Exception):
    pass


@dataclass
class SelfHosted:
    labels: list[str]
    jobs: int  # how many jobs the server takes at once


@dataclass
class Backends:
    default: str = "github"
    self_hosted: SelfHosted | None = None
    prefer: dict[str, str] = field(default_factory=dict)  # need -> backend


def load(settings: dict | None) -> Backends:
    """standard.toml's [ci.backends] table (or None) -> Backends, refusing what it doesn't know."""
    if not settings:
        return Backends()
    problems: list[str] = []
    for key in settings:
        if key not in ("default", "self-hosted", "prefer"):
            problems.append(f"ci.backends.{key}: unknown key")
    default = settings.get("default", "github")
    if default not in BACKENDS:
        problems.append(f"ci.backends.default: {default!r} is not a backend ({', '.join(BACKENDS)})")
    sh = None
    raw = settings.get("self-hosted")
    if raw is not None:
        labels, jobs = raw.get("labels"), raw.get("jobs")
        if not (isinstance(labels, list) and labels and all(isinstance(x, str) for x in labels)):
            problems.append("ci.backends.self-hosted.labels: a list of the runners' labels")
        if not (isinstance(jobs, int) and jobs > 0):
            problems.append("ci.backends.self-hosted.jobs: how many jobs the server takes at once (a number above 0)")
        sh = SelfHosted(labels=list(labels or []), jobs=jobs if isinstance(jobs, int) else 0)
    prefer = settings.get("prefer", {})
    for need, backend in prefer.items():
        if need not in NEEDS:
            problems.append(f"ci.backends.prefer.{need}: not a need ({', '.join(NEEDS)})")
        if backend not in BACKENDS:
            problems.append(f"ci.backends.prefer.{need}: {backend!r} is not a backend")
    uses_self = default == "self-hosted" or "self-hosted" in prefer.values()
    if uses_self and sh is None:
        problems.append("ci.backends: self-hosted is chosen but [ci.backends.self-hosted] is not set")
    if problems:
        raise BackendError("\n".join(problems))
    return Backends(default=default, self_hosted=sh, prefer=dict(prefer))


def choose(job: dict, b: Backends, trusted: bool) -> str:
    """The backend of one job. A run of untrusted code (a fork's or a stranger's pull request)
    never goes to the owner's server; a job that needs a Mac goes to GitHub's Mac runners."""
    if not trusted or b.self_hosted is None:
        return "github"
    if "mac" in job.get("devices", []):
        return "github"
    for need in ("machines", "services", "devices"):
        if job.get(need) and need in b.prefer:
            return b.prefer[need]
    return b.prefer.get("any", b.default)


def runs_on(job: dict, backend: str, b: Backends) -> list[str]:
    """The runner labels the scheduler asks for."""
    if backend == "self-hosted" and b.self_hosted:
        return list(b.self_hosted.labels)
    return fallback(job)


def fallback(job: dict) -> list[str]:
    """Where a job spills when the server is full or down: always a GitHub-hosted runner."""
    if "mac" in job.get("devices", []):
        return [HOSTED_MAC_LABEL]
    if job.get("runner") == "image" and job.get("system") == "arm64":
        return [HOSTED_ARM_LABEL]
    # Playwright's WebKit is built for each Ubuntu, and the newest has the fewest quirks.
    return [HOSTED_BROWSER_LABEL if job.get("runner") == "playwright" else HOSTED_LABEL]

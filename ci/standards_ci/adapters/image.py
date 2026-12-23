"""The container image: built as it ships, started as a stranger would, and asked what it should
answer. What to ask is tests/image.toml (ARCHITECTURE.md § Images); without that file, it must build,
start, and turn healthy when it has a HEALTHCHECK."""

from __future__ import annotations

import json
import re
import shlex
import time
import tomllib
import urllib.error
import urllib.request

from .. import changes, shell
from ..discover import image_file
from . import Context, Outcome, Outside, Test
from .bench import _base, _root

PAUSE = 15  # seconds before a build that failed is tried again

class Straight(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), Straight)


def get(url: str, headers: dict | None = None):
    try:
        with OPEN.open(urllib.request.Request(url, headers=headers or {}), timeout=10) as r:
            return r.status, dict((k.lower(), v) for k, v in r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read()
    except OSError as e:
        return 0, {}, str(e).encode()


def expect(rule: dict, status: int | None, headers: dict, text: str) -> list[str]:
    """What an answer has wrong, by the words of a check."""
    wrong = []
    if status is not None and status != rule.get("status", 200):
        wrong.append(f"answered {status or 'nothing'}, not {rule.get('status', 200)}")
    if "body" in rule and text.strip() != str(rule["body"]).strip():
        wrong.append(f"said {text.strip()[:200]!r}, not {rule['body']!r}")
    for word in _list(rule.get("says")):
        if word not in text:
            wrong.append(f"does not say {word!r}")
    for word in _list(rule.get("not-says")):
        if word in text:
            wrong.append(f"says {word!r}")
    if "matches" in rule and not re.search(rule["matches"], text):
        wrong.append(f"does not match {rule['matches']!r}")
    if "not-matches" in rule and re.search(rule["not-matches"], text.strip()):
        wrong.append(f"{text.strip()[:200]!r} matches {rule['not-matches']!r}")
    if "json" in rule:
        try:
            got = json.loads(text)
        except ValueError:
            got = {}
        for k, v in rule["json"].items():
            if not isinstance(got, dict) or got.get(k) != v:
                wrong.append(f"{k} is {got.get(k)!r} in its JSON, not {v!r}" if isinstance(got, dict) else "is not a JSON object")
    for k, v in rule.get("headers", {}).items():
        if headers.get(k.lower()) != v:
            wrong.append(f"{k} is {headers.get(k.lower())!r}, not {v!r}")
    for k, v in rule.get("header-matches", {}).items():
        if not re.search(v, headers.get(k.lower()) or ""):
            wrong.append(f"{k} is {headers.get(k.lower())!r}, which does not match {v!r}")
    return wrong


def _list(v) -> list[str]:
    return [] if v is None else [v] if isinstance(v, str) else list(v)


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    file = image_file(ctx.dir)
    conf = tomllib.loads((ctx.dir / file).read_text()) if file else {}
    out = Outcome()
    targets = _list(conf.get("targets")) or [conf.get("target")]
    for target in targets:
        one = _image(ctx, conf, target, len(targets) > 1, only)
        out.tests += one.tests
        out.broken, out.broken_command = out.broken or one.broken, out.broken_command or one.broken_command
    return out


def _image(ctx: Context, conf: dict, target: str | None, several: bool, only: list[str] | None) -> Outcome:
    """One image: a target of the Dockerfile, or its last stage. A check with `target` is that one's."""
    tag = f"standards-image-{ctx.out.name.lower()}" + (f"-{target.lower()}" if target else "")
    of = f"{target}: " if several else ""
    names: list[str] = []
    context = conf.get("context", ".")  # from the Dockerfile's folder: ".." for one that needs the whole repository
    option = (f" --target {shlex.quote(target)}" if target else "") + (f" -f Dockerfile {shlex.quote(context)}" if context != "." else " .")
    built = ctx.shell(f"docker build -t {tag}{option}")
    if not built.ok:  # it downloads as well as compiles: the second try has what the first one got
        time.sleep(PAUSE)
        built = ctx.shell(f"docker build -t {tag}{option}")
    if not built.ok:
        if _base_fails_too(ctx, option):
            raise Outside(f"the image{f' {target}' if target else ''}: neither this commit's nor the one it starts from builds now", shell.tail(built.output, 80, 8000))
        return Outcome(broken=shell.tail(built.output, 80, 8000), broken_command=f"{ctx.where()}docker build{option}")
    out = Outcome(tests=[Test(id=f"{of}builds", name=f"{of}the image builds", seconds=built.seconds, command=f"{ctx.where()}docker build{option}")])

    def add(name: str, wrong: list[str], started: float, output: str | None = None) -> None:
        name = of + name
        if only is None or name in only:
            out.tests.append(Test(id=name, name=name, seconds=time.monotonic() - started, verdict="failed" if wrong else "passed",
                                  message="; ".join(wrong)[:600] or None, output=output if wrong else None, file=("" if ctx.suite.dir == "." else ctx.suite.dir + "/") + (image_file(ctx.dir) or "Dockerfile"),
                                  command=f"standards run {ctx.suite.name}"))

    try:
        about = json.loads(shell.run(["docker", "image", "inspect", tag], ctx.dir, limit=60).output)[0]["Config"]
        checks = [c for c in conf.get("check", []) if c.get("target") in (None, target)]
        # A check with settings of its own is asked of a container started with them.
        groups: list[tuple[dict, list[dict]]] = [(conf.get("env", {}), [])] if conf.get("start", True) else []
        for c in checks:
            if "run" in c:
                continue
            env = {**conf.get("env", {}), **c.get("env", {})}
            group = next((g for g in groups if g[0] == env), None)
            if not group:
                groups.append(group := (env, []))
            group[1].append(c)
        for env, some in groups:
            _started(ctx, {**conf, "env": env}, tag, names, about, some, add)
        for c in [c for c in checks if "run" in c]:  # a container of its own, to its end
            started = time.monotonic()
            env = [x for k, v in c.get("env", {}).items() for x in ("-e", f"{k}={v}")]
            more = [*(["--entrypoint", c["entrypoint"]] if "entrypoint" in c else []), *(["--network", c["network"]] if "network" in c else []), *(["-w", c["workdir"]] if "workdir" in c else [])]
            done = shell.run(["docker", "run", "--rm", *env, *more, tag, *shlex.split(c["run"])], ctx.dir, limit=c.get("limit", 60))
            wrong = expect({k: v for k, v in c.items() if k != "status"}, None, {}, shell.clean(done.output))
            if "exit" in c and done.code != c["exit"]:
                wrong.insert(0, f"ended with {done.code}, not {c['exit']}")
            add(c["name"], wrong, started, shell.tail(done.output))
        if "max-mb" in conf:
            started = time.monotonic()
            size = shell.run(f"docker save {tag} | gzip | wc -c", ctx.dir, limit=600)
            mb = int(size.output.strip() or 0) / 1e6 if size.ok else 0
            add(f"the image is at most {conf['max-mb']} MB, as a registry holds it", [] if 0 < mb <= conf["max-mb"] else [f"is {mb:.0f} MB"], started)
        started = time.monotonic()
        have = {"user": about.get("User") or "root", "volumes": sorted(about.get("Volumes") or {}), "healthcheck": " ".join((about.get("Healthcheck") or {}).get("Test") or [])}
        for key, wanted in conf.get("config", {}).items():
            ok = wanted in have[key] if key == "healthcheck" else have[key] == (sorted(wanted) if key == "volumes" else wanted)
            add(f"the image's {key}", [] if ok else [f"is {have[key]!r}, not {wanted!r}"], started)
    finally:
        for n in names:
            shell.run(["docker", "rm", "-f", "-v", n], ctx.dir, limit=60)
        shell.run(["docker", "rmi", "-f", tag], ctx.dir, limit=60)
    return out


def _base_fails_too(ctx: Context, option: str) -> bool:
    """Whether the Dockerfile of the commit the change starts from does not build here either. Then a
    registry or a download is gone, and no line of the change can put it right."""
    place = _base(ctx)
    if not place:
        return False
    try:
        return (place / "Dockerfile").is_file() and not ctx.shell(f"docker build{option}", cwd=place).ok
    finally:
        changes.git(ctx.root, "worktree", "remove", "--force", str(_root(place, ctx)))


def web_port(about: dict) -> int | None:
    """The port an image serves on: the one its HEALTHCHECK asks, else the likeliest of those it exposes
    (a base image exposes its administration's too)."""
    ports = sorted(int(p.split("/")[0]) for p in about.get("ExposedPorts") or {} if p.endswith("/tcp"))
    asked = re.search(r"https?://[^/\s:]+(?::(\d+))?/", " ".join((about.get("Healthcheck") or {}).get("Test") or []))
    if asked and int(asked.group(1) or 80) in ports:
        return int(asked.group(1) or 80)
    return next((p for p in (80, 8080, 3000, 8000) if p in ports), ports[0] if ports else None)


def _started(ctx: Context, conf: dict, tag: str, names: list[str], about: dict, checks: list[dict], add) -> None:
    started = time.monotonic()
    name = f"{tag}-app{len(names)}"
    names.append(name)
    port = conf.get("port") or web_port(about)
    env = [x for k, v in conf.get("env", {}).items() for x in ("-e", f"{k}={v}")]
    published = ["-p", f"127.0.0.1::{port}"] if port else []
    done = shell.run(["docker", "run", "-d", "--name", name, *published, *env, tag], ctx.dir, limit=120)
    base, ready, last = _ready(ctx, conf, name, port) if done.ok else ("", False, "it did not start")
    logs = lambda: shell.tail(shell.run(["docker", "logs", "--tail", "60", name], ctx.dir, limit=30).output, 60, 8000)
    settings = ", ".join(conf.get("env", {}))
    add(f"the image starts with {settings or 'nothing configured'}", [] if ready else [last], started, None if ready else logs())
    if not ready:
        return
    for c in checks:
        started = time.monotonic()
        if c.get("restart"):  # what it kept is still there after one
            shell.run(["docker", "restart", name], ctx.dir, limit=60)
            base, ready, last = _ready(ctx, conf, name, port)
            if not ready:
                add(c["name"], [f"after a restart: {last}"], started, logs())
                continue
        if "path" in c:
            code, headers, body = get(base + c["path"], c.get("send"))
            if "follow" in c:  # the first link of the page that matches, asked in its place
                m = re.search(c["follow"], body.decode("utf-8", "replace"))
                code, headers, body = get(base + m.group(0)) if m else (0, {}, b"")
            add(c["name"], expect(c, code, headers, body.decode("latin-1" if c.get("binary") else "utf-8", "replace")), started, logs())
        elif "exec" in c:
            got = shell.run(["docker", "exec", name, *shlex.split(c["exec"])], ctx.dir, limit=c.get("limit", 60))
            add(c["name"], expect({k: v for k, v in c.items() if k != "status"}, None, {}, shell.clean(got.output)), started, shell.tail(got.output))


def _ready(ctx: Context, conf: dict, name: str, port: int | None) -> tuple[str, bool, str]:
    """Waits until the container answers: (its address, whether it does, what it said last)."""
    base, ready, last, started = "", False, "it did not start", time.monotonic()
    if port:
        where = shell.run(["docker", "port", name, str(port)], ctx.dir, limit=30).output.split()
        base = f"http://{where[0]}" if where else ""
    until = time.monotonic() + conf.get("within", 60)
    while time.monotonic() < until:
        state = shell.run(["docker", "inspect", "--format", "{{.State.Running}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", name], ctx.dir, limit=30).output.split()
        if not state or state[0] != "true":
            last = "it stopped by itself"
            break
        if conf.get("health"):
            code, _, body = get(base + conf["health"])
            ready, last = code == 200, f"{conf['health']} answered {code or 'nothing'}: {body.decode('utf-8', 'replace')[:200]}"
        elif len(state) > 1:
            ready, last = state[1] == "healthy", f"its HEALTHCHECK says {state[1]}"
        else:  # nothing to ask: it still runs after a few seconds
            ready = time.monotonic() - started > 5
        if ready:
            break
        time.sleep(0.3)
    return base, ready, last

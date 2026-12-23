"""The container image: built as it ships, started as a stranger would, and asked what it should
answer. What to ask is tests/image.toml (docs/v2/spec.md § 8.6); without that file, it must build,
start, and turn healthy when it has a HEALTHCHECK."""

from __future__ import annotations

import json
import re
import shlex
import time
import tomllib
import urllib.error
import urllib.request

from .. import shell
from . import Context, Outcome, Test

FILE = "tests/image.toml"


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
    return wrong


def _list(v) -> list[str]:
    return [] if v is None else [v] if isinstance(v, str) else list(v)


def run(ctx: Context, only: list[str] | None = None) -> Outcome:
    path = ctx.dir / FILE
    conf = tomllib.loads(path.read_text()) if path.is_file() else {}
    tag = f"standards-image-{ctx.out.name.lower()}"
    names: list[str] = []
    target = f" --target {shlex.quote(conf['target'])}" if conf.get("target") else ""
    built = ctx.shell(f"docker build -t {tag}{target} .")
    if not built.ok:
        return Outcome(broken=shell.tail(built.output, 80, 8000), broken_command=f"{ctx.where()}docker build{target} .")
    out = Outcome(tests=[Test(id="builds", name="the image builds", seconds=built.seconds, command=f"{ctx.where()}docker build{target} .")])

    def add(name: str, wrong: list[str], started: float, output: str | None = None) -> None:
        if only is None or name in only:
            out.tests.append(Test(id=name, name=name, seconds=time.monotonic() - started, verdict="failed" if wrong else "passed",
                                  message="; ".join(wrong)[:600] or None, output=output if wrong else None, file=FILE if path.is_file() else "Dockerfile",
                                  command="standards run image"))

    try:
        about = json.loads(shell.run(["docker", "image", "inspect", tag], ctx.dir, limit=60).output)[0]["Config"]
        checks = conf.get("check", [])
        if conf.get("start", True):
            _started(ctx, conf, tag, names, about, checks, add)
        for c in [c for c in checks if "run" in c]:  # a container of its own, to its end
            started = time.monotonic()
            env = [x for k, v in c.get("env", {}).items() for x in ("-e", f"{k}={v}")]
            entry = ["--entrypoint", c["entrypoint"]] if "entrypoint" in c else []
            done = shell.run(["docker", "run", "--rm", *env, *entry, tag, *shlex.split(c["run"])], ctx.dir, limit=c.get("limit", 60))
            wrong = expect({k: v for k, v in c.items() if k != "status"}, None, {}, shell.clean(done.output))
            if "exit" in c and done.code != c["exit"]:
                wrong.insert(0, f"ended with {done.code}, not {c['exit']}")
            add(c["name"], wrong, started, shell.tail(done.output))
        started = time.monotonic()
        config = conf.get("config", {})
        have = {"user": about.get("User") or "root", "volumes": sorted(about.get("Volumes") or {}), "healthcheck": " ".join((about.get("Healthcheck") or {}).get("Test") or [])}
        for key, wanted in config.items():
            ok = wanted in have[key] if key == "healthcheck" else have[key] == (sorted(wanted) if key == "volumes" else wanted)
            add(f"the image's {key}", [] if ok else [f"is {have[key]!r}, not {wanted!r}"], started)
    finally:
        for n in names:
            shell.run(["docker", "rm", "-f", "-v", n], ctx.dir, limit=60)
        shell.run(["docker", "rmi", "-f", tag], ctx.dir, limit=60)
    return out


def _started(ctx: Context, conf: dict, tag: str, names: list[str], about: dict, checks: list[dict], add) -> None:
    started = time.monotonic()
    name = tag + "-app"
    names.append(name)
    port = conf.get("port") or next((int(p.split("/")[0]) for p in sorted(about.get("ExposedPorts") or {})), None)
    env = [x for k, v in conf.get("env", {}).items() for x in ("-e", f"{k}={v}")]
    published = ["-p", f"127.0.0.1::{port}"] if port else []
    done = shell.run(["docker", "run", "-d", "--name", name, *published, *env, tag], ctx.dir, limit=120)
    base = ""
    if done.ok and port:
        where = shell.run(["docker", "port", name, str(port)], ctx.dir, limit=30).output.split()
        base = f"http://{where[0]}" if where else ""
    ready, last = False, "it did not start"
    until = time.monotonic() + conf.get("within", 60)
    while done.ok and time.monotonic() < until:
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
    logs = lambda: shell.tail(shell.run(["docker", "logs", "--tail", "60", name], ctx.dir, limit=30).output, 60, 8000)
    add("the image starts with nothing configured" if not conf.get("env") else "the image starts", [] if ready else [last], started, None if ready else logs())
    if not ready:
        return
    for c in checks:
        started = time.monotonic()
        if "path" in c:
            code, headers, body = get(base + c["path"], c.get("send"))
            if "follow" in c:  # the first link of the page that matches, asked in its place
                m = re.search(c["follow"], body.decode("utf-8", "replace"))
                code, headers, body = get(base + m.group(0)) if m else (0, {}, b"")
            add(c["name"], expect(c, code, headers, body.decode("latin-1" if c.get("binary") else "utf-8", "replace")), started, logs())
        elif "exec" in c:
            got = shell.run(["docker", "exec", name, *shlex.split(c["exec"])], ctx.dir, limit=c.get("limit", 60))
            add(c["name"], expect({k: v for k, v in c.items() if k != "status"}, None, {}, shell.clean(got.output)), started, shell.tail(got.output))

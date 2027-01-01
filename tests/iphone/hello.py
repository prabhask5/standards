#!/usr/bin/env python3
"""An empty repository becomes an iPhone app with the one command, and goes through every suite of an app on a Mac:
what each app of a repository does, with an app that is made for it. `hello.py [SUITE …]` runs only those."""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / "ci"))
from standards_ci import config, discover, job, plan, report, shell, wait  # noqa: E402

TOOK: list[str] = []


def timed(run):
    """What each of the longer commands took, for the end of the log: Apple's differ from one Mac to the next."""
    def of(command, *a, **kw):
        done = run(command, *a, **kw)
        if str(command).startswith("cat ") and "measured.json" in command:
            TOOK.append(f"measured: {done.output.strip()}")
        if done.seconds >= 20:
            said = command if isinstance(command, str) else " ".join(map(str, command))
            words = re.sub(r"/\S*/|-(skip|clonedS|IDE)\S+( /\S+)?|[A-Z_]+=\S+|-destination platform=\S+ \S+", "", said)
            tried = re.findall(r"^.*(?:Restarting after|failed to|Failed to|timed out|Timed out).*$", done.output, re.M)
            if "test-without-building" in said and not done.ok:
                tried.append(" | ".join(x.strip() for x in done.output.splitlines()[-60:] if re.search(r"rror|◇|✘|✔|Crash|hang|nexpected|started\\.|passed|failed", x))[-1500:])
            TOOK.append(f"{done.seconds:.0f} s: {' '.join(words.split())[:150]}" + "".join(f"\n    {x.strip()[:1500]}" for x in dict.fromkeys(tried[:3])))
        return done
    return of


def make(root: Path) -> None:
    run = lambda *a: subprocess.run(a, cwd=root, check=True)
    run("git", "init", "-q", "-b", "main")
    run(sys.executable, str(HERE / "ci/standards.py"), "iphone", "new", "--name", "Hello", "--id", "hello", "--with", "widgets,share,notifications")
    ci = root / "tests/ci.toml"
    said = ci.read_text(encoding="utf-8")
    assert said.count("\n[iphone]\n") + said.startswith("[iphone]\n") == 1, "where [iphone] is"
    ci.write_text(re.sub(r"(?m)^\[iphone\]$", '[iphone]\nlaunch = { day = "#f4efe6", night = "#2b2516" }', said), encoding="utf-8")
    four_groups(root / "ios/App/Icon.icon")
    run("git", "add", "-A")
    run("git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", "commit", "-qm", "An iPhone app")


def four_groups(icon: Path) -> None:
    """As many as Xcode allows: what a preview puts in front has to find its place."""
    said = json.loads((icon / "icon.json").read_text(encoding="utf-8"))
    for n, colour in enumerate(("#ffcc00", "#ff6644", "#66ddaa")):
        (icon / f"Assets/dot-{n}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024"><circle cx="{232 + 280 * n}" cy="200" r="90" fill="{colour}"/></svg>', encoding="utf-8")
        said["groups"].append({"layers": [{"image-name": f"dot-{n}.svg", "name": f"dot-{n}"}], "shadow": {"kind": "neutral", "opacity": 0.5}, "translucency": {"enabled": False, "value": 0.5}})
    assert len(said["groups"]) == 4, "the icon's groups"
    (icon / "icon.json").write_text(json.dumps(said, indent=2), encoding="utf-8")


def first_frame(app: Path) -> bool:
    """Xcode took the catalog with the first frame's colour, by day and by night, and the app names it."""
    folder = Path(tempfile.mkdtemp(dir=os.environ.get("RUNNER_TEMP")))
    subprocess.run(["ditto", "-xk", app, folder], check=True)
    built = min((p.parent for p in folder.rglob("Info.plist")), key=lambda p: len(p.parts))
    names = plistlib.loads((built / "Info.plist").read_bytes()).get("UILaunchScreen", {}).get("UIColorName")
    has = json.loads(subprocess.run(["xcrun", "assetutil", "--info", built / "Assets.car"], check=True, capture_output=True).stdout)
    colours = [x for x in has if x.get("AssetType") == "Color" and x.get("Name") == names]
    print(f"first frame: {names}, {[(x.get('Appearance'), x.get('Color components')) for x in colours]}")
    return bool(names) and len(colours) == 2


def signs(app: Path, out: Path) -> bool:
    """Apple's own codesign signs what was built, by a certificate of a stand-in for Apple, as a version and as a
    preview; then it is looked at as an iPhone would."""
    sys.path[:0] = [str(HERE / "tests"), str(HERE / "tests/fakes/iphone")]
    import appstore as fake
    import test_signing as stand
    from standards_ci import appstore, signing
    folder = Path(tempfile.mkdtemp(dir=os.environ.get("RUNNER_TEMP")))
    api = fake.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256").decode()
    key = fake.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode()
    store = fake.AppStore(api)
    server, page, hub = fake.serve(store), stand.Page(app.read_bytes()), stand.Hub()
    page.work["apps"] = [{**page.app("hello"), "name": "Hello"}]
    page.work["apps"][0]["built"].append(page.main(stand.C, 41))
    page.work["wanted"] = [{"app": "hello", "pull": 41}]
    hub.tags = {"hello": {"1.0.0": stand.A}}
    signing.github.get, signing.github.every, signing.github.call = hub.get, hub.every, hub.call
    signer = signing.Signer(page, appstore.Apple("issuer", "KEY1", api, f"http://127.0.0.1:{server.server_address[1]}"), key, folder)
    try:
        signer.run()
    finally:
        signer.keys.forget()
        server.shutdown()
    for e in signer.events:
        print({k: e.get(k) for k in ("is", "version", "pull", "ends", "size", "title", "text")}, flush=True)
    for about, ipa in page.signed:
        (out / f"hello-{about.get('pull') or about['version']}.ipa").write_bytes(ipa)
    print("asked for the issuer:", "GET issuer" in store.asked)
    return [e["is"] for e in signer.events] == ["try", "version"]


def main(only: list[str]) -> int:
    root = Path(tempfile.mkdtemp(prefix="hello-", dir=os.environ.get("RUNNER_TEMP"))).resolve() / "hello"
    root.mkdir()
    make(root)
    shell.run = timed(shell.run)
    out = Path(os.environ.get("STANDARDS_KEEP") or root.parent / "out")
    records = []
    for name, suite in discover.suites(root, config.load(root)).items():
        if not name.startswith("iphone-") or only and name not in only:
            continue
        r = job.run(root, {"id": name, "tier": plan.tier(suite)}, suite, out)
        print(f"{job.state(r)}: {name}, {r['runner_seconds']:.0f} s", *(f"\n    {t['verdict']}: {t['name']}, {t['seconds']:.1f} s" for t in r["tests"]), *(f"\n    {s['name']}: {s['error']}" for s in r["steps"] if not s["ok"]), sep="", flush=True)
        records.append(r)
    for r in records:
        TOOK.extend(f"{r['suite']}, {x['name']}: " + " | ".join(str(x.get("error")).splitlines())[-2500:] for x in r["steps"] if not x["ok"])
        TOOK.extend(t["name"] for t in r["tests"] if r["suite"] == "iphone-budgets")
    for n, f in enumerate(report.failures({"jobs": records}), 1):
        print(wait.say(f, n))
    opens = True
    if not only and sys.platform == "darwin":  # as an agent opens it, to use it
        done = shell.run([sys.executable, str(HERE / "ci/standards.py"), "iphone", "open", "notes", "--picture", ".qa/notes.png"], root, limit=900)
        opens = done.ok and (root / ".qa/notes.png").stat().st_size > 10_000
        print(shell.tail(done.output, 10, 2000))
    app = next(iter(out.rglob("app/app.zip")), None)
    signed = True
    if app and sys.platform == "darwin":
        try:
            signed = first_frame(app) and signs(app, out)
        except Exception:
            signed = False
            traceback.print_exc(limit=-3)
    print("What took longest:", *TOOK, sep="\n")
    for r in records:
        for t in r["tests"]:
            if t["verdict"] == "flaky":
                print(f"flaky: {t['name']}: {' '.join((t.get('output') or t.get('message') or '').split())[:400]}")
    shutil.rmtree(root.parent, ignore_errors=True)
    print(json.dumps({r["suite"]: job.state(r) for r in records}))
    return 0 if signed and opens and records and all(job.state(r) == "passed" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

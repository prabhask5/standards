#!/usr/bin/env python3
"""An empty repository becomes an iPhone app with the one command, and goes through every suite of an app on a Mac:
what each app of a repository does, with an app that is made for it. `hello.py [SUITE …]` runs only those."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / "ci"))
from standards_ci import config, discover, job, plan, report, wait  # noqa: E402


def make(root: Path) -> None:
    run = lambda *a: subprocess.run(a, cwd=root, check=True)
    run("git", "init", "-q", "-b", "main")
    run(sys.executable, str(HERE / "ci/standards.py"), "iphone", "new", "--name", "Hello", "--id", "hello", "--with", "widgets,share,notifications")
    run("git", "add", "-A")
    run("git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", "commit", "-qm", "An iPhone app")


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
    if os.environ.get("GITHUB_ACTIONS"):  # this Mac is thrown away: it may trust the stand-in
        for words in (["authorizationdb", "write", "com.apple.trust-settings.admin", "allow"], ["add-trusted-cert", "-d", "-r", "trustRoot", "-k", "/Library/Keychains/System.keychain", str(store.dir / "ca.pem")]):
            subprocess.run(["sudo", "security", *words], check=True)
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
    return [e["is"] for e in signer.events] == ["try", "version"]


def main(only: list[str]) -> int:
    root = Path(tempfile.mkdtemp(prefix="hello-", dir=os.environ.get("RUNNER_TEMP"))).resolve() / "hello"
    root.mkdir()
    make(root)
    out = Path(os.environ.get("STANDARDS_KEEP") or root.parent / "out")
    records = []
    for name, suite in discover.suites(root, config.load(root)).items():
        if not name.startswith("iphone-") or only and name not in only:
            continue
        r = job.run(root, {"id": name, "tier": plan.tier(suite)}, suite, out)
        print(f"{job.state(r)}: {name}, {r['runner_seconds']:.0f} s", *(f"\n    {t['verdict']}: {t['name']}, {t['seconds']:.1f} s" for t in r["tests"]), *(f"\n    {s['name']}: {s['error']}" for s in r["steps"] if not s["ok"]), sep="", flush=True)
        records.append(r)
    for n, f in enumerate(report.failures({"jobs": records}), 1):
        print(wait.say(f, n))
    app = next(iter(out.rglob("app/app.zip")), None)
    signed = signs(app, out) if app and sys.platform == "darwin" else True
    shutil.rmtree(root.parent, ignore_errors=True)
    print(json.dumps({r["suite"]: job.state(r) for r in records}))
    return 0 if signed and records and all(job.state(r) == "passed" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""An empty repository becomes an iPhone app with the one command, and goes through every suite of an app on a Mac:
what each app of a repository does, with an app that is made for it. `hello.py [SUITE …]` runs only those."""

from __future__ import annotations

import json
import os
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
    def look(stop):
        import threading, time
        if stop.wait(75):
            return
        TOOK.append("PS " + " | ".join(y[:200] for y in subprocess.run(["ps", "-axo", "pid,stat,%cpu,etime,command"], capture_output=True, text=True).stdout.splitlines() if "App.app/App" in y))
        for who in ("App",):
            pid = subprocess.run(["pgrep", "-x", who], capture_output=True, text=True).stdout.split()
            for x in pid[-2:]:
                got = subprocess.run(["sample", x, "1"], capture_output=True, text=True).stdout
                graph = got[got.find("Call graph"):] or got
                lines = [re.sub(r"\s+", " ", y).strip(" +!:|")[:90] for y in graph.splitlines()]
                TOOK.append(f"SAMPLE {who}: " + " | ".join(lines)[:3800])

    def of(command, *a, **kw):
        import threading
        stop = threading.Event()
        if "-only-testing:AppTests" in str(command):
            threading.Thread(target=look, args=(stop,), daemon=True).start()
        try:
            return of_(command, *a, **kw)
        finally:
            stop.set()

    def of_(command, *a, **kw):
        done = run(command, *a, **kw)
        said = re.findall(r"^.*(?:easure|etric|testOpens).*$", done.output, re.M) if "-only-testing:Budgets" in str(command) else []
        if said:
            path = str(command[list(command).index("-resultBundlePath") + 1])
            got = subprocess.run(["xcrun", "xcresulttool", "get", "object", "--legacy", "--format", "json", "--path", path], capture_output=True, text=True)
            TOOK.append("OBJECT " + (got.stderr + " ".join(got.stdout.split()))[:1500])
            for what in ("summary", "tests"):
                got = subprocess.run(["xcrun", "xcresulttool", "get", "test-results", what, "--path", path], capture_output=True, text=True)
                TOOK.append(what + " " + (got.stderr + " ".join(got.stdout.split()))[:2500])
        if said:
            TOOK.append("SAID " + " | ".join(x.strip()[-330:] for x in dict.fromkeys(said))[:5000])
        if done.seconds >= 20:
            said = command if isinstance(command, str) else " ".join(map(str, command))
            words = re.sub(r"/\S*/|-(skip|clonedS|IDE)\S+( /\S+)?|[A-Z_]+=\S+|-destination platform=\S+ \S+", "", said)
            tried = re.findall(r"^.*(?:Restarting after|failed to|Failed to|timed out|Timed out).*$", done.output, re.M)
            if "test-without-building" in said and not done.ok and False:
                tried.append(" | ".join(x.strip() for x in done.output.splitlines()[-60:] if re.search(r"rror|◇|✘|✔|Crash|hang|nexpected|started\\.|passed|failed", x))[-1500:])
            TOOK.append(f"{done.seconds:.0f} s: {' '.join(words.split())[:150]}" + "".join(f"\n    {x.strip()[:1500]}" for x in dict.fromkeys(tried[:3])))
        return done
    return of


KC = """import Foundation
import Security
import Testing

@testable import App

nonisolated final class Box: @unchecked Sendable { var said = "" }

nonisolated func tried(_ name: String, _ call: @escaping @Sendable () -> OSStatus) {
  let box = Box()
  let done = DispatchSemaphore(value: 0)
  Thread.detachNewThread {
    box.said = String(call())
    done.signal()
  }
  let began = Date()
  let ended = done.wait(timeout: .now() + 15) == .success
  print("KC \\(name): \\(ended ? box.said : "HANGS") after \\(Date().timeIntervalSince(began))")
}

nonisolated let base: [String: String] = ["class": "genp", "svce": "try.kc", "acct": "a"]

nonisolated func q(_ more: [String: Any] = [:], account: Bool = true) -> CFDictionary {
  var all: [String: Any] = ["class": "genp", "svce": "try.kc"]
  if account { all["acct"] = "a" }
  return all.merging(more) { $1 } as CFDictionary
}

@Suite(.serialized) nonisolated struct AKeychainTests {
  @Test func one() {
    tried("find") { SecItemCopyMatching(q(["m_Limit": "m_LimitOne", "r_Data": true]), nil) }
    tried("update what is not there") { SecItemUpdate(q(), ["v_Data": Data("x".utf8)] as CFDictionary) }
    tried("delete one that is not there") { SecItemDelete(q()) }
    tried("add") { SecItemAdd(q(["v_Data": Data("x".utf8)]), nil) }
    tried("update") { SecItemUpdate(q(), ["v_Data": Data("y".utf8)] as CFDictionary) }
    tried("delete it") { SecItemDelete(q()) }
    tried("add for after the first unlock, here") { SecItemAdd(q(["v_Data": Data("x".utf8), "pdmn": "cku"]), nil) }
    tried("delete all of a service") { SecItemDelete(q(account: false)) }
    tried("delete all of a service that has none") { SecItemDelete(q(account: false)) }
  }
}
"""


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
        for x in r["steps"]:
            if not x["ok"]:
                TOOK.append(f"BROKEN {r['suite']}: " + " | ".join(str(x.get("error")).splitlines())[-2500:])
    for f in out.rglob("metrics.json"):
        TOOK.append("METRICS " + " ".join(f.read_text().split())[:2500])
    for n, f in enumerate(report.failures({"jobs": records}), 1):
        print(wait.say(f, n))
    app = next(iter(out.rglob("app/app.zip")), None)
    signed = True
    if app and sys.platform == "darwin":
        try:
            signed = signs(app, out)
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
    return 0 if signed and records and all(job.state(r) == "passed" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["iphone-build", "iphone-unit", "iphone-budgets"]))

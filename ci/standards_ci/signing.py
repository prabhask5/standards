"""Signing iPhone apps: the one place with Apple's keys (ARCHITECTURE.md § iPhone apps, Signing). It never runs a
line of an app: it takes what the pipeline built, writes in who it is, signs it and gives it to the page it is
installed from.

It is told nothing: each time it looks at what the page has, what the repositories tagged and what Apple says, and
does what is missing. So one that was missed, or stopped in the middle, is done by the next."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

from . import agents, appstore, github, iphone
from .appstore import Away, Refused

RENEW_DAYS = 45
CELLS = 26     # what the page's bar has
VERSION = re.compile(rf"^{re.escape(iphone.TAG)}(\d+)\.(\d+)\.(\d+)$")
# How a signing goes, with what each step takes of the bar and of the time.
STEPS = [("taken", 3), ("apple", 6), ("named", 1), ("signed", 6), ("checked", 3), ("given", 7)]
WAITS = (0, 60, 300)  # seconds before each try; what fails three times is said, and tried again every hour
SECONDS = 50


def number(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


# ---- The page it is installed from ----------------------------------------------------------------------


class Page:
    """Where the apps are installed from: the dashboard (`/hooks/apps/ci/…`), which knows a run by GitHub's word."""

    def __init__(self, origin: str):
        self.origin, self.word, self.at = origin.rstrip("/"), "", 0.0

    def signed_in(self) -> str:
        if time.time() - self.at > 4 * 60:  # GitHub's word is good for five minutes
            self.word, self.at = proof("standards-dashboard"), time.time()
        return self.word

    def call(self, method: str, path: str, body: bytes | None = None, about: dict | None = None, to: Path | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.signed_in()}", "User-Agent": "standards"}
        if about is not None:
            headers["X-About"] = base64.b64encode(json.dumps(about).encode()).decode()
        for n in range(1, appstore.TRIES + 1):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{self.origin}/hooks/apps/ci/{path}", data=body, method=method, headers=headers), timeout=300) as r:
                    if to:
                        with to.open("wb") as f:
                            shutil.copyfileobj(r, f)
                        return {}
                    got = r.read()
                    return json.loads(got) if got else {}
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                if e.code == 409:
                    return json.loads(text)
                if e.code < 500:
                    raise Away(f"the page answered {e.code}: {text.strip()[:200]}") from None
                reason = f"the page answered {e.code}"
            except OSError as e:
                reason = f"the page could not be reached: {type(e).__name__}"
            if n < appstore.TRIES:
                time.sleep(float(os.environ.get("STANDARDS_PAUSE", 5)) * n)
        raise Away(reason)

    def tell(self, **said) -> None:
        self.call("POST", "told", json.dumps(said).encode())


def there() -> Page | None:
    """This standard's dashboard, where it has one."""
    at = agents.dashboard()
    return Page(at) if at else None


def proof(audience: str) -> str:
    """GitHub's word for which run this is."""
    if os.environ.get("STANDARDS_PROOF"):  # a test's, in place of GitHub's
        return os.environ["STANDARDS_PROOF"]
    ask, bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not ask or not bearer:
        raise Away("this is not a run of GitHub's that may say who it is")
    with urllib.request.urlopen(urllib.request.Request(f"{ask}&audience={audience}", headers={"Authorization": f"Bearer {bearer}"}), timeout=30) as r:
        return json.load(r)["value"]


# ---- What is due ----------------------------------------------------------------------------------------


def due(app: dict, tags: dict[str, str], phones: list[str], today: date) -> list[dict]:
    """What has to be signed of one app, in this order: {"why", "version" or "pull", "commit", "file", …}.
    `tags` is each version its repository tagged, with its commit; `phones` the iPhones that can open apps."""
    out: list[dict] = []
    if not phones or app["ended"]:
        return out
    have = {v["version"]: v for v in app["versions"]}
    built = {b["commit"]: b for b in app["built"] if not b["pull"]}
    for version in sorted((v for v in tags if v not in have), key=number):
        commit = tags[version]
        if have and number(version) < min(number(v) for v in have):
            continue  # one that went long ago
        again = next((v for v in have.values() if v["commit"] == commit and v["file"]), None)
        if commit in built:
            out.append({"why": "version", "version": version, "commit": commit, "file": built[commit]["file"], "sha": built[commit]["sha"]})
        elif again:
            out.append({"why": "back", "version": version, "commit": commit, "file": again["file"], "sha": again["sha"], "from": again["version"]})
    offered = [v for v in have.values() if not v.get("gone")]  # (one that was withdrawn is signed for nobody)
    if not any(o["why"] in ("version", "back") for o in out) and offered:
        newest = max(offered, key=lambda v: number(v["version"]))
        why = ("renew" if (date.fromisoformat(newest["ends"]) - today).days <= RENEW_DAYS else
               "phones" if set(phones) - set(newest["phones"]) else "")
        if why and newest["file"]:
            out.append({"why": why, "version": newest["version"], "commit": newest["commit"], "file": newest["file"], "sha": newest["sha"], "notes": newest["notes"]})
    return out


def whose(app: dict, phones: list[dict], which: str = "phones") -> list[dict]:
    """The iPhones an app is signed for: the owner's own, and those of whoever it is shared with. What a pull request
    makes of it is for the owner's alone (`mine`). A dashboard from before sharing says neither: then it is all."""
    return [p for p in phones if which not in app or p["id"] in app[which]]


def next_version(tags: dict[str, str] | list[str], kind: str = "minor") -> str:
    """1.N.P: a merge is the next N, a fix asked for as one and going back are the next P."""
    if not tags:
        return "1.0.0"
    major, minor, patch = max(number(v) for v in tags)
    return {"minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}", "major": f"{major + 1}.0.0"}[kind]


def tags_of(repo: str) -> dict[str, str]:
    out = {}
    for ref in github.get(f"repos/{repo}/git/matching-refs/tags/{iphone.TAG}"):
        m = VERSION.match(ref["ref"].removeprefix("refs/tags/"))
        if m:
            at = ref["object"]
            out[".".join(m.groups())] = github.get(f"repos/{repo}/git/tags/{at['sha']}")["object"]["sha"] if at["type"] == "tag" else at["sha"]
    return out


def notes_of(repo: str, since: str | None, to: str) -> list[dict]:
    """What is new: the pull requests between two commits that changed the app, in their own words."""
    if not since or since == to:
        return []
    out, seen = [], set()
    for c in reversed(github.get(f"repos/{repo}/compare/{since}...{to}", per_page=100).get("commits", [])):
        for p in github.get(f"repos/{repo}/commits/{c['sha']}/pulls"):
            if p["number"] in seen or not p.get("merged_at"):
                continue
            seen.add(p["number"])
            if any(f["filename"].startswith("ios/") for f in github.every(f"repos/{repo}/pulls/{p['number']}/files")):
                out.append({"text": p["title"][:200], "pull": p["number"], **({"fix": True} if re.match(r"(?i)fix|.*\bno longer\b", p["title"]) else {})})
    return out[:12]


# ---- One app --------------------------------------------------------------------------------------------


def issuers(said: str) -> list[bytes]:
    """The certificates a certificate says it was issued by. codesign needs them beside it, and a new Mac may not have
    Apple's newest. What cannot be had is left to codesign: most Macs have it."""
    out = []
    for address in re.findall(r"CA Issuers - URI:(http\S+)", said):
        try:
            with urllib.request.urlopen(address, timeout=30) as a:
                out.append(a.read(100_000))
        except (OSError, http.client.HTTPException):
            pass
    return out


class Keys:
    """A keychain that lives as long as this does, with the certificate and its key."""

    def __init__(self, folder: Path, key: str):
        self.folder, self.word = folder, secrets.token_hex(16)
        self.key = folder / "key.pem"
        self.key.touch(0o600)
        self.key.write_text(key)
        self.chain = folder / "signing.keychain-db"
        self.name = ""
        self.before: list[str] = []

    def hold(self, certificate: bytes) -> str:
        """The certificate's name in the keychain."""
        name = hashlib.sha1(certificate).hexdigest().upper()
        if self.name == name:
            return name
        pem, p12 = self.folder / "certificate.pem", self.folder / "both.p12"
        pem.write_bytes(appstore.openssl("x509", "-inform", "DER", given=certificate))
        appstore.openssl("pkcs12", "-export", "-inkey", str(self.key), "-in", str(pem), "-out", str(p12), "-passout", f"pass:{self.word}",
                         "-keypbe", "PBE-SHA1-3DES", "-certpbe", "PBE-SHA1-3DES", "-macalg", "sha1")  # what macOS reads, whichever OpenSSL writes it
        run = lambda *a: tool(["security", *a])
        if not self.chain.exists():
            run("create-keychain", "-p", self.word, str(self.chain))
            run("set-keychain-settings", "-lut", "3600", str(self.chain))
            self.before = [x.strip().strip('"') for x in run("list-keychains", "-d", "user").splitlines() if x.strip()]
            run("list-keychains", "-d", "user", "-s", str(self.chain), *self.before)
        run("unlock-keychain", "-p", self.word, str(self.chain))
        run("import", str(p12), "-k", str(self.chain), "-P", self.word, "-T", "/usr/bin/codesign")
        run("set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", self.word, str(self.chain))
        p12.unlink()
        for who in issuers(appstore.openssl("x509", "-inform", "DER", "-noout", "-text", given=certificate).decode()):
            (self.folder / "issuer.cer").write_bytes(who)
            subprocess.run(["security", "add-certificates", "-k", str(self.chain), str(self.folder / "issuer.cer")], capture_output=True)  # it may be there
        self.name = name
        return name

    def forget(self) -> None:
        if self.chain.exists():
            if self.before:
                subprocess.run(["security", "list-keychains", "-d", "user", "-s", *self.before], capture_output=True)
            subprocess.run(["security", "delete-keychain", str(self.chain)], capture_output=True)
        self.key.unlink(missing_ok=True)


class Broken(Exception):
    """The app cannot be signed as it was built."""


def tool(command: list[str]) -> str:
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise Broken(f"{Path(command[0]).name} {command[1] if len(command) > 1 else ''}: {(done.stderr or done.stdout).strip()[-400:]}")
    return done.stdout


def unpack(file: Path, to: Path) -> Path:
    """The .app of what the pipeline built, or of an .ipa that was signed before."""
    with zipfile.ZipFile(file) as z:
        if sum(i.file_size for i in z.infolist()) > 2_000_000_000 or any(i.filename.startswith("/") or ".." in Path(i.filename).parts for i in z.infolist()):
            raise Broken("it is not an app")
        for i in z.infolist():
            at = Path(z.extract(i, to))
            mode = i.external_attr >> 16
            if (mode & 0o170000) == 0o120000:  # a link, inside the app or nowhere
                where = at.read_text()
                at.unlink()
                if not (at.parent / where).resolve().is_relative_to(to.resolve()):
                    raise Broken("it links out of itself")
                at.symlink_to(where)
            elif mode & 0o777 and at.is_file():
                at.chmod(mode & 0o777)
    found = [*to.glob("*.app"), *to.glob("Payload/*.app")]
    if len(found) != 1:
        raise Broken("it is not an app")
    return found[0]


def dress(at: Path, app: iphone.App, what: dict) -> dict[Path, str]:
    """Writes who it is into the app and each of its parts: {the bundle: its name at Apple}. A preview always gets a
    preview's name here, whatever it was built as."""
    preview = bool(what.get("pull"))
    if not preview:  # a version built before `released` left them out, which comes back or is signed anew
        (at / "steps.json").unlink(missing_ok=True)
    names = {}
    for bundle in [at, *sorted((at / "PlugIns").glob("*.appex"))]:
        part = "" if bundle == at else bundle.stem
        if part and part not in iphone.PARTS:
            raise Broken(f"it has a part that is none of {', '.join(iphone.PARTS)}: {part}")
        file = bundle / "Info.plist"
        info = plistlib.loads(file.read_bytes())
        name = app.bundle(part, preview)
        info.update({"CFBundleIdentifier": name, "CFBundleShortVersionString": what.get("version") or "0.0.0", "CFBundleVersion": str(what["build"]), "CFBundleDisplayName": app.name + (f" #{what['pull']}" if preview else ""),
                     "StandardsVersion": what.get("version") or "0.0.0", "StandardsPreview": what.get("pull") or 0, "StandardsUpdates": what["updates"], "StandardsKey": what["key"], "StandardsEnds": what["ends"]})
        for group in info.get("CFBundleURLTypes", []):  # the links of a preview open the preview: its own name alone
            mine = group.get("CFBundleURLName") == "standards"
            group["CFBundleURLSchemes"] = [name] if mine else [] if preview else group["CFBundleURLSchemes"]
        file.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        names[bundle] = name
    return names


def of_profile(content: bytes) -> dict:
    """What a profile says: a property list inside Apple's signature."""
    start, end = content.find(b"<?xml"), content.find(b"</plist>")
    if start < 0 or end < 0:
        raise Broken("Apple's profile cannot be read")
    return plistlib.loads(content[start:end + 8])


def sign(at: Path, names: dict[Path, str], app: iphone.App, profiles: dict[str, bytes], identity: str, chain: Path, preview: bool, domain: str, folder: Path) -> None:
    """Every part inside, then the app around them."""
    inside = [p for p in at.rglob("*") if not p.is_symlink() and (p.suffix in (".framework", ".dylib"))]
    base = ["codesign", "--force", "--sign", identity, "--keychain", str(chain), "--timestamp=none", "--generate-entitlement-der"]
    for old in at.rglob("_CodeSignature"):
        shutil.rmtree(old, ignore_errors=True)
    for p in sorted(inside, key=lambda p: -len(p.parts)):
        tool([*base, str(p)])
    for bundle in sorted(names, key=lambda b: -len(b.parts)):
        part, content = "" if bundle == at else bundle.stem, profiles[names[bundle]]
        (bundle / "embedded.mobileprovision").write_bytes(content)
        team = of_profile(content)["TeamIdentifier"][0]
        rights = folder / f"{part or 'App'}.entitlements"
        rights.write_bytes(plistlib.dumps(iphone.entitlements(app, part, preview, team, domain)))
        tool([*base, "--entitlements", str(rights), str(bundle)])


def allowed(asked, given) -> bool:
    """Whether a profile gives what is asked for; `*` at the end of a name stands for all of them."""
    if isinstance(asked, list):
        return isinstance(given, list) and all(any(allowed(a, g) for g in given) for a in asked) or given == "*"
    if isinstance(asked, str) and isinstance(given, str) and given.endswith("*"):
        return asked.startswith(given[:-1])
    return asked == given


def check(at: Path, names: dict[Path, str], udids: list[str], today: date) -> str:
    """What an iPhone would look at before it opens the app; the day it stops opening."""
    ends = []
    for bundle, name in names.items():
        tool(["codesign", "--verify", "--strict", "--verbose=2", str(bundle)])
        said = plistlib.loads(tool(["codesign", "-d", "--entitlements", "-", "--xml", str(bundle)]).encode())
        profile = of_profile((bundle / "embedded.mobileprovision").read_bytes())
        for right, value in said.items():
            if right not in profile["Entitlements"] or not allowed(value, profile["Entitlements"][right]):
                raise Broken(f"{name} asks for {right}, which its profile does not give")
        if said.get("application-identifier") != f"{profile['TeamIdentifier'][0]}.{name}":
            raise Broken(f"{name} is signed as another app")
        missing = {u.upper() for u in udids} - {u.upper() for u in profile.get("ProvisionedDevices", [])}
        if missing:
            raise Broken(f"{name} does not open on {len(missing)} of the iPhones")
        ends.append(profile["ExpirationDate"].date())
    if min(ends) <= today:
        raise Broken("its profile has ended")
    return min(ends).isoformat()


def pack(at: Path, to: Path) -> bytes:
    """An .ipa: the app in a folder called Payload. The same input gives the same file."""
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(at.rglob("*")):
            name = f"Payload/{at.name}/{f.relative_to(at)}"
            if f.is_symlink() or f.is_file():
                i = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
                i.compress_type = zipfile.ZIP_DEFLATED
                i.external_attr = (0o120777 if f.is_symlink() else 0o100000 | (f.stat().st_mode & 0o777)) << 16
                z.writestr(i, os.readlink(f) if f.is_symlink() else f.read_bytes())
    return to.read_bytes()


# ---- All of it ------------------------------------------------------------------------------------------


class Signer:
    def __init__(self, page: Page, store: appstore.Apple, key: str, folder: Path, today: date | None = None, say=print):
        self.page, self.store, self.folder, self.say = page, store, folder, say
        self.keys = Keys(folder, key)
        self.today = today or datetime.now(timezone.utc).date()
        self.events: list[dict] = []
        self.failed = 0

    def run(self) -> int:
        """Everything that is due. An app that cannot be signed never holds up another."""
        work = self.page.call("GET", "work")
        self.had = work.get("apple")
        phones = self.phones(work["phones"])
        ready = [p for p in phones if p["state"] == "ready"]
        certificate = None
        for app in work["apps"]:
            tags, todo = {}, []
            try:
                tags = tags_of(app["repo"])
                self.pulls(app)
                for w in [w for w in work["wanted"] if w["app"] == app["id"]]:
                    if w.get("back"):
                        self.back(app, tags, w["back"])
                        self.page.tell(unwanted={"app": app["id"], "what": {"back": w["back"]}}, made={"app": app["id"]})
                    b = next((b for b in app["built"] if b["pull"] and b["pull"] == w.get("pull")), None)
                    if b and whose(app, ready, "mine"):
                        todo.append({"why": "try", "pull": b["pull"], "commit": b["commit"], "file": b["file"], "sha": b["sha"], "title": b["title"], "notes": b["notes"]})
                    elif w.get("pull") and not b:
                        self.page.tell(unwanted={"app": app["id"], "what": {"pull": w["pull"]}}, made={"app": app["id"], "pull": w["pull"]})
                todo += due(app, tags, [p["id"] for p in whose(app, ready)], self.today)
            except (github.Error, Away) as e:
                self.trouble(app, {}, e)
                continue
            for what in todo:
                try:
                    certificate = certificate or self.store.certificate(self.keys.key)
                    self.one(app, what, tags, whose(app, ready, "mine" if what.get("pull") else "phones"), certificate)
                except (Away, Refused, Broken, github.Error, OSError) as e:
                    self.trouble(app, what, e)
                except Exception:  # what nobody thought of is ours, and says so in the log
                    self.say(re.sub(r"(?i)" + re.escape(app["id"]) + "|" + re.escape(app["repo"]) + "|" + re.escape(app["name"]), "…", traceback.format_exc()[-1500:]))
                    self.trouble(app, what, Away("signing itself failed"))
        return self.failed

    def phones(self, listed: list[dict]) -> list[dict]:
        if not listed:
            return []
        try:
            at_apple = self.store.phones(listed)
        except Refused as e:
            self.failed += 1
            self.say(f"The iPhones: {e.title}")
            self.events.append({"is": "refused", "title": e.title})
            self.page.tell(apple={"trouble": {"title": e.title, "text": e.text, **_link(e.link)}})
            return []
        if (self.had or {}).get("trouble"):
            self.page.tell(apple={"trouble": None})
        out = [{**p, "apple": at_apple[p["udid"]]["id"], "state": at_apple[p["udid"]]["state"]} for p in listed]
        self.page.tell(phones=[{"id": p["id"], "state": "signing" if p["state"] == "ready" and was["state"] != "ready" else p["state"]} for p, was in zip(out, listed, strict=True)])
        self.new = [p for p, was in zip(out, listed, strict=True) if p["state"] == "ready" and was["state"] != "ready"]
        return out

    new: list[dict] = []
    had: dict | None = None  # what the dashboard knows of Apple itself

    def done(self) -> None:
        """The iPhones that were new can open everything there is."""
        if self.new and not self.failed:
            self.page.tell(phones=[{"id": p["id"], "state": "ready"} for p in self.new])
            self.events.append({"is": "phone", "phones": [p["name"] for p in self.new]})

    def pulls(self, app: dict) -> None:
        """What became of the pull requests a preview was made of."""
        for p in app["previews"]:
            if p["state"] == "closed" or p["state"] == "merged" and p.get("version"):
                continue
            now = github.get(f"repos/{app['repo']}/pulls/{p['pull']}")
            if now["state"] == "closed":
                version = next((v["version"] for v in sorted(app["versions"], key=lambda v: number(v["version"])) if any(n.get("pull") == p["pull"] for n in v["notes"])), None)
                self.page.tell(pull={"app": app["id"], "pull": p["pull"], "state": "merged" if now.get("merged_at") else "closed", **({"version": version} if version else {})})

    def back(self, app: dict, tags: dict[str, str], to: str) -> None:
        """An earlier version comes out again under a higher number: a tag on its commit, like any version."""
        if to not in tags:
            return
        version = next_version(tags, "patch")
        github.call("POST", f"repos/{app['repo']}/git/refs", {"ref": f"refs/tags/{iphone.TAG}{version}", "sha": tags[to]})
        tags[version] = tags[to]

    def one(self, app: dict, what: dict, tags: dict[str, str], phones: list[dict], certificate: dict) -> None:
        began = time.monotonic()
        called = {"app": app["id"], "pull": what.get("pull"), "version": what.get("version")}

        def at(step: str) -> None:
            cells = sum(n for s, n in STEPS[:[s for s, _ in STEPS].index(step) + 1])
            self.page.tell(making={**called, "word": "signing", "step": cells, "of": CELLS, "left": max(5, round(SECONDS * (1 - cells / CELLS)))})

        self.page.tell(making={**called, "word": "signing", "step": 1, "of": CELLS, "left": SECONDS})
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        try:
            zipped = folder / "app.zip"
            self.page.call("GET", f"file/{what['file']}", to=zipped)
            if hashlib.sha256(zipped.read_bytes()).hexdigest() != what["sha"]:
                raise Away("the app did not arrive whole")
            bundle = unpack(zipped, folder / "app")
            declared = iphone.App(**{k: v for k, v in json.loads((bundle / iphone.ABOUT).read_text()).items() if k not in ("packages", "root", "icon", "asks")})
            if declared.id != app["id"]:
                raise Broken("it was built as another app")
            at("taken")

            preview = bool(what.get("pull"))
            identity, profiles = self.keys.hold(certificate["der"]), {}
            for part in ["", *(p.stem for p in sorted((bundle / "PlugIns").glob("*.appex")))]:
                name = declared.bundle(part, preview)
                made, changed = self.store.bundle(name, f"{declared.name} {'preview ' if preview else ''}{part}", iphone.capabilities(declared, part))
                profiles[name] = self.store.profile(made, certificate["id"], [p["apple"] for p in phones], void=changed)
            at("apple")

            ends = min(of_profile(p)["ExpirationDate"].date() for p in profiles.values()).isoformat()
            build = self.page.call("POST", "number", json.dumps({"app": app["id"]}).encode())["build"]
            key = secrets.token_urlsafe(24)
            names = dress(bundle, declared, {**what, "build": build, "updates": f"{self.page.origin}/hooks/apps/u/{app['id']}", "key": key, "ends": ends})
            at("named")
            sign(bundle, names, declared, profiles, identity, self.keys.chain, preview, iphone.standard()["iphone"]["domain"], folder)
            at("signed")
            ends = check(bundle, names, [p["udid"] for p in phones], self.today)
            at("checked")

            notes = what.get("notes")
            if notes is None:
                since = max((v for v in tags if number(v) < number(what["version"])), key=number, default=None)
                notes = [{"text": f"{what['from']} again"}] if what["why"] == "back" else notes_of(app["repo"], tags.get(since), what["commit"])
            ipa = pack(bundle, folder / "app.ipa")
            said = self.page.call("POST", "signed", ipa, {**called, "build": build, "commit": what["commit"], "ends": ends, "bundle": names[bundle], "key": key, "notes": notes, "phones": [p["id"] for p in phones], "needs": plistlib.loads((bundle / "Info.plist").read_bytes()).get("MinimumOSVersion", ""), "sha": hashlib.sha256(ipa).hexdigest()})
            if said.get("refused"):
                raise Away(said["refused"])
            if preview:
                self.page.tell(unwanted={"app": app["id"], "what": {"pull": what["pull"]}})
            if what["why"] == "version":
                for n in notes:
                    if n.get("pull"):
                        self.page.tell(pull={"app": app["id"], "pull": n["pull"], "state": "merged", "version": what["version"]})
            self.events.append({"is": what["why"], **called, "name": app["name"], "repo": app["repo"], "number": app["number"], "ends": ends, "notes": [n["text"] for n in notes], "commit": what["commit"], "size": len(ipa)})
            self.say(f"App {app['number']}: {'preview' if preview else what['version']} signed ({what['why']}), {time.monotonic() - began:.0f} s, opens until {ends}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def trouble(self, app: dict, what: dict, e: Exception) -> None:
        """Said on the page in words that help, and tried again: at once by nobody, in an hour by the next look."""
        self.failed += 1
        if isinstance(e, Refused):
            title, text, link = e.title, e.text, e.link
        elif isinstance(e, Broken):
            title, text, link = "It can’t be signed as it was built", str(e), ""
        else:
            title, text, link = "Signing did not finish", "It is tried again by itself.", ""
        self.say(f"App {app['number']}: {title}" + ("" if isinstance(e, (Refused, Broken)) else f" ({type(e).__name__})"))
        if what:
            trouble = {"title": title, "text": text, "again": not isinstance(e, (Refused, Broken)), **_link(link)}
            try:
                self.page.tell(making={"app": app["id"], "pull": what.get("pull"), "version": what.get("version"), "word": "signing", "step": 0, "of": CELLS, "trouble": trouble})
            except Away:
                pass
            self.events.append({"is": "trouble", "app": app["id"], "name": app["name"], "repo": app["repo"], "number": app["number"], "pull": what.get("pull"), "version": what.get("version"), **trouble})


def _link(url: str) -> dict:
    return {"link": {"name": re.sub(r"^https://([^/]+).*", r"\1", url), "url": url}} if url else {}


def push_key_differs(work: dict) -> bool:
    """Whether the dashboard's key for notifications is another than `standards setup iphone` was given, by its ID, which is
    no secret. `own`: the dashboard has one among its own settings. One from before knows of none."""
    mine = os.environ.get("APPLE_PUSH_KEY_ID", "")
    if mine and mine == work.get("push_refused"):
        return False  # (nothing would come of it, for a day: each time takes a Mac)
    return bool(mine) and work.get("push") not in (None, "own", "" if mine == "none" else mine)


def bring_push_key(page: Page) -> None:
    """The dashboard is who sends notifications (dashboard/relay.go): it gets that one key of Apple's, and no other."""
    if not push_key_differs(page.call("GET", "work")):
        return
    mine, key = os.environ["APPLE_PUSH_KEY_ID"], os.environ.get("APPLE_PUSH_KEY", "")
    if mine != "none" and not key:
        print("The key for notifications is not there: `standards setup iphone --again` asks for it.")
        key = "missing"  # (the dashboard refuses it, and remembers that)
    said = page.call("POST", "push-key", json.dumps({} if mine == "none" else {"id": mine, "team": os.environ.get("APPLE_TEAM_ID", ""), "key": key}).encode())
    print("The dashboard did not take the key for notifications." if said.get("refused") else "The dashboard has the key for notifications." if key and mine != "none" else "The dashboard has no key for notifications any more.")


def waits(page: Page) -> str:
    """Why the signing has something to do, or nothing: asked every hour, without a Mac and without Apple's keys."""
    work = page.call("GET", "work")
    if push_key_differs(work):
        return "the key for notifications is another"
    if any(p["state"] != "ready" for p in work["phones"]):
        return "an iPhone was added"
    if work["wanted"] and work["phones"]:
        return "somebody asked"
    for app in work["apps"]:
        try:
            if due(app, tags_of(app["repo"]), [p["id"] for p in whose(app, work["phones"])], datetime.now(timezone.utc).date()):
                return f"app {app['number']} is due"
        except github.Error as e:
            print(f"App {app['number']}: its versions cannot be read ({e.status}).")
    return ""


NO_KEY = {"title": "Apple’s key is missing", "text": "Apple signs apps only for members of its Developer Program, for 99 dollars a year. Join there. Then a terminal asks for the key: standards setup iphone.",
          "link": {"name": "developer.apple.com", "url": "https://developer.apple.com/programs/enroll"}, "again": False}


def looks(page: Page, key: bool) -> str:
    """The same, and nothing before there is a key of Apple's: then the page says so, and no Mac is asked for."""
    why, had = waits(page), (page.call("GET", "work").get("apple") or {}).get("trouble") or {}
    if why and not key:
        if had.get("title") != NO_KEY["title"]:
            page.tell(apple={"trouble": NO_KEY})
        return ""
    if key and had.get("title") == NO_KEY["title"]:
        page.tell(apple={"trouble": None})
    return why


def renews(day: str, today: date) -> str:
    """The next time Apple's membership has to go on, from the day it once began or ended on: it is a year long."""
    try:
        at = date.fromisoformat(day)
    except ValueError:
        return ""
    while at < today:
        at = date(at.year + 1, at.month, min(at.day, 28) if at.month == 2 else at.day)
    return at.isoformat()


def main() -> int:
    secrets_ = [os.environ.get(k, "") for k in ("APPLE_ISSUER", "APPLE_KEY_ID", "APPLE_KEY", "APPLE_SIGNING_KEY")]
    page = there()
    if not page or not all(secrets_):
        print("Nothing is signed yet: `standards iphone setup` stores Apple's keys.")
        return 0
    folder = Path(tempfile.mkdtemp(dir=os.environ.get("RUNNER_TEMP")))
    folder.chmod(0o700)
    signer = Signer(page, appstore.Apple(*secrets_[:3]), secrets_[3], folder)
    try:
        bring_push_key(page)
        for wait in WAITS:
            time.sleep(wait)
            signer.failed, signer.events = 0, []
            failed = signer.run()
            signer.done()
            print("Nothing was due." if not signer.events else f"{len(signer.events) - failed} done, {failed} not.")
            if not any(e.get("again") for e in signer.events):
                break
        membership = renews(os.environ.get("APPLE_MEMBERSHIP", ""), signer.today)
        if membership and membership != (signer.had or {}).get("membership"):
            page.tell(apple={"membership": membership})
        return 0
    except Away as e:
        print(f"::warning title=Signing waits::{e}")
        return 0
    finally:
        signer.keys.forget()
        shutil.rmtree(folder, ignore_errors=True)


# ---- The pipeline's side --------------------------------------------------------------------------------


def give(folder: Path, commit: str, pull: int | None, title: str, body: str, tests: str) -> str:
    """Hands an app that was built to the page, not signed: what was done, in a line. Refused when its name is
    another repository's, which is the repository's to put right."""
    about = json.loads((folder / "about.json").read_text())
    icon = folder / "icon.png"
    lines = [re.sub(r"[*_`]|\[([^\]]*)\]\([^)]*\)", r"\1", m).strip() for m in re.findall(r"(?m)^[-*] +(?!\[[ x]\])(.+)$", body or "")] if pull else []
    page = there()
    said = page.call("POST", "built", (folder / "app.zip").read_bytes(), {
        **about, "commit": commit, **({"pull": pull, "title": title[:200], "tests": tests, "notes": [{"text": x[:200]} for x in lines[:6]]} if pull else {})})
    if said.get("refused"):
        raise Broken(f"[iphone] id: {said['refused']}. Give this app an id of its own.")
    if icon.is_file():
        page.call("POST", f"icon/{about['app']}{'?pull' if pull else ''}", icon.read_bytes())
    return f"{about['name']} is on its page, {'as pull request ' + str(pull) if pull else 'to be signed'}."


def tag(repo: str, commit: str, kind: str = "minor") -> str:
    """The next version of the app, on what main has now. Its tag starts the signing."""
    tags = tags_of(repo)
    if commit in tags.values():
        return ""
    version = next_version(tags, kind)
    github.call("POST", f"repos/{repo}/git/refs", {"ref": f"refs/tags/{iphone.TAG}{version}", "sha": commit})
    return version

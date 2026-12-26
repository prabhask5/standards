"""`standards iphone setup`: what a person has to do once, so that their iPhone apps are signed and installed from their
own page (ARCHITECTURE.md § iPhone apps, Setting it up). It asks for one thing after the other, tries each before it
keeps it, and leaves what is there already."""

from __future__ import annotations

import getpass
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from . import appstore, github, iphone, signing

ENVIRONMENT = "iphone"
KEYS = ("APPLE_ISSUER", "APPLE_KEY_ID", "APPLE_KEY", "APPLE_SIGNING_KEY")
CLOUDFLARE = "https://api.cloudflare.com/client/v4"
ONLY_ME, EVERYBODY = "Only me (standards, iPhone apps)", "Everybody (standards, the demo)"
WAITS = 30  # times two seconds, for Cloudflare to have the sign-in everywhere


class Stopped(Exception):
    """What has to be put right first, in words."""


def ask(question: str, hidden: bool = False) -> str:
    if not sys.stdin.isatty():
        return input().strip()
    return (getpass.getpass if hidden else input)(f"{question} ").strip()


def until(question: str, good, wrong: str = "", hidden: bool = False, given: str = "") -> str:
    """Asks until `good` takes the answer; what it raises says why not."""
    while True:
        said = ask(question + (f" [{given}]" if given else ""), hidden) or given
        try:
            return good(said)
        except (ValueError, appstore.Refused, appstore.Away) as e:
            more = f"{e.title}. {e.text}" if isinstance(e, appstore.Refused) else str(e)
            print(f"  ✗ {more or wrong}")


# ---- Apple ------------------------------------------------------------------------------------------------

APPLE = """
Apple's key
  1. Open https://appstoreconnect.apple.com/access/integrations/api
     (The first time, press Request Access there. Without a membership in the Apple Developer Program, 99 dollars a
     year, there is no such page: https://developer.apple.com/programs/enroll)
  2. Under Team Keys press +. Name: standards. Access: Admin. Press Generate.
  3. Press Download beside it. Apple gives the file once; it is not needed any more after this.
"""


def _issuer(said: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", said):
        raise ValueError("That is not an Issuer ID. It stands above the list of keys, like 57246542-96fe-1a63-e053-0824d011072a.")
    return said.lower()


def _file(said: str) -> tuple[str, str]:
    """The key and its ID, of a file whose path was typed or dropped into the window."""
    try:
        path = Path(shlex.split(said)[0]).expanduser() if said else Path()
    except ValueError:
        path = Path(said)
    if not path.is_file():
        raise ValueError("There is no file at that place. Drop it into this window, and its place is written by itself.")
    key = path.read_text(errors="replace")
    if "BEGIN PRIVATE KEY" not in key:
        raise ValueError("That is not the key Apple gave: its name begins with AuthKey_ and ends in .p8.")
    m = re.search(r"AuthKey_([A-Z0-9]{10})", path.name)
    return key, m[1] if m else ""


def apple(store) -> None:
    print(APPLE)
    while True:
        issuer = until("Issuer ID, above the list:", _issuer)
        key, key_id = until("The file, dropped into this window:", _file)
        key_id = key_id or until("Its Key ID, in the list:", lambda s: s if re.fullmatch(r"[A-Z0-9]{10}", s) else (_ for _ in ()).throw(ValueError("A Key ID has ten letters and digits.")))
        try:
            account = appstore.Apple(issuer, key_id, key)
            for what in ("devices", "certificates", "bundleIds", "profiles"):
                account.call("GET", f"{what}?limit=1")
        except appstore.Refused as e:
            print(f"  ✗ {e.title}. {'Is it a Team Key with the access Admin, and the Issuer ID of the same page?' if '401' in e.text or 'key' in e.title else e.text}\n")
            continue
        break
    print("  ✓ Apple takes it.")
    for name, value in (("APPLE_ISSUER", issuer), ("APPLE_KEY_ID", key_id), ("APPLE_KEY", key)):
        store(name, value)


def renewal(said: str) -> str:
    """The day the membership has to go on, as Apple writes it or as a date."""
    said = said.strip().rstrip(".")
    months = "january february march april may june july august september october november december".split()
    if m := re.fullmatch(r"(\d{4})-(\d\d?)-(\d\d?)", said):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(r"([A-Za-z]{3,9})\.? (\d\d?),? (\d{4})", said) or re.fullmatch(r"(\d\d?)\.? ([A-Za-z]{3,9})\.?,? (\d{4})", said):
        words = m.groups() if m[1].isalpha() else (m[2], m[1], m[3])
        mo = next((i for i, name in enumerate(months, 1) if name.startswith(words[0].lower()[:3])), 0)
        y, d = int(words[2]), int(words[1])
    else:
        raise ValueError("That is not a day like December 26, 2027.")
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        raise ValueError("There is no such day.") from None


# ---- Cloudflare -------------------------------------------------------------------------------------------


class Cloudflare:
    def __init__(self, token: str, api: str = ""):
        self.token, self.api = token, (api or os.environ.get("STANDARDS_CLOUDFLARE_API") or CLOUDFLARE).rstrip("/")

    def call(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(f"{self.api}/{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "User-Agent": "standards"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:
            try:
                said = "; ".join(x.get("message", "") for x in json.loads(e.read()).get("errors", []))
            except ValueError:
                said = ""
            if e.code in (401, 403) or e.code == 400 and "header" in said:
                raise ValueError("Cloudflare refuses the token" + (f" for {path.split('?')[0].rpartition('/')[2]}" if path != "accounts" else "") + ". Does it have the three permissions, and is it copied whole?") from None
            raise ValueError(f"Cloudflare answered {e.code}: {said or 'nothing more'}") from None
        except (OSError, KeyError) as e:
            raise ValueError(f"Cloudflare could not be reached ({type(e).__name__}).") from None


def token_page() -> str:
    keys = json.dumps([{"key": "access", "type": "edit"}, {"key": "access_acct", "type": "edit"}, {"key": "workers_scripts", "type": "edit"}], separators=(",", ":"))
    return f"https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys={urllib.parse.quote(keys)}&accountId=%2A&zoneId=all&name=standards%20iphone%20setup"


def signed_in(page: str) -> bool:
    """Whether somebody who is not signed in is sent to Cloudflare's sign-in there."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_):
            return None

    try:
        with urllib.request.build_opener(Stay).open(urllib.request.Request(f"{page}/apps", headers={"User-Agent": "standards"}), timeout=20):
            return False
    except urllib.error.HTTPError as e:
        return e.code in (301, 302, 303, 307) and "cloudflareaccess.com" in (e.headers.get("Location") or "")
    except OSError as e:
        raise Stopped(f"{page} cannot be reached ({type(e).__name__}). It has to be there first: it is served by the Worker of the repository `get`.") from None


def door(page: str, email: str) -> None:
    """A sign-in by e-mail in front of the page, but not of its demo."""
    host = urllib.parse.urlsplit(page).netloc
    worker = host.split(".")[0]
    print(f"""
The page's sign-in, by a code Cloudflare sends you by e-mail
  1. Open this, and press Continue to summary, then Create Token:
     {token_page()}
     It asks for three permissions: Access: Apps and Policies, Access: Organizations, Identity Providers, and Groups,
     Workers Scripts. Each: Edit. They are used now, once, and the token is kept nowhere.
  2. Copy it.
""")

    def good(token: str) -> tuple[Cloudflare, str]:
        c = Cloudflare(token)
        for account in c.call("GET", "accounts"):
            if any(s["id"] == worker for s in c.call("GET", f"accounts/{account['id']}/workers/scripts")):
                return c, f"accounts/{account['id']}"
        raise ValueError(f"No account this token may see has a Worker called {worker}. It is made by a merge in the repository of that name.")

    c, at = until("The token:", good, hidden=True)
    try:
        team = (c.call("GET", f"{at}/access/organizations") or {}).get("auth_domain", "")
    except ValueError:
        team = ""
    if not team:
        raise Stopped("Cloudflare's Zero Trust is not set up in this account yet. Open https://one.dash.cloudflare.com, choose a team name and the Free plan, and run this again.")
    email = until("Which e-mail address may sign in?", lambda s: s.lower() if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s) else (_ for _ in ()).throw(ValueError("That is not an e-mail address.")), given=email)

    policies = c.call("GET", f"{at}/access/policies?per_page=100") or []

    def policy(name: str, body: dict) -> str:
        had = next((p for p in policies if p["name"] == name), None)
        body = {"name": name, **body}
        return c.call("PUT", f"{at}/access/policies/{had['id']}", body)["id"] if had else c.call("POST", f"{at}/access/policies", body)["id"]

    me = policy(ONLY_ME, {"decision": "allow", "include": [{"email": {"email": email}}], "session_duration": "720h"})
    everybody = policy(EVERYBODY, {"decision": "bypass", "include": [{"everyone": {}}]})
    pin = next((p["id"] for p in c.call("GET", f"{at}/access/identity_providers") or [] if p["type"] == "onetimepin"), None) \
        or c.call("POST", f"{at}/access/identity_providers", {"name": "One-time PIN", "type": "onetimepin", "config": {}})["id"]
    apps = c.call("GET", f"{at}/access/apps?per_page=100") or []

    def app(where: str, name: str, body: dict) -> dict:
        had = next((a for a in apps if a.get("domain") == where), None)
        if had and had["name"] != name:
            print(f"  {where} has an application already, {had['name']}: it is used as it is.")
            return had
        body = {"name": name, "domain": where, "destinations": [{"type": "public", "uri": where}], "type": "self_hosted", "session_duration": "720h", "app_launcher_visible": False, **body}
        return c.call("PUT", f"{at}/access/apps/{had['id']}", body) if had else c.call("POST", f"{at}/access/apps", body)

    app(f"{host}/apps/demo", "iPhone apps, the demo", {"policies": [{"id": everybody, "precedence": 1}]})  # first, so that it is never behind the other
    aud = app(f"{host}/apps", "iPhone apps", {"policies": [{"id": me, "precedence": 1}], "allowed_idps": [pin], "auto_redirect_to_identity": True})["aud"]
    for name, value in (("ACCESS_TEAM", f"https://{team}"), ("ACCESS_AUD", aud)):
        c.call("PUT", f"{at}/workers/scripts/{worker}/secrets", {"name": name, "text": value, "type": "secret_text"})
    for _ in range(WAITS):
        if signed_in(page):
            break
        time.sleep(float(os.environ.get("STANDARDS_PAUSE", 2)))
    else:
        raise Stopped(f"Cloudflare has it, and {page}/apps does not ask for a sign-in yet. Look again in some minutes; if it still opens to everybody, run this again with --again.")
    print(f"  ✓ {page}/apps asks for a code that is sent to {email}. Its demo stays open to everybody.")


# ---- All of it --------------------------------------------------------------------------------------------


def repository() -> str:
    """The standards repository this command came from."""
    m = re.search(r"uses: ([\w.-]+/[\w.-]+)/\.github/workflows/standards\.yml@", (iphone.KIT / "templates/ci.yml").read_text())
    return m[1] if m else ""


def store_in(repo: str):
    def store(name: str, value: str, what: str = "secret") -> None:
        where = ["--env", ENVIRONMENT] if what == "secret" else []
        done = subprocess.run(["gh", what, "set", name, "--repo", repo, *where], input=value, text=True, capture_output=True)
        if done.returncode:
            raise Stopped(f"GitHub did not take {name}: {done.stderr.strip()[-300:]}")

    return store


def setup(again: bool = False) -> int:
    try:
        page, repo = (iphone.standard().get("iphone") or {}).get("get", ""), repository()
        if not page:
            raise Stopped("standard.toml names no page for iPhone apps: [iphone] get.")
        about = github.get(f"repos/{repo}")
        if not about.get("permissions", {}).get("admin"):
            raise Stopped(f"This is done by whoever owns {repo}: sign in as them with `gh auth login`.")
        store = store_in(repo)
        github.call("PUT", f"repos/{repo}/environments/{ENVIRONMENT}", {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}})
        rules = github.get(f"repos/{repo}/environments/{ENVIRONMENT}/deployment-branch-policies").get("branch_policies", [])
        if not any(r["name"] == about["default_branch"] for r in rules):
            github.call("POST", f"repos/{repo}/environments/{ENVIRONMENT}/deployment-branch-policies", {"name": about["default_branch"]})
        had = {s["name"] for s in github.get(f"repos/{repo}/environments/{ENVIRONMENT}/secrets").get("secrets", [])}

        if again or not had >= set(KEYS[:3]):
            apple(store)
        else:
            print("✓ Apple's key is here already (--again asks for another).")
        if KEYS[3] not in had:  # never made anew: what it signed can only be replaced by itself
            store(KEYS[3], appstore.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode())
            print("  ✓ The key that signs is made, and is only at GitHub.")
        try:
            known = github.get(f"repos/{repo}/actions/variables/APPLE_MEMBERSHIP")["value"]
        except github.Error as e:
            if e.status != 404:
                raise
            known = ""
        if again or not known:
            print("\nApple's membership\n  https://developer.apple.com/account says under Membership details when it renews. You hear of it a month before.")
            day = until("That day, like December 26, 2027:", renewal, given=known)
            store("APPLE_MEMBERSHIP", day, "variable")
            print(f"  ✓ Kept: {signing.renews(day, date.today())}.")
        if again or not signed_in(page):
            door(page, github.get("user").get("email") or "")
        else:
            print(f"✓ {page}/apps has its sign-in already.")
        github.call("POST", f"repos/{repo}/actions/workflows/iphone.yml/dispatches", {"ref": about["default_branch"]})
    except (Stopped, github.Error) as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. What was done stays, and the next time goes on from there.", file=sys.stderr)
        return 1
    print(f"\nDone. Open {page}/apps on your iPhone and add it there. A repository gets an app with `standards iphone new`.")
    return 0

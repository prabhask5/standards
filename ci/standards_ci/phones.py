"""`standards iphone setup`: what a person has to do once, so that their iPhone apps are signed and installed from their
dashboard (ARCHITECTURE.md § iPhone apps, Setting it up). It asks for one thing after the other, tries each before it
keeps it, and leaves what is there already."""

from __future__ import annotations

import re
import shlex
import sys
from datetime import date
from pathlib import Path

from . import agents, app, appstore, github, seal, signing, standard, talk

ENVIRONMENT = "iphone"
KEYS = ("APPLE_ISSUER", "APPLE_KEY_ID", "APPLE_KEY", "APPLE_SIGNING_KEY")


class Stopped(Exception):
    """What has to be put right first, in words."""


def ask(question: str, hidden: bool = False) -> str:
    if not sys.stdin.isatty():
        return input().strip()
    return talk.typed(question, hidden)


def until(question: str, good, wrong: str = "", hidden: bool = False, given: str = "") -> str:
    """Asks until `good` takes the answer; what it raises says why not."""
    while True:
        said = ask(question + (f" [{given}]" if given else ""), hidden) or given
        try:
            return good(said)
        except (ValueError, appstore.Refused, appstore.Away) as e:
            more = f"{e.title}. {e.text}" if isinstance(e, appstore.Refused) else str(e)
            talk.say(f"  ✗ {more or wrong}")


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
    talk.say(APPLE)
    while True:
        issuer = until("Issuer ID, above the list:", _issuer)
        key, key_id = until("The file, dropped into this window:", _file)
        key_id = key_id or until("Its Key ID, in the list:", lambda s: s if re.fullmatch(r"[A-Z0-9]{10}", s) else (_ for _ in ()).throw(ValueError("A Key ID has ten letters and digits.")))
        try:
            account = appstore.Apple(issuer, key_id, key)
            for what in ("devices", "certificates", "bundleIds", "profiles"):
                account.call("GET", f"{what}?limit=1")
        except appstore.Refused as e:
            talk.say(f"  ✗ {e.title}. {'Is it a Team Key with the access Admin, and the Issuer ID of the same page?' if '401' in e.text or 'key' in e.title else e.text}\n")
            continue
        break
    talk.say("  ✓ Apple takes it.")
    for name, value in (("APPLE_ISSUER", issuer), ("APPLE_KEY_ID", key_id), ("APPLE_KEY", key)):
        store(name, value)


PUSH = """
Notifications while an app is closed
  Apple takes them from nobody but you, by a key of its own kind. Your dashboard keeps it, and rings your iPhone apps for
  their servers. No server of an app needs a key, or sees this one.
  1. Open https://developer.apple.com/account/resources/authkeys/add
  2. Key Name: standards notifications. Tick Apple Push Notifications service (APNs) and press Configure:
     Environment Production, Key Restriction Team Scoped (All Topics). Press Save, Continue, Register.
  3. Press Download. Apple gives the file once; it is not needed any more after this.
  Without it everything else works, and an app says what is new when it is opened.
"""
NO_PUSH = "none"  # kept as the key's ID where there is to be none: it is not asked for again


def _push_file(said: str) -> tuple[str, str] | None:
    if not said:
        return None
    key, key_id = _file(said)
    try:
        about = appstore.openssl("pkey", "-noout", "-text", given=key.encode()).decode()
    except appstore.Refused:
        about = ""
    if "P-256" not in about and "prime256v1" not in about:
        raise ValueError("That file holds no key of Apple's.")
    return key, key_id


def _ten(said: str) -> str:
    if not re.fullmatch(r"[A-Z0-9]{10}", said):
        raise ValueError("It has ten capital letters and digits.")
    return said


def push(store, drop, had: str) -> None:
    """The key for notifications, which may be left out, and can be taken back."""
    talk.say(PUSH)
    there = had not in ("", NO_PUSH)
    got = until(f"The file, dropped into this window ({'Enter takes the key away that is there' if there else 'Enter: without'}):", _push_file)
    if not got:
        drop("APPLE_PUSH_KEY")
        store("APPLE_PUSH_KEY_ID", NO_PUSH, "variable")
        talk.say("  ✓ No app is rung while it is closed. `standards setup iphone --again` asks for a key." if not there else "  ✓ The dashboard forgets the key within the hour.")
        return
    key, key_id = got
    key_id = key_id or until("Its Key ID, on the page of the key:", _ten)
    team = until("Your Team ID, at https://developer.apple.com/account under Membership details:", _ten)
    store("APPLE_PUSH_KEY", key)
    store("APPLE_TEAM_ID", team, "variable")
    store("APPLE_PUSH_KEY_ID", key_id, "variable")
    talk.say("  ✓ Kept. The next signing brings it to your dashboard, in a few minutes.")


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


# ---- All of it --------------------------------------------------------------------------------------------


def store_in(repo: str):
    def store(name: str, value: str, what: str = "secret") -> None:
        try:
            if what == "secret":
                at = f"repos/{repo}/environments/{ENVIRONMENT}/secrets"
                key = github.get(f"{at}/public-key")
                github.call("PUT", f"{at}/{name}", {"encrypted_value": seal.seal(key["key"], value), "key_id": key["key_id"]})
                return
            try:
                github.call("PATCH", f"repos/{repo}/actions/variables/{name}", {"name": name, "value": value})
            except github.Error as e:
                if e.status != 404:
                    raise
                github.call("POST", f"repos/{repo}/actions/variables", {"name": name, "value": value})
        except github.Error as e:
            raise Stopped(f"GitHub did not take {name}: {e}") from None

    return store


def drop_in(repo: str):
    def drop(name: str) -> None:
        try:
            github.call("DELETE", f"repos/{repo}/environments/{ENVIRONMENT}/secrets/{name}")
        except github.Error as e:
            if e.status != 404:
                raise Stopped(f"GitHub did not take {name} away: {e}") from None

    return drop


def variable(repo: str, name: str) -> str:
    try:
        return github.get(f"repos/{repo}/actions/variables/{name}")["value"]
    except github.Error as e:
        if e.status != 404:
            raise
        return ""


def setup(again: bool = False) -> int:
    try:
        page, repo = agents.dashboard(), standard.repository()
        if not page:
            raise Stopped("There is no dashboard yet, from which they are installed: `standards setup dashboard` starts one.")
        about = github.get(f"repos/{repo}")
        if not app.given() and not about.get("permissions", {}).get("admin"):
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
            talk.say("✓ Apple's key is here already (--again asks for another).")
        if KEYS[3] not in had:  # never made anew: what it signed can only be replaced by itself
            store(KEYS[3], appstore.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode())
            talk.say("  ✓ The key that signs is made, and is only at GitHub.")
        known = variable(repo, "APPLE_MEMBERSHIP")
        if again or not known:
            talk.say("\nApple's membership\n  https://developer.apple.com/account says under Membership details when it renews. You hear of it a month before.")
            day = until("That day, like December 26, 2027:", renewal, given=known)
            store("APPLE_MEMBERSHIP", day, "variable")
            talk.say(f"  ✓ Kept: {signing.renews(day, date.today())}.")
        pushes = variable(repo, "APPLE_PUSH_KEY_ID")
        if again or not pushes:
            push(store, drop_in(repo), pushes)
        github.call("POST", f"repos/{repo}/actions/workflows/iphone.yml/dispatches", {"ref": about["default_branch"]})
    except (Stopped, github.Error) as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. What was done stays, and the next time goes on from there.", file=sys.stderr)
        return 1
    talk.say(f"\nDone. Open {page}/apps on your iPhone and add it there. A repository gets an app with `standards iphone new`.")
    return 0

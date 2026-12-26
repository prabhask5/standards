"""Apple's side of an iPhone app, through its App Store Connect API: the iPhones it may open on, the names of the apps
and their rights, the certificate and the profiles (ARCHITECTURE.md § iPhone apps, Signing). Every step looks first and
makes only what is missing."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.appstoreconnect.apple.com"
TRIES = 4
RENEW_CERTIFICATE_DAYS = 60
OURS = "standards "  # what the names of the profiles begin with; nothing else at Apple is touched


class Away(Exception):
    """Apple does not answer: tried again later."""


class Refused(Exception):
    """What a person has to put right: (what is wrong, what to do, where)."""

    def __init__(self, title: str, text: str, link: str = ""):
        super().__init__(title)
        self.title, self.text, self.link = title, text, link


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def openssl(*args: str, given: bytes = b"") -> bytes:
    done = subprocess.run(["openssl", *args], input=given, capture_output=True)
    if done.returncode:
        raise Refused("A key cannot be read", f"openssl {args[0]}: {done.stderr.decode(errors='replace').strip()[-200:]}")
    return done.stdout


def raw(der: bytes, size: int = 32) -> bytes:
    """An ECDSA signature as a token has it: r and s beside each other, instead of openssl's ASN.1."""
    def number(at: int) -> tuple[bytes, int]:
        end = at + 2 + der[at + 1]
        return der[at + 2:end].lstrip(b"\0").rjust(size, b"\0"), end

    r, at = number(2 if der[1] < 0x80 else 3)
    return r + number(at)[0]


class Apple:
    """The account, by the owner's App Store Connect key."""

    def __init__(self, issuer: str, key_id: str, key: str, api: str | None = None):
        self.issuer, self.key_id, self.key, self.api = issuer, key_id, key, (api or os.environ.get("STANDARDS_APPLE") or API).rstrip("/")
        self.signed, self.until = "", 0.0

    def token(self) -> str:
        now = time.time()
        if now > self.until - 60:
            self.until = now + 15 * 60  # (20 minutes are the most Apple takes)
            text = ".".join(b64(json.dumps(x).encode()) for x in ({"alg": "ES256", "kid": self.key_id, "typ": "JWT"}, {"iss": self.issuer, "iat": int(now) - 30, "exp": int(self.until), "aud": "appstoreconnect-v1"}))
            with tempfile.NamedTemporaryFile("w", suffix=".p8") as f:
                f.write(self.key)
                f.flush()
                self.signed = f"{text}.{b64(raw(openssl('dgst', '-sha256', '-sign', f.name, given=text.encode())))}"
        return self.signed

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        url = path if path.startswith("http") else f"{self.api}/v1/{path}"
        for n in range(1, TRIES + 1):
            req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body else None, headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json", "User-Agent": "standards"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    got = r.read()
                    return json.loads(got) if got else {}
            except urllib.error.HTTPError as e:
                try:
                    errors = json.loads(e.read()).get("errors", [])
                except ValueError:
                    errors = []
                if e.code < 500 and e.code != 429:
                    raise self.why(e.code, errors) from None
                reason = f"Apple answered {e.code}"
            except (OSError, ValueError) as e:
                reason = f"Apple could not be reached: {type(e).__name__}"
            if n < TRIES:
                time.sleep(float(os.environ.get("STANDARDS_PAUSE", 5)) * n)
        raise Away(reason)

    @staticmethod
    def why(code: int, errors: list[dict]) -> Refused:
        """Apple's refusal, in words that say what to do."""
        first = errors[0] if errors else {}
        said, detail = first.get("code", ""), first.get("detail") or first.get("title") or f"It answered {code}."
        if "AGREEMENT" in said.upper() or "agreement" in detail.lower():
            return Refused("Apple wants new terms accepted", "Accept them, and everything that waits is signed by itself.", "https://developer.apple.com/account")
        if code == 401:
            return Refused("Apple refuses the key", "It was revoked, or belongs to another team. `standards iphone setup` asks for a new one.", "https://appstoreconnect.apple.com/access/integrations/api")
        if "membership" in detail.lower() or "program" in detail.lower() and "enroll" in detail.lower():
            return Refused("Apple’s membership has ended", "Renew it, and everything that waits is signed by itself.", "https://developer.apple.com/account")
        refused = Refused("Apple refused it", detail)
        refused.code, refused.said = code, said
        return refused

    def every(self, path: str) -> list[dict]:
        out, url = [], f"{path}{'&' if '?' in path else '?'}limit=200"
        while url:
            page = self.call("GET", url)
            out += page.get("data", [])
            url = page.get("links", {}).get("next")
        return out

    def make(self, type_: str, attributes: dict, **relationships) -> dict:
        data: dict = {"type": type_, "attributes": attributes}
        if relationships:
            data["relationships"] = {k: {"data": v} for k, v in relationships.items()}
        return self.call("POST", type_, {"data": data})["data"]

    # ---- iPhones --------------------------------------------------------------------------------------

    def phones(self, wanted: list[dict]) -> dict[str, dict]:
        """Those of the list at Apple, each registered: {udid: {"id", "state"}}. `ready` can open apps; `checking` is
        one Apple still looks at, which takes days with a new membership."""
        there = {d["attributes"]["udid"].upper(): d for d in self.every("devices?filter[platform]=IOS")}
        out = {}
        for p in wanted:
            d = there.get(p["udid"].upper())
            if not d:
                d = self.make("devices", {"name": p["name"], "platform": "IOS", "udid": p["udid"]})
            elif d["attributes"].get("status") == "DISABLED":
                d = self.call("PATCH", f"devices/{d['id']}", {"data": {"type": "devices", "id": d["id"], "attributes": {"status": "ENABLED"}}})["data"]
            out[p["udid"]] = {"id": d["id"], "state": "ready" if d["attributes"].get("status") == "ENABLED" else "checking"}
        return out

    # ---- Names and rights -------------------------------------------------------------------------------

    def bundle(self, identifier: str, name: str, rights: list[str]) -> tuple[dict, bool]:
        """The app's name at Apple with exactly these rights, and whether any changed: its profile is then void."""
        found = [b for b in self.every(f"bundleIds?filter[identifier]={urllib.parse.quote(identifier)}") if b["attributes"]["identifier"] == identifier]
        made = not found
        b = found[0] if found else self.make("bundleIds", {"identifier": identifier, "name": "".join(c if c.isalnum() else " " for c in name)[:60].strip() or "App", "platform": "IOS"})
        has = {} if made else {c["attributes"]["capabilityType"]: c for c in self.every(f"bundleIds/{b['id']}/bundleIdCapabilities")}
        changed = made
        for right in sorted(set(rights) - set(has)):
            try:
                self.make("bundleIdCapabilities", {"capabilityType": right, "settings": []}, bundleId={"type": "bundleIds", "id": b["id"]})
            except Refused as e:
                if getattr(e, "code", 0) not in (403, 404, 409, 422):
                    raise
                word = right.replace("_", " ").lower()
                raise Refused(f"Apple has to allow {word}", f"Switch it on for {identifier}, or ask for it there. The next night signs the app.", "https://developer.apple.com/account/resources/identifiers/list") from None
            changed = True
        # What every name has from the start, and what the repository no longer asks for.
        for right in sorted(set(has) - set(rights) - {"IN_APP_PURCHASE", "GAME_CENTER"}):
            self.call("DELETE", f"bundleIdCapabilities/{has[right]['id']}")
            changed = True
        return b, changed

    # ---- The certificate --------------------------------------------------------------------------------

    def certificate(self, key: Path) -> dict:
        """The one all apps are signed with, for the owner's own key: {"id", "der", "ends"}. A new one is made two
        months before it ends, so nobody has to store anything again."""
        mine = openssl("pkey", "-in", str(key), "-pubout")
        good = []
        for c in self.every("certificates?filter[certificateType]=DISTRIBUTION"):
            der = base64.b64decode(c["attributes"]["certificateContent"])
            ends = day(c["attributes"]["expirationDate"])
            if openssl("x509", "-inform", "DER", "-pubkey", "-noout", given=der) == mine and (ends - datetime.now(timezone.utc)).days > RENEW_CERTIFICATE_DAYS:
                good.append((ends, {"id": c["id"], "der": der, "ends": ends}))
        if good:
            return max(good, key=lambda x: x[0])[1]
        csr = openssl("req", "-new", "-key", str(key), "-subj", "/CN=standards", "-outform", "PEM").decode()
        try:
            c = self.make("certificates", {"certificateType": "DISTRIBUTION", "csrContent": csr})
        except Refused as e:
            if getattr(e, "code", 0) == 409:
                raise Refused("Apple allows no more certificates", "Revoke one that nothing uses any more, and the apps are signed by themselves.", "https://developer.apple.com/account/resources/certificates/list") from None
            raise
        return {"id": c["id"], "der": base64.b64decode(c["attributes"]["certificateContent"]), "ends": day(c["attributes"]["expirationDate"])}

    # ---- Profiles ---------------------------------------------------------------------------------------

    def profile(self, bundle: dict, certificate: str, phones: list[str], void: bool = False) -> bytes:
        """What lets this name open on these iPhones, signed by Apple. One that says the same is used again."""
        identifier = bundle["attributes"]["identifier"]
        what = hashlib.sha256(json.dumps([certificate, sorted(phones)]).encode()).hexdigest()[:10]
        name = f"{OURS}{identifier} {what}"
        for p in self.every(f"profiles?filter[profileType]=IOS_APP_ADHOC&filter[name]={urllib.parse.quote(f'{OURS}{identifier} ')}"):
            its = p["attributes"]
            if not its["name"].startswith(f"{OURS}{identifier} "):
                continue
            fresh = (day(its["expirationDate"]) - datetime.now(timezone.utc)).days > 350
            if its["name"] == name and its.get("profileState") == "ACTIVE" and fresh and not void:
                return base64.b64decode(its["profileContent"])
            self.call("DELETE", f"profiles/{p['id']}")
        made = self.make("profiles", {"name": name, "profileType": "IOS_APP_ADHOC"}, bundleId={"type": "bundleIds", "id": bundle["id"]},
                         certificates=[{"type": "certificates", "id": certificate}], devices=[{"type": "devices", "id": p} for p in sorted(phones)])
        return base64.b64decode(made["attributes"]["profileContent"])


def day(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00").replace("+0000", "+00:00"))

#!/usr/bin/env python3
"""A stand-in for Apple's App Store Connect API: what signing asks of it, with its own certificate authority. It
refuses what Apple refuses, and `told` changes how it answers: `terms` (new ones to accept), `down`, `checking` (a new
iPhone is looked at first), `no` (a right it does not give). `serve()` starts one on a free port."""

from __future__ import annotations

import base64
import json
import plistlib
import re
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TEAM = "FAKETEAM01"


def openssl(*args, given: bytes = b"") -> bytes:
    return subprocess.run(["openssl", *map(str, args)], input=given, check=True, capture_output=True).stdout


class AppStore:
    def __init__(self, key: str, now=lambda: datetime.now(timezone.utc)):
        self.dir = Path(tempfile.mkdtemp())
        self.now, self.told, self.asked = now, {}, []
        self.things: dict[str, dict[str, dict]] = {k: {} for k in ("devices", "bundleIds", "bundleIdCapabilities", "certificates", "profiles")}
        self.public = openssl("pkey", "-pubout", given=key.encode())  # of the key the owner made at Apple
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", self.dir / "ca.key", "-out", self.dir / "ca.pem", "-days", "3650", "-subj", "/CN=FAKE Apple/OU=G3")
        (self.dir / "leaf").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\n")

    # ---- What it makes -------------------------------------------------------------------------------

    def add(self, kind: str, attributes: dict, **links) -> dict:
        id_ = f"{kind[:2].upper()}{len(self.things[kind]) + 1:03}{len(self.asked)}"
        self.things[kind][id_] = {"type": kind, "id": id_, "attributes": attributes, "links_": links}
        return self.things[kind][id_]

    def certificate(self, csr: str, days: int = 365) -> dict:
        (self.dir / "csr").write_text(csr)
        openssl("x509", "-req", "-in", self.dir / "csr", "-CA", self.dir / "ca.pem", "-CAkey", self.dir / "ca.key", "-CAcreateserial", "-days", days, "-out", self.dir / "leaf.pem", "-extfile", self.dir / "leaf",
                *(["-set_serial", len(self.things["certificates"]) + 10]))
        der = openssl("x509", "-in", self.dir / "leaf.pem", "-outform", "DER")
        return self.add("certificates", {"certificateType": "DISTRIBUTION", "certificateContent": base64.b64encode(der).decode(), "expirationDate": (self.now() + timedelta(days=days)).isoformat()})

    def profile(self, name: str, bundle: dict, certificates: list[str], devices: list[str]) -> dict:
        rights = {"application-identifier": f"{TEAM}.{bundle['attributes']['identifier']}", "com.apple.developer.team-identifier": TEAM, "keychain-access-groups": [f"{TEAM}.*", "com.apple.token"], "get-task-allow": False}
        gives = {"PUSH_NOTIFICATIONS": {"aps-environment": "production"}, "ASSOCIATED_DOMAINS": {"com.apple.developer.associated-domains": "*"}, "NFC_TAG_READING": {"com.apple.developer.nfc.readersession.formats": ["NDEF", "TAG"]},
                 "HEALTHKIT": {"com.apple.developer.healthkit": True}, "HOMEKIT": {"com.apple.developer.homekit": True}, "SIRIKIT": {"com.apple.developer.siri": True}}
        for c in self.things["bundleIdCapabilities"].values():
            if c["links_"]["bundle"] == bundle["id"]:
                rights |= gives.get(c["attributes"]["capabilityType"], {})
        ends = min([self.now() + timedelta(days=365), *(datetime.fromisoformat(self.things["certificates"][c]["attributes"]["expirationDate"]) for c in certificates)])
        said = {"Name": name, "TeamIdentifier": [TEAM], "Entitlements": rights, "ProvisionedDevices": [self.things["devices"][d]["attributes"]["udid"] for d in devices], "ExpirationDate": ends.replace(tzinfo=None, microsecond=0),
                "DeveloperCertificates": [base64.b64decode(self.things["certificates"][c]["attributes"]["certificateContent"]) for c in certificates]}
        content = openssl("cms", "-sign", "-binary", "-nodetach", "-outform", "DER", "-signer", self.dir / "ca.pem", "-inkey", self.dir / "ca.key", given=plistlib.dumps(said))
        return self.add("profiles", {"name": name, "profileType": "IOS_APP_ADHOC", "profileState": "ACTIVE", "profileContent": base64.b64encode(content).decode(), "expirationDate": ends.isoformat()}, bundle=bundle["id"])

    # ---- What it answers -----------------------------------------------------------------------------

    def let_in(self, header: str) -> bool:
        """Whether the token is one Apple takes: ES256, by the owner's key, for twenty minutes at most."""
        try:
            head, body, signature = header.removeprefix("Bearer ").split(".")
            pad = lambda t: base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))
            said, sig = json.loads(pad(body)), pad(signature)
            assert json.loads(pad(head))["alg"] == "ES256" and said["aud"] == "appstoreconnect-v1" and said["exp"] - said["iat"] <= 1200 and len(sig) == 64
            number = lambda b: b"\x02" + bytes([len(b)]) + b
            r, s = (x.lstrip(b"\0") for x in (sig[:32], sig[32:]))
            r, s = (b"\0" + x if x[0] & 0x80 else x for x in (r, s))
            der = number(r) + number(s)
            (self.dir / "sig").write_bytes(b"\x30" + bytes([len(der)]) + der)
            (self.dir / "public.pem").write_bytes(self.public)
            openssl("dgst", "-sha256", "-verify", self.dir / "public.pem", "-signature", self.dir / "sig", given=f"{head}.{body}".encode())
            return True
        except (AssertionError, ValueError, KeyError, subprocess.CalledProcessError):
            return False

    def answer(self, method: str, url: str, header: str, body: dict | None) -> tuple[int, dict]:
        at = urlsplit(url)
        path, query = at.path.removeprefix("/v1/"), {k: v[0] for k, v in parse_qs(at.query).items()}
        self.asked.append(f"{method} {path}")
        no = lambda code, word, detail: (code, {"errors": [{"status": str(code), "code": word, "title": detail, "detail": detail}]})
        if self.told.get("down"):
            self.told["down"] -= 1
            return no(500, "UNEXPECTED_ERROR", "Try again")
        if not self.let_in(header):
            return no(401, "NOT_AUTHORIZED", "Provide a properly configured and signed bearer token")
        if self.told.get("terms"):
            return no(403, "FORBIDDEN.REQUIRED_AGREEMENTS_MISSING_OR_EXPIRED", "A required agreement is missing or has expired.")
        clean = lambda t: {k: v for k, v in t.items() if k != "links_"}
        kind, _, rest = path.partition("/")
        if method == "GET":
            if rest.endswith("/bundleIdCapabilities"):
                found = [c for c in self.things["bundleIdCapabilities"].values() if c["links_"]["bundle"] == rest.split("/")[0]]
            else:
                found = [t for t in self.things[kind].values() if all(str(t["attributes"].get(k[7:-1], "")).startswith(v) for k, v in query.items() if k.startswith("filter["))]
            return 200, {"data": [clean(t) for t in found], "links": {}}
        if method == "DELETE":
            return (204, {}) if self.things[kind].pop(rest, None) else no(404, "NOT_FOUND", "There is no such resource")
        data = body["data"]
        its, link = data["attributes"], {k: v["data"] for k, v in data.get("relationships", {}).items()}
        if method == "PATCH":
            self.things[kind][rest]["attributes"].update(its)
            return 200, {"data": clean(self.things[kind][rest])}
        if kind == "devices":
            if any(d["attributes"]["udid"] == its["udid"] for d in self.things[kind].values()):
                return no(409, "ENTITY_ERROR", "A device with this number exists")
            return 201, {"data": clean(self.add(kind, {**its, "status": "PROCESSING" if self.told.get("checking") else "ENABLED"}))}
        if kind == "bundleIds":
            if not re.fullmatch(r"[A-Za-z0-9 ]+", its["name"]):
                return no(409, "ENTITY_ERROR.ATTRIBUTE.INVALID", "The name has a character that is not allowed")
            made = self.add(kind, its)
            self.add("bundleIdCapabilities", {"capabilityType": "IN_APP_PURCHASE"}, bundle=made["id"])
            return 201, {"data": clean(made)}
        if kind == "bundleIdCapabilities":
            if its["capabilityType"] in self.told.get("no", []):
                return no(409, "ENTITY_ERROR.ATTRIBUTE.INVALID", "The capability is not one of the values allowed")
            for p in [p for p in self.things["profiles"].values() if p["links_"]["bundle"] == link["bundleId"]["id"]]:
                p["attributes"]["profileState"] = "INVALID"
            return 201, {"data": clean(self.add(kind, its, bundle=link["bundleId"]["id"]))}
        if kind == "certificates":
            if len(self.things[kind]) >= 3:
                return no(409, "ENTITY_ERROR", "You already have a current Distribution certificate or a pending certificate request")
            return 201, {"data": clean(self.certificate(its["csrContent"]))}
        if kind == "profiles":
            devices = [d["id"] for d in link["devices"]]
            if not devices or any(self.things["devices"][d]["attributes"]["status"] != "ENABLED" for d in devices):
                return no(409, "ENTITY_ERROR", "There are no current devices on this team")
            return 201, {"data": clean(self.profile(its["name"], self.things["bundleIds"][link["bundleId"]["id"]], [c["id"] for c in link["certificates"]], devices))}
        return no(404, "NOT_FOUND", path)


def serve(store: AppStore, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def work(self):
            if self.path == "/wwdr.cer":  # who issued the certificates, as they say themselves
                der = openssl("x509", "-in", store.dir / "ca.pem", "-outform", "DER")
                self.send_response(200)
                self.send_header("Content-Length", str(len(der)))
                self.end_headers()
                self.wfile.write(der)
                store.asked.append("GET issuer")
                return
            n = int(self.headers.get("Content-Length") or 0)
            code, body = store.answer(self.command, self.path, self.headers.get("Authorization", ""), json.loads(self.rfile.read(n)) if n else None)
            text = json.dumps(body).encode() if code != 204 else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        do_GET = do_POST = do_PATCH = do_DELETE = work

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    with open(store.dir / "leaf", "a") as f:
        f.write(f"authorityInfoAccess=caIssuers;URI:http://127.0.0.1:{server.server_address[1]}/wwdr.cer\n")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

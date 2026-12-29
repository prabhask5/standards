"""What opens a secret that was sealed for GitHub, as GitHub does (libsodium's sealed box)."""

import base64
import hashlib

from standards_ci import seal


def opens():
    """A key pair, and what opens what was sealed for it: with this module's own curve and its box the other way round."""
    mine = bytes(range(32))
    public = seal.x25519(mine, (9).to_bytes(32, "little"))

    def open_(sealed: str) -> str:
        raw = base64.b64decode(sealed)
        me, box = raw[:32], raw[32:]
        nonce = hashlib.blake2b(me + public, digest_size=24).digest()
        # Sealing the hidden text again with the same key gives the text back: it is a stream.
        again = seal.box(seal.x25519(mine, me), nonce, box[16:])
        text = again[16:]
        assert seal.box(seal.x25519(mine, me), nonce, text) == box, "its tag is not right"
        return text.decode()
    return base64.b64encode(public).decode(), open_

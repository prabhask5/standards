"""Seals a value so that only GitHub can open it, as its API wants a secret (libsodium's `crypto_box_seal`): a key pair
of the moment, X25519, XSalsa20 and Poly1305. Python has none of the three, and the command brings no packages."""

from __future__ import annotations

import base64
import hashlib
import os
import struct

P = 2**255 - 19


def x25519(scalar: bytes, point: bytes) -> bytes:
    """RFC 7748, § 5."""
    k = bytearray(scalar)
    k[0] &= 248
    k[31] = k[31] & 127 | 64
    n, u = int.from_bytes(k, "little"), int.from_bytes(point, "little") & (1 << 255) - 1
    x2, z2, x3, z3, swap = 1, 0, u, 1, 0
    for t in reversed(range(255)):
        bit = n >> t & 1
        if swap ^ bit:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a, b, c, d = x2 + z2, x2 - z2, x3 + z3, x3 - z3
        aa, bb, da, cb = a * a % P, b * b % P, d * a % P, c * b % P
        e = aa - bb
        x3, z3 = (da + cb) ** 2 % P, u * (da - cb) ** 2 % P
        x2, z2 = aa * bb % P, e * (aa + 121665 * e) % P
    if swap:
        x2, z2 = x3, z3
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")


def _salsa(key: bytes, sixteen: bytes, add: bool) -> bytes:
    """Salsa20's 20 rounds over one block; without `add`, HSalsa20."""
    c, k, n = struct.unpack("<4I", b"expand 32-byte k"), struct.unpack("<8I", key), struct.unpack("<4I", sixteen)
    first = [c[0], *k[:4], c[1], *n, c[2], *k[4:], c[3]]
    x = list(first)

    def quarter(a, b, c_, d):
        for to, one, two, by in ((b, a, d, 7), (c_, b, a, 9), (d, c_, b, 13), (a, d, c_, 18)):
            s = x[one] + x[two] & 0xFFFFFFFF
            x[to] ^= (s << by | s >> 32 - by) & 0xFFFFFFFF
    for _ in range(10):
        for q in ((0, 4, 8, 12), (5, 9, 13, 1), (10, 14, 2, 6), (15, 3, 7, 11), (0, 1, 2, 3), (5, 6, 7, 4), (10, 11, 8, 9), (15, 12, 13, 14)):
            quarter(*q)
    return struct.pack("<16I", *(a + b & 0xFFFFFFFF for a, b in zip(x, first))) if add else struct.pack("<8I", *(x[i] for i in (0, 5, 10, 15, 6, 7, 8, 9)))


def _poly1305(key: bytes, text: bytes) -> bytes:
    r, s, acc = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF, int.from_bytes(key[16:], "little"), 0
    for i in range(0, len(text), 16):
        acc = (acc + int.from_bytes(text[i:i + 16] + b"\x01", "little")) * r % (2**130 - 5)
    return (acc + s & 2**128 - 1).to_bytes(16, "little")


def box(shared: bytes, nonce: bytes, text: bytes) -> bytes:
    """crypto_secretbox: the tag, then the text."""
    key = _salsa(_salsa(shared, b"\0" * 16, False), nonce[:16], False)
    stream = b"".join(_salsa(key, nonce[16:] + struct.pack("<Q", n), True) for n in range((len(text) + 32 + 63) // 64))
    hidden = bytes(a ^ b for a, b in zip(text, stream[32:]))
    return _poly1305(stream[:32], hidden) + hidden


def seal(public: str, value: str, moment: bytes = b"") -> str:
    """`value` for the holder of the key `public` (base64, as GitHub gives it)."""
    to, mine = base64.b64decode(public), moment or os.urandom(32)
    me = x25519(mine, (9).to_bytes(32, "little"))
    nonce = hashlib.blake2b(me + to, digest_size=24).digest()
    return base64.b64encode(me + box(x25519(mine, to), nonce, value.encode())).decode()

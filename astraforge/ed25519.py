# SPDX-License-Identifier: AGPL-3.0-only
"""Ed25519 signatures (RFC 8032) in plain Python, so that the personal edition can check a release without packages.

It is slow and not hidden from timing, so use `sign` only for releases on a computer of your own, never in a server.
The tests compare it with the cryptography package and with the examples of the RFC.
"""
from __future__ import annotations

import hashlib

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
ROOT = pow(2, (P - 1) // 4, P)


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    e, f = (y1 - x1) * (y2 - x2) % P, (y1 + x1) * (y2 + x2) % P
    g, h = 2 * t1 * t2 * D % P, 2 * z1 * z2 % P
    i, j, k, m = f - e, h - g, h + g, f + e
    return i * j % P, k * m % P, j * k % P, i * m % P


def _times(n: int, point):
    total = (0, 1, 1, 0)
    while n:
        if n & 1:
            total = _add(total, point)
        point, n = _add(point, point), n >> 1
    return total


def _same(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _x(y: int, sign: int) -> int | None:
    if y >= P:
        return None
    square = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if square == 0:
        return None if sign else 0
    x = pow(square, (P + 3) // 8, P)
    if (x * x - square) % P:
        x = x * ROOT % P
    if (x * x - square) % P:
        return None
    return P - x if x & 1 != sign else x


def _pack(point) -> bytes:
    turn = pow(point[2], P - 2, P)
    x, y = point[0] * turn % P, point[1] * turn % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def _open(data: bytes):
    y = int.from_bytes(data, "little")
    sign, y = y >> 255, y & (1 << 255) - 1
    x = _x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


_y = 4 * pow(5, P - 2, P) % P
_bx = _x(_y, 0)
BASE = (_bx, _y, 1, _bx * _y % P)


def _secret(secret: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(secret).digest()
    a = int.from_bytes(h[:32], "little")
    return a & (1 << 254) - 8 | 1 << 254, h[32:]


def _number(*parts: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % L


def public(secret: bytes) -> bytes:
    return _pack(_times(_secret(secret)[0], BASE))


def sign(secret: bytes, message: bytes) -> bytes:
    a, prefix = _secret(secret)
    key = _pack(_times(a, BASE))
    r = _number(prefix, message)
    point = _pack(_times(r, BASE))
    return point + ((r + _number(point, key, message) * a) % L).to_bytes(32, "little")


def valid(key: bytes, message: bytes, signature: bytes) -> bool:
    if len(key) != 32 or len(signature) != 64:
        return False
    a, r, s = _open(key), _open(signature[:32]), int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= L:
        return False
    return _same(_times(s, BASE), _add(r, _times(_number(signature[:32], key, message), a)))

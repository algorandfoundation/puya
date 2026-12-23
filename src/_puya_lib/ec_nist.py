# ruff: noqa: ARG001
"""
ECDSA verification over NIST prime curves: short Weierstrass curves y^2 = x^3 - 3x + b mod p.

Everything curve specific (byte width, field prime p, group order n, coefficient b and generator
(gx, gy)) is passed in as arguments, so each curve is a thin binding module such as `p384.py`.
"""

from algopy import BigUInt, Bytes, UInt64, op, subroutine


@subroutine
def _ecdsa_verify(
    digest: Bytes,
    r: Bytes,
    s: Bytes,
    qx: Bytes,
    qy: Bytes,
    width: UInt64,
    p: BigUInt,
    n: BigUInt,
    b: BigUInt,
    gx: BigUInt,
    gy: BigUInt,
) -> bool:
    assert digest.length == width, "invalid digest length"
    assert r.length == width, "invalid r length"
    assert s.length == width, "invalid s length"
    assert qx.length == width, "invalid pubkey x length"
    assert qy.length == width, "invalid pubkey y length"

    r_int = BigUInt.from_bytes(r)
    s_int = BigUInt.from_bytes(s)
    if not (r_int and r_int < n and s_int and s_int < n):
        return False

    x = BigUInt.from_bytes(qx)
    y = BigUInt.from_bytes(qy)
    if not (x < p and y < p):
        return False
    if not _is_on_curve(x, y, p, b):
        return False

    z = BigUInt.from_bytes(digest)
    return _verify_equation(z, r_int, s_int, x, y, width, p, n, b, gx, gy)


@subroutine
def _is_on_curve(x: BigUInt, y: BigUInt, p: BigUInt, b: BigUInt) -> bool:
    # x, y < p, so p - x is non-negative and 3 * (p - x) = -3x mod p
    rhs = (x * x % p * x + b + 3 * (p - x)) % p
    return y * y % p == rhs


@subroutine
def _verify_equation(
    z: BigUInt,
    r: BigUInt,
    s: BigUInt,
    qx: BigUInt,
    qy: BigUInt,
    width: UInt64,
    p: BigUInt,
    n: BigUInt,
    b: BigUInt,
    gx: BigUInt,
    gy: BigUInt,
) -> bool:
    op.err()

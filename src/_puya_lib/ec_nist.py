"""
ECDSA verification over NIST prime curves: short Weierstrass curves y^2 = x^3 - 3x + b mod p of
prime order n (cofactor 1).

Everything curve specific (byte width, field prime p, group order n and coefficient b) is passed
in as arguments, so each curve is a thin binding module such as `p384.py`. The product of two
field elements is 2 * width bytes long, so widths over 32 bytes rely on the full-width byte math
of AVM v14, earlier versions limit byte math operands to 64 bytes.

Verification is split around the point arithmetic, which the binding does with the AVM's
`ec_multi_scalar_mul` for its curve, as the curve is an immediate of the opcode and so can't be
an argument here. `_ecdsa_scalars` checks the signature and public key and returns the scalars
u1 and u2, the binding computes R = u1 * G + u2 * Q from them, and `_ecdsa_accept` checks R.
The opcode fails the program for a point that is off the curve or has a coordinate of p or more,
so `_ecdsa_scalars` checks the public key first and rejects it instead.

See "Adding a curve" in section 5 of ARCHITECTURE.md for the limits a new binding must work
within.
"""

from algopy import BigUInt, Bytes, UInt64, op, subroutine


@subroutine
def _ecdsa_scalars(
    digest: Bytes,
    r: Bytes,
    s: Bytes,
    qx: Bytes,
    qy: Bytes,
    width: UInt64,
    p: BigUInt,
    n: BigUInt,
    b: BigUInt,
) -> tuple[bool, Bytes]:
    """
    Checks the signature (r, s) and the public key Q = (qx, qy), and returns whether they are
    valid, and if so u1 = z / s and u2 = r / s mod n, each left padded to width bytes, as the
    scalars of u1 * G + u2 * Q for `ec_multi_scalar_mul`. The program fails if any value is not
    width bytes long.
    """
    assert digest.length == width, "invalid digest length"
    assert r.length == width, "invalid r length"
    assert s.length == width, "invalid s length"
    assert qx.length == width, "invalid pubkey x length"
    assert qy.length == width, "invalid pubkey y length"

    r_int = BigUInt.from_bytes(r)
    s_int = BigUInt.from_bytes(s)
    if not (r_int and r_int < n and s_int and s_int < n):
        return False, Bytes()

    x = BigUInt.from_bytes(qx)
    y = BigUInt.from_bytes(qy)
    if not (x < p and y < p):
        return False, Bytes()
    # this also rejects the point at infinity, which the ec_ opcodes encode as all zero bytes:
    # (0, 0) is not on the curve, as b is not zero
    if not _is_on_curve(x, y, p, b):
        return False, Bytes()

    # 1 / s by Fermat's little theorem
    w = BigUInt.from_bytes(op.bmodexp(s, (n - 2).bytes, n.bytes))
    z = BigUInt.from_bytes(digest)
    u1 = z * w % n
    u2 = r_int * w % n
    return True, _pad(u1, width) + _pad(u2, width)


@subroutine
def _ecdsa_accept(point: Bytes, r: Bytes, width: UInt64, n: BigUInt) -> bool:
    """
    Whether R = u1 * G + u2 * Q, as `ec_multi_scalar_mul` returns it (x then y, each width bytes),
    matches r: R is not the point at infinity (all zero bytes), and x(R) mod n == r
    """
    if point == op.bzero(width * 2):
        return False
    x = BigUInt.from_bytes(op.extract(point, 0, width))
    return x % n == BigUInt.from_bytes(r)


@subroutine
def _is_on_curve(x: BigUInt, y: BigUInt, p: BigUInt, b: BigUInt) -> bool:
    # x, y < p, so p - x is non-negative and 3 * (p - x) = -3x mod p
    rhs = (x * x % p * x + b + 3 * (p - x)) % p
    return y * y % p == rhs


@subroutine
def _pad(value: BigUInt, width: UInt64) -> Bytes:
    return op.bzero(width) | value.bytes

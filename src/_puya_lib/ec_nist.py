"""
ECDSA verification over NIST prime curves: short Weierstrass curves y^2 = x^3 - 3x + b mod p of
prime order n (cofactor 1).

Everything curve specific (byte width, field prime p, group order n, coefficient b and a table of
precomputed multiples of the generator G) is passed in as arguments, so each curve is a thin
binding module such as `p384.py`. The product of two field elements is 2 * width bytes long, so
widths over 32 bytes rely on the full-width byte math of AVM v14, earlier versions limit byte math
operands to 64 bytes.

u1 * G + u2 * Q is computed with interleaved width-w NAF (wNAF) digits of u1 and u2, sharing the
doublings: u1 over the binding's table of affine odd multiples G, 3G, ..., (2^(w - 1) - 1) G, and
u2 over odd multiples of Q computed at runtime. A negative digit adds the point with y negated.

Points are in Jacobian coordinates (X, Y, Z), which is the affine point (X / Z^2, Y / Z^3), and
the point at infinity is (0, 0, 0). Coordinates are kept reduced mod p between point operations,
inside them products are combined before a single reduction where that is cheaper.

See "Adding a curve" in section 5 of ARCHITECTURE.md for the limits a new binding must work
within.
"""

from algopy import BigUInt, Bytes, UInt64, op, subroutine, urange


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
    g_table: Bytes,
    q_window: UInt64,
) -> bool:
    """
    g_table holds the affine odd multiples G, 3G, ..., (2^(w - 1) - 1) G of the generator for a
    wNAF window 2 <= w <= 7, each as x then y left padded to width bytes, so it is
    2 * width * 2^(w - 2) bytes long. q_window (2 <= q_window <= 7) is the wNAF window for u2,
    whose table of 2^(q_window - 2) odd multiples of Q and their negations is computed for each
    verification, 4 * width * 2^(q_window - 2) bytes long. Both tables must fit in 4096 bytes, so
    for P-384 q_window is at most 6.
    """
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
    return _verify_equation(z, r_int, s_int, x, y, width, p, n, g_table, q_window)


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
    g_table: Bytes,
    q_window: UInt64,
) -> bool:
    # R = u1 * G + u2 * Q, with u1 = z / s and u2 = r / s mod n (s^-1 by Fermat's little theorem)
    w = BigUInt.from_bytes(op.bmodexp(s.bytes, (n - 2).bytes, n.bytes))
    u1 = z * w % n
    u2 = r * w % n
    bits = op.bitlen(n.bytes)
    # the G table holds 2^(window - 2) points of 2 * width bytes
    g_window = op.bitlen(g_table.length // (width * 2)) + 1
    q_table = _odd_multiples(qx, qy, UInt64(1) << (q_window - 2), width, p)
    # digit i of u1 is byte 2i, digit i of u2 is byte 2i + 1, for i in 0..bits
    digits = op.bzero((bits + 1) * 2)
    digits = _wnaf(digits, u1, g_window, bits, UInt64(0))
    digits = _wnaf(digits, u2, q_window, bits, UInt64(1))
    x, zj = _double_scalar_mul(digits, g_table, q_table, width, p)
    # accept if x(R) mod n == r, without converting R to affine: x(R) = X / Z^2, and as
    # p < 2n, x(R) mod n == r means x(R) is either r or r + n
    if not zj:
        return False
    zz = zj * zj % p
    if x == r * zz % p:
        return True
    r_plus_n = r + n
    return r_plus_n < p and x == r_plus_n * zz % p


@subroutine
def _odd_multiples(qx: BigUInt, qy: BigUInt, count: UInt64, width: UInt64, p: BigUInt) -> Bytes:
    """
    Returns the affine odd multiples Q, 3Q, ..., (2 * count - 1) * Q and then their negations, as
    slots of 2 * width bytes, each slot the negated point (p - x then p - y, left padded to width
    bytes) that _madd takes to add the point.

    Each step adds D = 2Q with a co-Z addition (Meloni's ZADDU): given D and (2i - 1) Q in
    Jacobian coordinates with the same Z, it returns (2i + 1) Q, and D rescaled to the same Z as
    that. None of the additions is exceptional: (2i - 1) Q = +-2Q needs (2i - 3) Q or (2i + 1) Q
    to be the point at infinity, but Q has prime order n > 2 * count + 1.
    The points are then converted to affine with a single inversion (Montgomery's trick).
    """
    p2 = p + p
    dx, dy, zj = _dbl_sub(qx, qy, BigUInt(1), p)
    # Q with the same Z as D
    z2 = zj * zj % p
    x = qx * z2 % p
    y = qy * z2 * zj % p
    # Jacobian points (2i + 1) * Q for i in 1..count - 1, as X, Y, Z and the product of the Z
    # of the points before it, each left padded to width bytes
    jacobian = Bytes()
    product = BigUInt(1)
    for _i in urange(1, count):
        h = dx + p - x
        c = h * h % p
        w1 = dx * c % p
        w2 = x * c % p
        dy_y = dy + p - y
        x = (dy_y * dy_y + p2 - w1 - w2) % p
        dy = dy * (w1 + p - w2) % p
        y = (dy_y * (w1 + p - x) + p - dy) % p
        dx = w1
        zj = zj * h % p
        jacobian += _pad(x, width) + _pad(y, width) + _pad(zj, width) + _pad(product, width)
        product = product * zj % p
    inverse = BigUInt.from_bytes(op.bmodexp(product.bytes, (p - 2).bytes, p.bytes))

    table = Bytes()
    negations = Bytes()
    offset = jacobian.length
    while offset:
        offset -= width * 4
        x = BigUInt.from_bytes(op.extract(jacobian, offset, width))
        y = BigUInt.from_bytes(op.extract(jacobian, offset + width, width))
        zj = BigUInt.from_bytes(op.extract(jacobian, offset + width * 2, width))
        prefix = BigUInt.from_bytes(op.extract(jacobian, offset + width * 3, width))
        # inverse is the inverse of the product of this Z and the Z before it
        z_inv = inverse * prefix % p
        inverse = inverse * zj % p
        z_inv2 = z_inv * z_inv % p
        neg_x = _pad((p - x) * z_inv2 % p, width)
        y = y * z_inv2 * z_inv % p
        table = neg_x + _pad(p - y, width) + table
        negations = neg_x + _pad(y, width) + negations
    neg_qx = _pad(p - qx, width)
    return neg_qx + _pad(p - qy, width) + table + neg_qx + _pad(qy, width) + negations


@subroutine
def _wnaf(digits: Bytes, scalar: BigUInt, window: UInt64, bits: UInt64, lane: UInt64) -> Bytes:
    """
    Writes the width-window NAF of scalar (< 2^bits) to digits: digit i, odd with
    |digit| < 2^(window - 1), goes to byte 2i + lane as 0 for no digit, else 64 plus the index
    (|digit| >> 1) of |digit| * P in a table of odd multiples of P, plus 2^(window - 2) + 128 if
    it is negative (so the index of -|digit| * P if the negations follow the multiples)
    """
    # big-endian, with 8 zero bytes in front so 8 bytes can be read at any bit position, idx is
    # the getbit index (which counts from the most significant bit) of bit last - idx
    size = (bits + 7) // 8 + 8
    last = size * 8 - 1
    stop = last - bits
    # a sentinel bit above the highest window ends the scan for set bits
    value = op.setbit_bytes(op.bzero(size) | scalar.bytes, stop - window - 1, True)  # noqa: FBT003
    mask = (UInt64(1) << window) - 1
    half = mask >> 1
    negative = (UInt64(1) << (window - 2)) + 192
    index_end = last * 2 + lane
    carry = False
    idx = last
    while True:
        # skip to the next bit that differs from the carry
        while op.getbit(value, idx) == carry:
            idx -= 1
        if idx < stop:
            break
        # the window from bit last - idx up, plus the carry, which is odd
        word = op.extract_uint64(value, (idx >> 3) - 7) >> (7 - (idx & 7)) & mask
        if carry:
            word += 1
        # a word over 2^(window - 1) is the negative digit word - 2^window
        carry = word > half
        if carry:
            code = ((mask - word) >> 1) + negative
        else:
            code = (word >> 1) + 64
        digits = op.setbyte(digits, index_end - idx * 2, code)
        idx -= window
    return digits


@subroutine
def _double_scalar_mul(
    digits: Bytes, g_table: Bytes, q_table: Bytes, width: UInt64, p: BigUInt
) -> tuple[BigUInt, BigUInt]:
    """
    Returns X and Z of the Jacobian point u1 * G + u2 * Q, from the interleaved wNAF digits of u1
    and u2 (see _wnaf) and the tables of affine odd multiples of G and Q
    """
    p2 = p + p
    # the G table holds the multiples, the Q table the negated points to add (see _odd_multiples)
    g_index = g_table.length // (width * 2) - 1
    # from the point at infinity (0, 0, 0), skipping the leading zero digits, offset is that of
    # the digits for the next bit (the first doubling is wasted, but keeps the additions in one
    # place)
    x = BigUInt(0)
    y = BigUInt(0)
    zj = BigUInt(0)
    offset = digits.length
    while offset and not op.extract_uint16(digits, offset - 2):
        offset -= 2
    while offset:
        offset -= 2
        x, y, zj = _dbl(x, y, zj, p, p2)
        pair = op.extract_uint16(digits, offset)
        if pair:
            code = pair >> 8
            if code:
                x2, y2 = _slot(g_table, code & g_index, width)
                # _madd takes the negated point, and a negative digit adds (x2, p - y2)
                if code >> 7:
                    neg_y2 = y2
                else:
                    neg_y2 = p - y2
                x, y, zj = _madd(x, y, zj, p - x2, neg_y2, p)
            code = pair & 255
            if code:
                neg_x2, neg_y2 = _slot(q_table, code & 63, width)
                x, y, zj = _madd(x, y, zj, neg_x2, neg_y2, p)
    return x, zj


@subroutine(inline=True)
def _slot(table: Bytes, index: UInt64, width: UInt64) -> tuple[BigUInt, BigUInt]:
    """The two coordinates in slot index of a table of points"""
    offset = index * width * 2
    first = BigUInt.from_bytes(op.extract(table, offset, width))
    second = BigUInt.from_bytes(op.extract(table, offset + width, width))
    return first, second


@subroutine(inline=True)
def _dbl(
    x: BigUInt, y: BigUInt, z: BigUInt, p: BigUInt, p2: BigUInt
) -> tuple[BigUInt, BigUInt, BigUInt]:
    """
    Doubles (x, y, z) with dbl-2001-b for a = -3, given p2 = 2p. Doubling the point at infinity
    (0, 0, 0) gives (0, 0, 0), and a finite point never doubles to infinity, as prime order
    curves have no point of order 2.
    """
    delta = z * z % p
    y2 = y + y
    gamma2 = y2 * y % p  # 2 gamma
    gamma4 = gamma2 + gamma2
    neg_x = p - x
    neg_beta4 = neg_x * gamma4  # -4 beta mod p, < 4p^2
    t = neg_x + delta
    neg_alpha = (t + t + t) * (x + delta) % p  # 3 (delta - x) (x + delta) = -alpha
    x3 = (neg_alpha * neg_alpha + neg_beta4 + neg_beta4) % p
    # (2p - 2 gamma) 4 gamma = -8 gamma^2 mod p
    y3 = (neg_alpha * (neg_beta4 + x3) + (p2 - gamma2) * gamma4) % p
    z3 = y2 * z % p
    return x3, y3, z3


@subroutine
def _dbl_sub(x: BigUInt, y: BigUInt, z: BigUInt, p: BigUInt) -> tuple[BigUInt, BigUInt, BigUInt]:
    return _dbl(x, y, z, p, p + p)


@subroutine(inline=True)
def _madd(
    x1: BigUInt,
    y1: BigUInt,
    z1: BigUInt,
    neg_x2: BigUInt,
    neg_y2: BigUInt,
    p: BigUInt,
) -> tuple[BigUInt, BigUInt, BigUInt]:
    """
    Adds the finite affine point (x2, y2), given as its negation (p - x2, p - y2), to (x1, y1, z1).
    The point at infinity must be (0, 0, 0).
    """
    z1z1 = z1 * z1 % p
    neg_h = (x1 + neg_x2 * z1z1) % p  # X1 - U2 = -H
    neg_r = (y1 + neg_y2 * (z1 * z1z1)) % p  # Y1 - S2 = -r
    if neg_h:
        hh = neg_h * neg_h % p
        neg_h3 = neg_h * hh  # -H^3, < p^2
        neg_v = (p - x1) * hh  # -X1 H^2, < p^2
        x3 = (neg_r * neg_r + neg_h3 + neg_v + neg_v) % p  # r^2 - H^3 - 2 X1 H^2
        y3 = (neg_r * (neg_v + x3) + y1 * neg_h3) % p  # r (X1 H^2 - X3) - Y1 H^3
        z3 = z1 * (p - neg_h) % p  # Z1 H
    else:
        x3, y3, z3 = _madd_same_x(x1, y1, z1, neg_x2, neg_y2, neg_r, p)
    return x3, y3, z3


@subroutine
def _madd_same_x(
    x1: BigUInt,
    y1: BigUInt,
    z1: BigUInt,
    neg_x2: BigUInt,
    neg_y2: BigUInt,
    neg_r: BigUInt,
    p: BigUInt,
) -> tuple[BigUInt, BigUInt, BigUInt]:
    """The exceptional cases of _madd, where both points have the same x (H = 0)"""
    if not z1:
        # (0, 0, 0) is the point at infinity
        return (p - neg_x2) % p, (p - neg_y2) % p, BigUInt(1)
    if neg_r:
        # the points are each other's negation
        return BigUInt(0), BigUInt(0), BigUInt(0)
    return _dbl_sub(x1, y1, z1, p)


@subroutine
def _pad(value: BigUInt, width: UInt64) -> Bytes:
    return op.bzero(width) | value.bytes

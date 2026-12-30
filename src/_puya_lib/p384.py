"""
NIST P-384 (secp384r1) binding of the curve-generic ECDSA verification in `ec_nist.py`.

It passes the curve's domain parameters to `_ecdsa_scalars`, computes u1 * G + u2 * Q with the
AVM's `ec_multi_scalar_mul P384`, and checks the result with `_ecdsa_accept`.
"""

from algopy import BigUInt, Bytes, UInt64, op, subroutine
from algopy._hints import __pure

from _puya_lib.ec_nist import _ecdsa_accept, _ecdsa_scalars

# domain parameters from SEC 2 v2, section 2.5.1 (secp384r1), the curve coefficient a is -3
P = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFFFFF_00000000_00000000_FFFFFFFF  # noqa: E501
N = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_C7634D81_F4372DDF_581A0DB2_48B0A77A_ECEC196A_CCC52973  # noqa: E501
B = 0xB3312FA7_E23EE7E4_988E056B_E3F82D19_181D9C6E_FE814112_0314088F_5013875A_C656398D_8A2ED19D_2A85C8ED_D3EC2AEF  # noqa: E501
# the generator, as the ec_ opcodes encode a point: x then y, each in 48 big-endian bytes
G = (
    # x
    "aa87ca22be8b05378eb1c71ef320ad746e1d3b628ba79b98"
    "59f741e082542a385502f25dbf55296c3a545e3872760ab7"
    # y
    "3617de4a96262c6f5d9e98bf9292dc29f8f41dbd289a147c"
    "e9da3113b5f0b8c00a60b1ce1d7e819d7a431d7c90ea0e5f"
)


@__pure
@subroutine(inline=False)
def ecdsa_p384_verify(digest: Bytes, r: Bytes, s: Bytes, pubkey_x: Bytes, pubkey_y: Bytes) -> bool:
    ok, scalars = _ecdsa_scalars(
        digest,
        r,
        s,
        pubkey_x,
        pubkey_y,
        width=UInt64(48),
        p=BigUInt(P),
        n=BigUInt(N),
        b=BigUInt(B),
    )
    if not ok:
        return False
    # u1 * G + u2 * Q, here as the group is an immediate, which can't be a subroutine argument
    point = op.EllipticCurve.scalar_mul_multi(
        op.EC.P384, Bytes.from_hex(G) + pubkey_x + pubkey_y, scalars
    )
    return _ecdsa_accept(point, r, width=UInt64(48), n=BigUInt(N))

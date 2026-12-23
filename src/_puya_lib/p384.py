"""NIST P-384 (secp384r1) binding of the curve-generic ECDSA verification in `ec_nist.py`."""

from algopy import BigUInt, Bytes, UInt64, subroutine
from algopy._hints import __pure

from _puya_lib.ec_nist import _ecdsa_verify

# domain parameters from SEC 2 v2, section 2.5.1 (secp384r1), the curve coefficient a is -3
P = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFFFFF_00000000_00000000_FFFFFFFF  # noqa: E501
N = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_C7634D81_F4372DDF_581A0DB2_48B0A77A_ECEC196A_CCC52973  # noqa: E501
B = 0xB3312FA7_E23EE7E4_988E056B_E3F82D19_181D9C6E_FE814112_0314088F_5013875A_C656398D_8A2ED19D_2A85C8ED_D3EC2AEF  # noqa: E501
GX = 0xAA87CA22_BE8B0537_8EB1C71E_F320AD74_6E1D3B62_8BA79B98_59F741E0_82542A38_5502F25D_BF55296C_3A545E38_72760AB7  # noqa: E501
GY = 0x3617DE4A_96262C6F_5D9E98BF_9292DC29_F8F41DBD_289A147C_E9DA3113_B5F0B8C0_0A60B1CE_1D7E819D_7A431D7C_90EA0E5F  # noqa: E501


@__pure
@subroutine(inline=False)
def ecdsa_p384_verify(digest: Bytes, r: Bytes, s: Bytes, pubkey_x: Bytes, pubkey_y: Bytes) -> bool:
    return _ecdsa_verify(
        digest,
        r,
        s,
        pubkey_x,
        pubkey_y,
        width=UInt64(48),
        p=BigUInt(P),
        n=BigUInt(N),
        b=BigUInt(B),
        gx=BigUInt(GX),
        gy=BigUInt(GY),
    )

"""Recomputes the precomputed multiples of G in the P-384 binding (src/_puya_lib/p384.py)."""

import ast

from tests import VCS_ROOT

_BINDING = VCS_ROOT / "src" / "_puya_lib" / "p384.py"

# domain parameters from SEC 2 v2, section 2.5.1 (secp384r1), the curve coefficient a is -3
_P = 2**384 - 2**128 - 2**96 + 2**32 - 1
_GX = 0xAA87CA22_BE8B0537_8EB1C71E_F320AD74_6E1D3B62_8BA79B98_59F741E0_82542A38_5502F25D_BF55296C_3A545E38_72760AB7  # noqa: E501
_GY = 0x3617DE4A_96262C6F_5D9E98BF_9292DC29_F8F41DBD_289A147C_E9DA3113_B5F0B8C0_0A60B1CE_1D7E819D_7A431D7C_90EA0E5F  # noqa: E501
_WIDTH = 48


def test_p384_g_table_is_odd_multiples_of_generator() -> None:
    constants = _module_constants()
    assert (constants["P"], constants["GX"], constants["GY"]) == (_P, _GX, _GY)
    table_hex = constants["G_TABLE"]
    assert isinstance(table_hex, str)
    table = bytes.fromhex(table_hex)
    slot = 2 * _WIDTH
    count = len(table) // slot
    # the table of a wNAF window w holds 2^(w - 2) points, ec_nist derives w from its length
    assert len(table) == count * slot
    assert count >= 1
    assert count & (count - 1) == 0

    expected = b"".join(
        x.to_bytes(_WIDTH, "big") + y.to_bytes(_WIDTH, "big") for x, y in _odd_multiples(count)
    )

    assert table == expected


def _module_constants() -> dict[str, object]:
    module = ast.parse(_BINDING.read_text(encoding="utf8"))
    return {
        target.id: ast.literal_eval(node.value)
        for node in module.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _odd_multiples(count: int) -> list[tuple[int, int]]:
    """Affine G, 3G, ..., (2 * count - 1) * G"""
    g = (_GX, _GY)
    g2 = _add(g, g)
    points = [g]
    while len(points) < count:
        points.append(_add(points[-1], g2))
    return points


def _add(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    """Affine addition of finite points whose sum is finite"""
    (ax, ay), (bx, by) = a, b
    if a == b:
        slope = (3 * ax * ax - 3) * pow(2 * ay, -1, _P) % _P
    else:
        assert ax != bx
        slope = (by - ay) * pow(bx - ax, -1, _P) % _P
    x = (slope * slope - ax - bx) % _P
    y = (slope * (ax - x) - ay) % _P
    assert (y * y - (x * x * x - 3 * x)) % _P == (_GY * _GY - (_GX**3 - 3 * _GX)) % _P  # on curve
    return x, y

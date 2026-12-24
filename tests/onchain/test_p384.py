"""Tests `op.ecdsa_p384_verify`, by simulating a logic sig that calls it on the fnet6 network.

See scripts/future_net/README.md for how to start the network.

The implementation is compiled with the program, at the program's optimization level, so the
tests run at every level.

The Wycheproof vectors in data/wycheproof_ecdsa_secp384r1_sha384_test.json are
testvectors_v1/ecdsa_secp384r1_sha384_test.json from https://github.com/C2SP/wycheproof at commit
cb2308fa39a7451e03405ef4796d62dc9924d82d, licensed under the Apache License, Version 2.0.
"""

import functools
import hashlib
import json
import random
import typing
from collections.abc import Sequence
from pathlib import Path

import algokit_utils as au
import attrs
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature

from puya.awst.pseudo_ops import PseudoOp
from puya.compilation_artifacts import CompiledLogicSig
from tests import TEST_CASES_DIR
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case
from tests.utils.lsig_sim import LsigSimResult, simulate_lsig

pytestmark = [pytest.mark.avm14, pytest.mark.avm14_ec]

_DATA_DIR = Path(__file__).parent / "data"


@attrs.frozen
class CurveCase:
    name: str
    curve: ec.EllipticCurve
    hash: hashes.HashAlgorithm
    width: int
    lsig: str
    """name of the logic sig in test_cases/pseudo_ops that verifies its 5 args"""
    cost_estimate: int
    """the pseudo-op's cost_estimate, which no verification may exceed"""
    wycheproof: str
    """file name of the curve's Wycheproof ECDSA vectors in the data directory"""
    p: int
    n: int
    gx: int
    gy: int

    def to_bytes(self, value: int) -> bytes:
        return value.to_bytes(self.width, "big")


P384 = CurveCase(
    name="P384",
    curve=ec.SECP384R1(),
    hash=hashes.SHA384(),
    width=48,
    lsig="p384_verifier",
    cost_estimate=PseudoOp.ecdsa_p384_verify.value.cost_estimate,
    wycheproof="wycheproof_ecdsa_secp384r1_sha384_test.json",
    p=2**384 - 2**128 - 2**96 + 2**32 - 1,
    n=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_C7634D81_F4372DDF_581A0DB2_48B0A77A_ECEC196A_CCC52973,
    gx=0xAA87CA22_BE8B0537_8EB1C71E_F320AD74_6E1D3B62_8BA79B98_59F741E0_82542A38_5502F25D_BF55296C_3A545E38_72760AB7,
    gy=0x3617DE4A_96262C6F_5D9E98BF_9292DC29_F8F41DBD_289A147C_E9DA3113_B5F0B8C0_0A60B1CE_1D7E819D_7A431D7C_90EA0E5F,
)
_CURVES = [P384]


@attrs.frozen
class _Vector:
    tc_id: int
    comment: str
    valid: bool
    digest: bytes
    r: int
    s: int
    qx: int
    qy: int


@attrs.frozen
class _Wycheproof:
    total: int
    runnable: Sequence[_Vector]
    skipped: Sequence[tuple[int, str]]
    """(tcId, result) of the vectors whose signature can't be passed as two width-byte values"""


@functools.cache
def _wycheproof(case: CurveCase) -> _Wycheproof:
    data = json.loads((_DATA_DIR / case.wycheproof).read_text(encoding="utf8"))
    runnable = []
    skipped = []
    total = 0
    for group in data["testGroups"]:
        qx = int(group["publicKey"]["wx"], 16)
        qy = int(group["publicKey"]["wy"], 16)
        for test in group["tests"]:
            total += 1
            # the pseudo-op takes r and s as width-byte values, so vectors that only test the
            # DER encoding of the signature (or have an r or s that doesn't fit) can't be expressed
            try:
                r, s = decode_dss_signature(bytes.fromhex(test["sig"]))
            except ValueError:
                skipped.append((test["tcId"], test["result"]))
                continue
            if not (0 <= r < 2 ** (8 * case.width) and 0 <= s < 2 ** (8 * case.width)):
                skipped.append((test["tcId"], test["result"]))
                continue
            digest = hashlib.new(case.hash.name, bytes.fromhex(test["msg"])).digest()
            assert test["result"] in ("valid", "invalid")
            runnable.append(
                _Vector(
                    tc_id=test["tcId"],
                    comment=test["comment"],
                    valid=test["result"] == "valid",
                    digest=digest,
                    r=r,
                    s=s,
                    qx=qx,
                    qy=qy,
                )
            )
    assert total == data["numberOfTests"]
    return _Wycheproof(total=total, runnable=runnable, skipped=skipped)


def _wycheproof_params() -> list[typing.Any]:
    return [
        pytest.param(
            optimization_level,
            case,
            vector,
            id=f"{case.name}-{vector.tc_id}-O{optimization_level}",
        )
        for optimization_level in (0, 1, 2)
        for case in _CURVES
        for vector in _wycheproof(case).runnable
    ]


@functools.cache
def _compile_lsig(name: str, optimization_level: int) -> bytes:
    result = compile_from_test_case(
        PuyaTestCase(TEST_CASES_DIR / "pseudo_ops"),
        output_bytecode=True,
        optimization_level=optimization_level,
    )
    (lsig,) = (
        artifact
        for artifact in result.teal
        if isinstance(artifact, CompiledLogicSig) and artifact.metadata.name == name
    )
    bytecode = lsig.program.bytecode
    assert bytecode is not None
    return bytecode


def _verify(
    client: au.AlgorandClient,
    case: CurveCase,
    optimization_level: int,
    digest: bytes,
    r: bytes | int,
    s: bytes | int,
    qx: bytes | int,
    qy: bytes | int,
) -> LsigSimResult:
    args = [
        value if isinstance(value, bytes) else case.to_bytes(value) for value in (r, s, qx, qy)
    ]
    program = _compile_lsig(case.lsig, optimization_level)
    return simulate_lsig(client, program, [digest, *args])


def _assert_rejected(result: LsigSimResult) -> None:
    """Asserts the logic sig returned false, rather than failing (which reports an err=...)"""
    assert not result.passed
    assert result.failure_message is not None
    assert result.failure_message.endswith("rejected by logic"), result.failure_message


def _assert_verdict(result: LsigSimResult, *, valid: bool) -> None:
    """Asserts the logic sig accepted a valid signature, or returned false for an invalid one"""
    if valid:
        assert result.passed, result.failure_message
    else:
        _assert_rejected(result)


def _assert_within_estimate(case: CurveCase, result: LsigSimResult) -> None:
    assert result.budget_consumed is not None
    assert 0 < result.budget_consumed <= case.cost_estimate


def _signatures(
    case: CurveCase, count: int, label: str = "signatures"
) -> list[tuple[bytes, int, int, int, int]]:
    rng = random.Random(f"{case.name} {label}")
    signatures = []
    for _ in range(count):
        key = ec.derive_private_key(rng.randrange(1, case.n), case.curve)
        digest = rng.randbytes(case.width)
        der = key.sign(digest, ec.ECDSA(Prehashed(case.hash), deterministic_signing=True))
        r, s = decode_dss_signature(der)
        public = key.public_key().public_numbers()
        signatures.append((digest, r, s, public.x, public.y))
    return signatures


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_valid_random(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    for digest, r, s, qx, qy in _signatures(case, 8):
        result = _verify(future_localnet, case, optimization_level, digest, r, s, qx, qy)

        _assert_verdict(result, valid=True)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_valid_short_scalars(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # valid signatures whose u1 and u2 are below 2^(bitlen(n) - 128), so they are left padded
    # with zero bytes to the scalar width of the multi-scalar multiplication
    rng = random.Random(f"{case.name} short scalars")
    for _ in range(4):
        d = rng.randrange(1, case.n)
        u1 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        u2 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        _assert_valid_for_scalars(future_localnet, case, optimization_level, d, u1, u2)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize(
    "key",
    [
        pytest.param(1, id="Q=G"),
        pytest.param(-1, id="Q=-G"),
        pytest.param(3, id="Q=3G"),
        pytest.param(-3, id="Q=-3G"),
    ],
)
def test_p384_small_multiple_key(
    future_localnet: au.AlgorandClient, case: CurveCase, key: int, optimization_level: int
) -> None:
    # Q = key * G, so the points of the multi-scalar multiplication are multiples of each other,
    # with u1 = key * u2, u1 G + u2 Q is 2 u1 G (key 1 and 3) or the point at infinity (-1, -3)
    d = key % case.n
    rng = random.Random(f"{case.name} small multiple {key}")
    for _ in range(2):
        u2 = rng.randrange(1, case.n)
        u1 = rng.randrange(1, case.n)
        _assert_valid_for_scalars(future_localnet, case, optimization_level, d, u1, u2)
    u2 = rng.randrange(1, case.n)
    u1 = abs(key) * u2 % case.n
    if key > 0:
        _assert_valid_for_scalars(future_localnet, case, optimization_level, d, u1, u2)
    else:
        _assert_sum_at_infinity_rejected(future_localnet, case, optimization_level, d, u1, u2)
    # and signatures with full-length scalars
    key_pair = ec.derive_private_key(d, case.curve)
    public = key_pair.public_key().public_numbers()
    for _ in range(2):
        digest = rng.randbytes(case.width)
        der = key_pair.sign(digest, ec.ECDSA(Prehashed(case.hash), deterministic_signing=True))
        r, s = decode_dss_signature(der)
        result = _verify(
            future_localnet, case, optimization_level, digest, r, s, public.x, public.y
        )

        _assert_verdict(result, valid=True)


def _assert_valid_for_scalars(
    client: au.AlgorandClient, case: CurveCase, optimization_level: int, d: int, u1: int, u2: int
) -> None:
    """Verifies a signature by the key d whose verification computes u1 * G + u2 * Q"""
    k = (u1 + u2 * d) % case.n
    r = ec.derive_private_key(k, case.curve).public_key().public_numbers().x % case.n
    s = r * pow(u2, -1, case.n) % case.n
    digest = case.to_bytes(u1 * s % case.n)
    public = ec.derive_private_key(d, case.curve).public_key().public_numbers()
    # (u1 + 1) G + u2 Q = R + G, whose x is not r
    other_digest = case.to_bytes((u1 + 1) * s % case.n)

    result = _verify(client, case, optimization_level, digest, r, s, public.x, public.y)
    other = _verify(client, case, optimization_level, other_digest, r, s, public.x, public.y)

    assert result.passed, result.failure_message
    _assert_rejected(other)


def _assert_sum_at_infinity_rejected(
    client: au.AlgorandClient, case: CurveCase, optimization_level: int, d: int, u1: int, u2: int
) -> None:
    """
    Verifies a signature by the key d whose verification computes u1 * G + u2 * Q, which must be
    the point at infinity (u1 = -u2 * d mod n), and so is rejected whatever r is
    """
    assert (u1 + u2 * d) % case.n == 0
    rng = random.Random(f"{case.name} infinity {d} {u1} {u2}")
    r = rng.randrange(1, case.n)
    s = r * pow(u2, -1, case.n) % case.n
    digest = case.to_bytes(u1 * s % case.n)
    public = ec.derive_private_key(d, case.curve).public_key().public_numbers()

    result = _verify(client, case, optimization_level, digest, r, s, public.x, public.y)

    _assert_rejected(result)


@pytest.mark.parametrize(("optimization_level", "case", "vector"), _wycheproof_params())
def test_p384_wycheproof(
    future_localnet: au.AlgorandClient, optimization_level: int, case: CurveCase, vector: _Vector
) -> None:
    result = _verify(
        future_localnet,
        case,
        optimization_level,
        vector.digest,
        vector.r,
        vector.s,
        vector.qx,
        vector.qy,
    )

    _assert_verdict(result, valid=vector.valid)
    _assert_within_estimate(case, result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_wycheproof_coverage(case: CurveCase) -> None:
    vectors = _wycheproof(case)

    # the pseudo-op takes r and s as fixed-width values, so the vectors that test the DER (or BER)
    # encoding of the signature, and those with an r or s of 2^(8 * width) or more, are outside
    # its contract and skipped: they are all invalid, so every valid signature is run. For P-384
    # that skips 235 of 504 vectors (222 encoding cases, 13 oversized r or s)
    assert [tc_id for tc_id, result in vectors.skipped if result != "invalid"] == []
    assert len(vectors.runnable) + len(vectors.skipped) == vectors.total
    assert len(vectors.skipped) < 0.5 * vectors.total


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_infinity_result_rejected(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # with Q = G and r = s = 1: u1 = n - 1 and u2 = 1, so u1 * G + u2 * Q is the point at infinity
    digest = case.to_bytes(case.n - 1)
    result = _verify(future_localnet, case, optimization_level, digest, 1, 1, case.gx, case.gy)

    _assert_rejected(result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_rejects_sum_at_infinity(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # for a key d and any r and s, z = -r * d mod n gives u1 * G + u2 * Q = (z + r * d) / s * G,
    # the point at infinity, which the multi-scalar multiplication returns as all zero bytes
    rng = random.Random(f"{case.name} sum at infinity")
    for _ in range(2):
        d = rng.randrange(1, case.n)
        u2 = rng.randrange(1, case.n)
        _assert_sum_at_infinity_rejected(
            future_localnet, case, optimization_level, d, -u2 * d % case.n, u2
        )


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_rejects_identity_pubkey(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # the point at infinity in the encoding of the ec_ opcodes, which is not on the curve, so it
    # is rejected before the multi-scalar multiplication, rather than passed to it
    ((digest, r, s, _, _),) = _signatures(case, 1)
    zeros = bytes(case.width)

    result = _verify(future_localnet, case, optimization_level, digest, r, s, zeros, zeros)

    _assert_rejected(result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_zero_u1(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # a digest of 0 or n gives u1 = 0, passed to the multi-scalar multiplication as zero bytes
    rng = random.Random(f"{case.name} zero u1")
    d = rng.randrange(1, case.n)
    for digest in (0, case.n):
        u2 = rng.randrange(1, case.n)
        k = u2 * d % case.n
        r = ec.derive_private_key(k, case.curve).public_key().public_numbers().x % case.n
        s = r * pow(u2, -1, case.n) % case.n
        public = ec.derive_private_key(d, case.curve).public_key().public_numbers()

        result = _verify(
            future_localnet,
            case,
            optimization_level,
            case.to_bytes(digest),
            r,
            s,
            public.x,
            public.y,
        )

        assert result.passed, result.failure_message


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_x_of_r_reduced_mod_n(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    vectors = [
        vector
        for vector in _wycheproof(case).runnable
        if vector.valid and "large x-coordinate" in vector.comment
    ]
    assert vectors, "expected a valid Wycheproof vector where x(R) >= n"

    for vector in vectors:
        assert _x_of_r(case, vector) == vector.r + case.n
        result = _verify(
            future_localnet,
            case,
            optimization_level,
            vector.digest,
            vector.r,
            vector.s,
            vector.qx,
            vector.qy,
        )

        assert result.passed, f"{vector.tc_id}: {result.failure_message}"


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize(
    "change",
    ["r = 0", "s = n", "pubkey = (0, 0)", "pubkey x = p", "pubkey off curve"],
)
def test_p384_domain_rejects(
    future_localnet: au.AlgorandClient, case: CurveCase, change: str, optimization_level: int
) -> None:
    ((digest, r, s, qx, qy),) = _signatures(case, 1)
    match change:
        case "r = 0":
            r = 0
        case "s = n":
            s = case.n
        case "pubkey = (0, 0)":
            qx = qy = 0
        case "pubkey x = p":
            qx = case.p
        case "pubkey off curve":
            qy += 1
        case _:
            raise ValueError(change)

    result = _verify(future_localnet, case, optimization_level, digest, r, s, qx, qy)

    _assert_rejected(result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_short_arg_panics(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    ((digest, r, s, qx, qy),) = _signatures(case, 1)
    short_r = case.to_bytes(r)[1:]

    result = _verify(future_localnet, case, optimization_level, digest, short_r, s, qx, qy)

    assert not result.passed
    assert result.failure_message is not None
    assert "assert" in result.failure_message


_BUDGET_SIGNATURES = 20


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize("index", range(_BUDGET_SIGNATURES))
def test_p384_budget(
    future_localnet: au.AlgorandClient, case: CurveCase, index: int, optimization_level: int
) -> None:
    digest, r, s, qx, qy = _signatures(case, _BUDGET_SIGNATURES, "budget")[index]

    result = _verify(future_localnet, case, optimization_level, digest, r, s, qx, qy)

    print(  # noqa: T201
        f"{case.name} verify budget at O{optimization_level}, signature {index}:"
        f" {result.budget_consumed}"
    )
    assert result.passed, result.failure_message
    _assert_within_estimate(case, result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize("verdict", ["valid", "invalid"])
def test_p384_adversarial_worst_case_within_budget(
    future_localnet: au.AlgorandClient, case: CurveCase, verdict: str, optimization_level: int
) -> None:
    """
    The costliest verification, which must stay within cost_estimate. The multi-scalar
    multiplication costs the same for any scalars, and the verification has no branches past the
    domain checks except the final comparison, so what is left to choose is the length of each
    byte math operand, as their costs depend on those lengths. Every operand that depends on the
    input is as long as it can be here: the digest is above n, and r, s, Q, w = 1 / s, u1, u2,
    x(R), and the on-curve check's x * x mod p and p - x all have a non-zero top byte, and the
    products x * x, (x * x mod p) * x, y * y, z * w and r * w are all twice the width, which
    bounds the cost of every input. For P-384 this costs 39,462 at O0 and 39,382
    at O1 and O2, as much as any Wycheproof vector, and cost_estimate (39,500) is the worst of
    these at any level rounded up to a multiple of 500
    """
    valid = verdict == "valid"
    digest, r, s, qx, qy = _adversarial_signature(case, valid=valid)

    result = _verify(future_localnet, case, optimization_level, digest, r, s, qx, qy)

    print(  # noqa: T201
        f"{case.name} adversarial worst case budget at O{optimization_level}"
        f" ({verdict}): {result.budget_consumed}"
    )
    _assert_verdict(result, valid=valid)
    _assert_within_estimate(case, result)


def _adversarial_signature(case: CurveCase, *, valid: bool) -> tuple[bytes, int, int, int, int]:
    """
    A signature, valid or not, whose verification has every operand at its longest, see
    test_p384_adversarial_worst_case_within_budget
    """
    top = 2 ** (8 * case.width - 8)
    # the least value twice the width, for products
    top_product = 2 ** (8 * 2 * case.width - 8)
    rng = random.Random(f"{case.name} adversarial {valid}")
    while True:
        d = rng.randrange(1, case.n)
        public = ec.derive_private_key(d, case.curve).public_key().public_numbers()
        if min(public.x, public.y) < top:
            continue
        # the on-curve check of Q, as _is_on_curve computes it
        xx = public.x * public.x
        xx_mod_p = xx % case.p
        if min(xx_mod_p, case.p - public.x) < top:
            continue
        if min(xx, xx_mod_p * public.x, public.y * public.y) < top_product:
            continue
        # k = u1 + u2 * d, chosen for a valid signature, from which r = x(kG) mod n follows
        k = rng.randrange(1, case.n)
        x_of_r = ec.derive_private_key(k, case.curve).public_key().public_numbers().x
        if x_of_r < top:
            continue
        r = x_of_r % case.n if valid else rng.randrange(top, case.n)
        if r < top:
            continue
        # z = u1 * s is above n, u2 = r / s and u1 = k - u2 * d
        z = rng.randrange(case.n, 2 ** (8 * case.width))
        u1_s = z % case.n
        # s = (z + r * d) / k makes u1 * G + u2 * Q = kG
        s = (u1_s + r * d) * pow(k, -1, case.n) % case.n
        if s < top:
            continue
        w = pow(s, -1, case.n)
        u1 = z * w % case.n
        u2 = r * w % case.n
        if min(w, u1, u2) < top or min(z * w, r * w) < top_product:
            continue
        return case.to_bytes(z), r, s, public.x, public.y


def _x_of_r(case: CurveCase, vector: _Vector) -> int:
    """Affine x of R = u1 * G + u2 * Q, computed in Python"""
    w = pow(vector.s, -1, case.n)
    u1 = int.from_bytes(vector.digest, "big") * w % case.n
    u2 = vector.r * w % case.n
    point = _add(case, _mul(case, u1, (case.gx, case.gy)), _mul(case, u2, (vector.qx, vector.qy)))
    assert point is not None
    return point[0]


_Point: typing.TypeAlias = tuple[int, int] | None


def _add(case: CurveCase, a: _Point, b: _Point) -> _Point:
    if a is None:
        return b
    if b is None:
        return a
    p = case.p
    (ax, ay), (bx, by) = a, b
    if ax == bx and (ay + by) % p == 0:
        return None
    if a == b:
        slope = (3 * ax * ax - 3) * pow(2 * ay, -1, p) % p
    else:
        slope = (by - ay) * pow(bx - ax, -1, p) % p
    x = (slope * slope - ax - bx) % p
    return x, (slope * (ax - x) - ay) % p


def _mul(case: CurveCase, k: int, point: _Point) -> _Point:
    result: _Point = None
    for bit in bin(k)[2:]:
        result = _add(case, result, result)
        if bit == "1":
            result = _add(case, result, point)
    return result

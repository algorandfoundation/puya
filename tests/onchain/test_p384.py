"""Tests `op.ecdsa_p384_verify`, by simulating a logic sig that calls it on the fnet6 network.

See scripts/future_net/README.md for how to start the network.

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

from puya.compilation_artifacts import CompiledLogicSig
from tests import TEST_CASES_DIR
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case
from tests.utils.lsig_sim import LsigSimResult, simulate_lsig

pytestmark = pytest.mark.avm14

_DATA_DIR = Path(__file__).parent / "data"
_MAX_BUDGET = 300_000


@attrs.frozen
class CurveCase:
    name: str
    curve: ec.EllipticCurve
    hash: hashes.HashAlgorithm
    width: int
    lsig: str
    """name of the logic sig in test_cases/pseudo_ops that verifies its 5 args"""
    wycheproof: str
    """file name of the curve's Wycheproof ECDSA vectors in the data directory"""
    g_window: int
    q_window: int
    """wNAF windows of the binding for u1 and u2"""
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
    wycheproof="wycheproof_ecdsa_secp384r1_sha384_test.json",
    g_window=7,
    q_window=5,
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
        pytest.param(case, vector, id=f"{case.name}-{vector.tc_id}")
        for case in _CURVES
        for vector in _wycheproof(case).runnable
    ]


@functools.cache
def _compile_lsig(name: str) -> bytes:
    result = compile_from_test_case(
        PuyaTestCase(TEST_CASES_DIR / "pseudo_ops"), output_bytecode=True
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
    digest: bytes,
    r: bytes | int,
    s: bytes | int,
    qx: bytes | int,
    qy: bytes | int,
) -> LsigSimResult:
    args = [
        value if isinstance(value, bytes) else case.to_bytes(value) for value in (r, s, qx, qy)
    ]
    return simulate_lsig(client, _compile_lsig(case.lsig), [digest, *args])


def _assert_rejected(result: LsigSimResult) -> None:
    """Asserts the logic sig returned false, rather than failing (which reports an err=...)"""
    assert not result.passed
    assert result.failure_message is not None
    assert result.failure_message.endswith("rejected by logic"), result.failure_message


def _signatures(case: CurveCase, count: int) -> list[tuple[bytes, int, int, int, int]]:
    rng = random.Random(f"{case.name} signatures")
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
def test_p384_valid_random(future_localnet: au.AlgorandClient, case: CurveCase) -> None:
    for digest, r, s, qx, qy in _signatures(case, 8):
        result = _verify(future_localnet, case, digest, r, s, qx, qy)

        assert result.passed, result.failure_message


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_valid_short_scalars(future_localnet: au.AlgorandClient, case: CurveCase) -> None:
    # valid signatures whose u1 and u2 are below 2^(bitlen(n) - 128), so the leading digits are
    # zero and skipped
    rng = random.Random(f"{case.name} short scalars")
    for _ in range(4):
        d = rng.randrange(1, case.n)
        u1 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        u2 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        _assert_valid_for_scalars(future_localnet, case, d, u1, u2)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize(
    ("key", "g_digit", "q_digit"),
    [
        pytest.param(1, 1, 1, id="Q=G, G+Q doubles"),
        pytest.param(-1, 1, 1, id="Q=-G, G+Q is infinity"),
        pytest.param(3, 3, 1, id="Q=3G, 3G+Q doubles"),
        pytest.param(-3, 3, 1, id="Q=-3G, 3G+Q is infinity"),
    ],
)
def test_p384_small_multiple_key(
    future_localnet: au.AlgorandClient, case: CurveCase, key: int, g_digit: int, q_digit: int
) -> None:
    # Q = key * G, and u1 and u2 have their leading digits g_digit and q_digit at the same bit
    # (above digits from values below 2^100), so the accumulator is g_digit * G when the
    # q_digit * Q table point is added to it, and their x coordinates coincide
    d = key % case.n
    top = 2 ** (case.n.bit_length() - 84)
    rng = random.Random(f"{case.name} small multiple {key}")
    for _ in range(2):
        u1 = g_digit * top + rng.randrange(1, 2**100)
        u2 = q_digit * top + rng.randrange(1, 2**100)
        _assert_valid_for_scalars(future_localnet, case, d, u1, u2)
    # and signatures with full-length scalars
    key_pair = ec.derive_private_key(d, case.curve)
    public = key_pair.public_key().public_numbers()
    for _ in range(2):
        digest = rng.randbytes(case.width)
        der = key_pair.sign(digest, ec.ECDSA(Prehashed(case.hash), deterministic_signing=True))
        r, s = decode_dss_signature(der)
        result = _verify(future_localnet, case, digest, r, s, public.x, public.y)

        assert result.passed, result.failure_message


def _assert_valid_for_scalars(
    client: au.AlgorandClient, case: CurveCase, d: int, u1: int, u2: int
) -> None:
    """Verifies a signature by the key d whose verification computes u1 * G + u2 * Q"""
    k = (u1 + u2 * d) % case.n
    r = ec.derive_private_key(k, case.curve).public_key().public_numbers().x % case.n
    s = r * pow(u2, -1, case.n) % case.n
    digest = case.to_bytes(u1 * s % case.n)
    public = ec.derive_private_key(d, case.curve).public_key().public_numbers()
    # (u1 + 1) G + u2 Q = R + G, whose x is not r
    other_digest = case.to_bytes((u1 + 1) * s % case.n)

    result = _verify(client, case, digest, r, s, public.x, public.y)
    other = _verify(client, case, other_digest, r, s, public.x, public.y)

    assert result.passed, result.failure_message
    _assert_rejected(other)


@pytest.mark.parametrize(("case", "vector"), _wycheproof_params())
def test_p384_wycheproof(
    future_localnet: au.AlgorandClient, case: CurveCase, vector: _Vector
) -> None:
    result = _verify(
        future_localnet, case, vector.digest, vector.r, vector.s, vector.qx, vector.qy
    )

    if vector.valid:
        assert result.passed, f"{vector.comment}: {result.failure_message}"
    else:
        _assert_rejected(result)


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
    future_localnet: au.AlgorandClient, case: CurveCase
) -> None:
    # with Q = G and r = s = 1: u1 = n - 1 and u2 = 1, so u1 * G + u2 * Q is the point at infinity
    result = _verify(future_localnet, case, case.to_bytes(case.n - 1), 1, 1, case.gx, case.gy)

    _assert_rejected(result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_r_plus_n_branch(future_localnet: au.AlgorandClient, case: CurveCase) -> None:
    vectors = [
        vector
        for vector in _wycheproof(case).runnable
        if vector.valid and "large x-coordinate" in vector.comment
    ]
    assert vectors, "expected a valid Wycheproof vector where x(R) >= n"

    for vector in vectors:
        assert _x_of_r(case, vector) == vector.r + case.n
        result = _verify(
            future_localnet, case, vector.digest, vector.r, vector.s, vector.qx, vector.qy
        )

        assert result.passed, f"{vector.tc_id}: {result.failure_message}"


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
@pytest.mark.parametrize(
    "change",
    ["r = 0", "s = n", "pubkey = (0, 0)", "pubkey x = p", "pubkey off curve"],
)
def test_p384_domain_rejects(
    future_localnet: au.AlgorandClient, case: CurveCase, change: str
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

    result = _verify(future_localnet, case, digest, r, s, qx, qy)

    _assert_rejected(result)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_short_arg_panics(future_localnet: au.AlgorandClient, case: CurveCase) -> None:
    ((digest, r, s, qx, qy),) = _signatures(case, 1)

    result = _verify(future_localnet, case, digest, case.to_bytes(r)[1:], s, qx, qy)

    assert not result.passed
    assert result.failure_message is not None
    assert "assert" in result.failure_message


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_budget(future_localnet: au.AlgorandClient, case: CurveCase) -> None:
    budgets = []
    for digest, r, s, qx, qy in _signatures(case, 4):
        result = _verify(future_localnet, case, digest, r, s, qx, qy)
        assert result.passed, result.failure_message
        budgets.append(result.budget_consumed)

    print(f"{case.name} verify budget: max {max(budgets)}, all {budgets}")  # noqa: T201
    assert max(budgets) <= _MAX_BUDGET


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_densest_digits_rejected_within_budget(
    future_localnet: au.AlgorandClient, case: CurveCase
) -> None:
    # with s = 1, u1 = digest and u2 = r, so anyone can choose them: a set bit every window bits
    # gives the most wNAF digits, so the most additions, which must still fit the budget and
    # return False rather than fail
    top = case.n.bit_length() - 1
    u1 = sum(1 << bit for bit in range(0, top, case.g_window))
    u2 = sum(1 << bit for bit in range(0, top, case.q_window))
    ((_, _, _, qx, qy),) = _signatures(case, 1)

    result = _verify(future_localnet, case, case.to_bytes(u1), u2, 1, qx, qy)

    print(f"{case.name} densest digits budget: {result.budget_consumed}")  # noqa: T201
    _assert_rejected(result)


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

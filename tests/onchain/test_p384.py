"""Tests `op.ecdsa_p384_verify`, by simulating a logic sig that calls it on the fnet6 network.

See scripts/future_net/README.md for how to start the network.

The implementation is compiled with the program, at the program's optimization level, so the
tests run at every level, except that O0 and O2 only run a sample of the Wycheproof vectors.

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

pytestmark = pytest.mark.avm14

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
    cost_estimate=PseudoOp.ecdsa_p384_verify.value.cost_estimate,
    wycheproof="wycheproof_ecdsa_secp384r1_sha384_test.json",
    g_window=7,
    q_window=5,
    p=2**384 - 2**128 - 2**96 + 2**32 - 1,
    n=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_C7634D81_F4372DDF_581A0DB2_48B0A77A_ECEC196A_CCC52973,
    gx=0xAA87CA22_BE8B0537_8EB1C71E_F320AD74_6E1D3B62_8BA79B98_59F741E0_82542A38_5502F25D_BF55296C_3A545E38_72760AB7,
    gy=0x3617DE4A_96262C6F_5D9E98BF_9292DC29_F8F41DBD_289A147C_E9DA3113_B5F0B8C0_0A60B1CE_1D7E819D_7A431D7C_90EA0E5F,
)
_CURVES = [P384]

_OVER_BUDGET_LEVELS = frozenset({0})
"""
Optimization levels at which verifying full-length u1 and u2 can exceed the 320,000 budget of a
group of 16 transactions: unoptimized, a verification costs about 8% more than at O1 and O2, so
about 320,000 to 330,000 for a valid signature and about 340,000 in the adversarial worst case.
Running out of budget fails the transaction, so the verifier still fails closed. cost_estimate
only bounds the cost at the other levels
"""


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
    # every vector at O1, the default, and every tenth (valid and invalid ones) at O0 and O2
    return [
        pytest.param(
            optimization_level,
            case,
            vector,
            id=f"{case.name}-{vector.tc_id}-O{optimization_level}",
        )
        for optimization_level in (0, 1, 2)
        for case in _CURVES
        for vector in _wycheproof(case).runnable[:: 1 if optimization_level == 1 else 10]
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


def _assert_over_budget(result: LsigSimResult) -> None:
    """Asserts the logic sig ran out of budget, which rejects the transaction (fails closed)"""
    assert not result.passed
    assert result.over_budget, result.failure_message


def _assert_verdict(result: LsigSimResult, *, valid: bool, optimization_level: int) -> None:
    """
    Asserts the logic sig accepted a valid signature, or returned false for an invalid one, for
    full-length scalars: at a level in _OVER_BUDGET_LEVELS it may run out of budget instead
    """
    if optimization_level in _OVER_BUDGET_LEVELS and result.over_budget:
        return
    if valid:
        assert result.passed, result.failure_message
    else:
        _assert_rejected(result)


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

        _assert_verdict(result, valid=True, optimization_level=optimization_level)


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_valid_short_scalars(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    # valid signatures whose u1 and u2 are below 2^(bitlen(n) - 128), so the leading digits are
    # zero and skipped, and which are within budget at every level
    rng = random.Random(f"{case.name} short scalars")
    for _ in range(4):
        d = rng.randrange(1, case.n)
        u1 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        u2 = rng.randrange(1, 2 ** (case.n.bit_length() - 128))
        _assert_valid_for_scalars(future_localnet, case, optimization_level, d, u1, u2)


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
    future_localnet: au.AlgorandClient,
    case: CurveCase,
    key: int,
    g_digit: int,
    q_digit: int,
    optimization_level: int,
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
        _assert_valid_for_scalars(future_localnet, case, optimization_level, d, u1, u2)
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

        _assert_verdict(result, valid=True, optimization_level=optimization_level)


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

    _assert_verdict(result, valid=vector.valid, optimization_level=optimization_level)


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
def test_p384_r_plus_n_branch(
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
    if optimization_level in _OVER_BUDGET_LEVELS:
        # expected over budget: these signatures all exceed it unoptimized, see _OVER_BUDGET_LEVELS
        _assert_over_budget(result)
    else:
        assert result.passed, result.failure_message
        assert result.budget_consumed is not None
        assert 0 < result.budget_consumed <= case.cost_estimate


@pytest.mark.parametrize("case", _CURVES, ids=lambda c: c.name)
def test_p384_adversarial_worst_case_within_budget(
    future_localnet: au.AlgorandClient, case: CurveCase, optimization_level: int
) -> None:
    """
    The costliest verification found, which must stay within cost_estimate and return False
    rather than fail, at the levels cost_estimate covers (unoptimized it runs out of budget, see
    _OVER_BUDGET_LEVELS). Anyone can choose u1 and u2 (for any r, s = r / u2 and digest = u1 * s
    give them), and they set the cost:

    - doublings: one per bit from the highest digit, so a digit at bit `bits` gives bits + 1 (a
      carry digit of +1, with a negative digit below it to keep the scalar below n)
    - additions: one per wNAF digit, so both lanes have the most they can,
      ceil((bits + 1) / window), at least a window apart
    - signs: a positive G digit negates y before its addition, and a digit after a negative
      one adds the carry in the recoding, so u1's digits are positive and u2's negative, the
      costliest of the four sign patterns (the magnitudes don't change the path)
    - shared bits: a bit with digits in both lanes shares the loop overhead, so the lanes are
      offset where the slack below their lowest digits allows
    - r < p - n, so x(R) is compared with both r and r + n

    That leaves the lengths of intermediate values, as byte math costs depend on operand
    lengths, and coincident additions, where the accumulator equals the table point and _madd
    doubles it instead. For P-384 at O1, this path costs at most 317,090 with every byte math
    operand at the longest length seen at its site (the measured budget, plus the cost of those
    longer operands worked out offline), which no input gets near, as the lengths are
    pseudo-random. O2 measures about 100 less than O1.
    Each coincidence adds about 143, and needs the accumulator, fixed by the digits above, to
    equal the table point, a separate condition mod n per coincidence: cost_estimate (318,000)
    leaves room for six.
    """
    bits = case.n.bit_length()
    g_bits, q_bits = _densest_layout(bits, case.g_window, case.q_window)
    g_max = 2 ** (case.g_window - 1) - 1
    q_max = 2 ** (case.q_window - 1) - 1
    g_digits = [1, -g_max] + [g_max] * (len(g_bits) - 2)
    q_digits = [1] + [-q_max] * (len(q_bits) - 1)
    u1 = sum(digit << bit for bit, digit in zip(g_bits, g_digits, strict=True))
    u2 = sum(digit << bit for bit, digit in zip(q_bits, q_digits, strict=True))
    assert 0 < u1 < case.n
    assert 0 < u2 < case.n
    assert _wnaf(u1, case.g_window) == dict(zip(g_bits, g_digits, strict=True))
    assert _wnaf(u2, case.q_window) == dict(zip(q_bits, q_digits, strict=True))
    r = (case.p - case.n) // 3
    s = r * pow(u2, -1, case.n) % case.n
    digest = case.to_bytes(u1 * s % case.n)
    ((_, _, _, qx, qy),) = _signatures(case, 1)

    result = _verify(future_localnet, case, optimization_level, digest, r, s, qx, qy)

    print(  # noqa: T201
        f"{case.name} adversarial worst case budget at O{optimization_level}:"
        f" {result.budget_consumed}"
    )
    if optimization_level in _OVER_BUDGET_LEVELS:
        _assert_over_budget(result)
    else:
        _assert_rejected(result)
        assert result.budget_consumed is not None
        assert 0 < result.budget_consumed <= case.cost_estimate


def _densest_layout(bits: int, g_window: int, q_window: int) -> tuple[list[int], list[int]]:
    """
    The bits, from the top down, of the most wNAF digits each lane can have in bits 0..bits:
    ceil((bits + 1) / window), at least a window apart. u1's start at bit `bits` and u2's one
    bit lower, and where both lanes' next digits would be at the same bit, the lane with the
    most slack left (bits it can still move down) moves its digit down one bit
    """
    windows = (g_window, q_window)
    counts = [-(-(bits + 1) // window) for window in windows]
    lanes: tuple[list[int], list[int]] = ([bits], [bits - 1])
    slack = [bits - (counts[0] - 1) * g_window, bits - 1 - (counts[1] - 1) * q_window]
    following = [bits - g_window, bits - 1 - q_window]
    while len(lanes[0]) < counts[0] or len(lanes[1]) < counts[1]:
        g_open = len(lanes[0]) < counts[0]
        q_open = len(lanes[1]) < counts[1]
        if g_open and q_open and following[0] == following[1] and max(slack) > 0:
            lane = 0 if slack[0] >= slack[1] else 1
            following[lane] -= 1
            slack[lane] -= 1
        lane = 0 if g_open and (not q_open or following[0] >= following[1]) else 1
        lanes[lane].append(following[lane])
        following[lane] -= windows[lane]
    assert min(slack) >= 0
    return lanes


def _wnaf(value: int, window: int) -> dict[int, int]:
    """The width-window NAF of value, as {bit: digit}"""
    digits = {}
    bit = 0
    while value:
        if value & 1:
            digit = value & ((1 << window) - 1)
            if digit >> (window - 1):
                digit -= 1 << window
            digits[bit] = digit
            value -= digit
        value >>= 1
        bit += 1
    return digits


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

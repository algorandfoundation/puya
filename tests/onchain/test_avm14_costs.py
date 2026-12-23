"""Pins the AVM v14 opcode cost model, by running logic sigs on an fnet6 network.

See scripts/future_net/README.md for how to start the network.
"""

import base64

import algokit_utils as au
import pytest
from algokit_transact import get_transaction_id_raw
from cryptography.hazmat.primitives.asymmetric import ec

from tests.utils.lsig_sim import LsigSimResult, simulate_lsig

pytestmark = pytest.mark.avm14

_P384 = 2**384 - 2**128 - 2**96 + 2**32 - 1
# costs depend on operand lengths without leading zeros, so all operands have a non-zero top byte
_P384_BYTES = _P384.to_bytes(48)
_P384_MINUS_2 = (_P384 - 2).to_bytes(48)
_A48 = bytes([0xAB]) * 48
_B48 = bytes([0xCD]) * 48
_A96 = bytes([0xEF]) * 96
_N384 = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_C7634D81_F4372DDF_581A0DB2_48B0A77A_ECEC196A_CCC52973  # noqa: E501
_N384_BYTES = _N384.to_bytes(48)
_N384_MINUS_2 = (_N384 - 2).to_bytes(48)


def _p384_point(scalar: int) -> bytes:
    """scalar * G, as the ec_ opcodes encode a P384 point: 48-byte x then 48-byte y"""
    public = ec.derive_private_key(scalar, ec.SECP384R1()).public_key().public_numbers()
    return public.x.to_bytes(48) + public.y.to_bytes(48)


def _compile(client: au.AlgorandClient, *lines: str) -> bytes:
    # an automatic salt adds an instruction to some programs, which would skew cost measurements
    teal = "\n".join(("#pragma version 14", "#pragma autosalt false", *lines))
    return base64.b64decode(client.client.algod.teal_compile(teal.encode()).result)


def _run(client: au.AlgorandClient, *lines: str) -> LsigSimResult:
    return simulate_lsig(client, _compile(client, *lines), [])


def _op_cost(client: au.AlgorandClient, op: str, *operands: bytes) -> int:
    pushes = [f"pushbytes 0x{operand.hex()}" for operand in operands]
    with_op = _run(client, *pushes, op, "pop", "pushint 1")
    # the baseline does everything except the op, popping each operand instead
    baseline = _run(client, *pushes, *["pop"] * len(operands), "pushint 1")
    assert with_op.passed, with_op.failure_message
    assert baseline.passed, baseline.failure_message
    assert with_op.budget_consumed is not None
    assert with_op.budget_consumed > 0
    assert baseline.budget_consumed is not None
    assert baseline.budget_consumed > 0
    # the baseline has len(operands) pops, the op program only has one
    return with_op.budget_consumed - baseline.budget_consumed + len(operands) - 1


def test_cost_bmul_48(future_localnet: au.AlgorandClient) -> None:
    assert _op_cost(future_localnet, "b*", _A48, _B48) == 20


def test_cost_bmod_96_48(future_localnet: au.AlgorandClient) -> None:
    assert _op_cost(future_localnet, "b%", _A96, _P384_BYTES) == 35


def test_cost_bmodexp_p384_inverse(future_localnet: au.AlgorandClient) -> None:
    cost = _op_cost(future_localnet, "bmodexp", _A48, _P384_MINUS_2, _P384_BYTES)

    assert 6_500 <= cost <= 7_100


def test_cost_bmodexp_p384_order_inverse(future_localnet: au.AlgorandClient) -> None:
    # the inverse of s mod n in ECDSA verification
    cost = _op_cost(future_localnet, "bmodexp", _A48, _N384_MINUS_2, _N384_BYTES)

    assert 6_500 <= cost <= 7_100


@pytest.mark.avm14_ec
def test_cost_ec_multi_scalar_mul_p384_two_points(future_localnet: au.AlgorandClient) -> None:
    # 500 + 15,800 per point, for any scalars
    points = _p384_point(1) + _p384_point(2)
    scalars = _N384_MINUS_2 + _A48

    assert _op_cost(future_localnet, "ec_multi_scalar_mul P384", points, scalars) == 32_100


@pytest.mark.avm14_ec
def test_cost_ec_add_p384(future_localnet: au.AlgorandClient) -> None:
    assert _op_cost(future_localnet, "ec_add P384", _p384_point(1), _p384_point(2)) == 1_000


@pytest.mark.avm14_ec
def test_cost_ec_subgroup_check_p384(future_localnet: au.AlgorandClient) -> None:
    assert _op_cost(future_localnet, "ec_subgroup_check P384", _p384_point(3)) == 50


def test_bmodexp_p384_inverse_is_correct(future_localnet: au.AlgorandClient) -> None:
    result = _run(
        future_localnet,
        f"pushbytes 0x{_A48.hex()}",
        "dup",
        f"pushbytes 0x{_P384_MINUS_2.hex()}",
        f"pushbytes 0x{_P384_BYTES.hex()}",
        "bmodexp",
        "b*",
        f"pushbytes 0x{_P384_BYTES.hex()}",
        "b%",
        "pushbytes 0x01",
        "b==",
    )

    assert result.passed, result.failure_message


def test_args_may_depend_on_transaction_id(future_localnet: au.AlgorandClient) -> None:
    program = _compile(future_localnet, "arg 0", "txn TxID", "==")

    result = simulate_lsig(future_localnet, program, lambda txn: [get_transaction_id_raw(txn)])

    assert result.passed, result.failure_message


def test_budget_is_pooled_across_group(future_localnet: au.AlgorandClient) -> None:
    modexp = (
        f"pushbytes 0x{_A48.hex()}",
        f"pushbytes 0x{_P384_MINUS_2.hex()}",
        f"pushbytes 0x{_P384_BYTES.hex()}",
        "bmodexp",
        "pop",
    )
    # three inversions exceed the 20,000 budget of one transaction, but not that of two
    program = _compile(future_localnet, *modexp * 3, "pushint 1")

    alone = simulate_lsig(future_localnet, program, [], group_size=1)
    pooled = simulate_lsig(future_localnet, program, [], group_size=2)

    assert alone.over_budget, alone.failure_message
    assert pooled.passed, pooled.failure_message
    assert pooled.budget_consumed is not None
    assert pooled.budget_consumed > 20_000

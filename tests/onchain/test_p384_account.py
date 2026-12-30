"""Tests the P-384 account abstraction logic sig in examples/p384_account, on the fnet6 network.

See scripts/future_net/README.md for how to start the network.

The tests run at every optimization level. Unoptimized (O0), a verification can exceed the budget
of a group of 16 (see _OVER_BUDGET_LEVELS in test_p384.py), which also rejects the transaction,
and as each transaction has a new ID, whether it does varies from run to run.
"""

import dataclasses
import functools
import hashlib
from collections.abc import Sequence
from random import randbytes

import algokit_utils as au
import pytest
from algokit_algod_client.models import SimulateRequest, SimulateRequestTransactionGroup
from algokit_transact import (
    LogicSigSignature,
    SignedTransaction,
    Transaction,
    TransactionSigner,
    encode_signed_transaction,
    get_transaction_id_raw,
    group_transactions,
    make_empty_transaction_signer,
)
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature

from puya.awst.pseudo_ops import PseudoOp
from puya.compilation_artifacts import CompiledLogicSig
from tests import EXAMPLES_DIR
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case
from tests.utils.lsig_sim import is_over_budget, simulate_lsig

pytestmark = pytest.mark.avm14

_GROUP_SIZE = 16
"""the logic sig budget is 20,000 per transaction of the group, one verification needs 16"""
_MAX_BUDGET = _GROUP_SIZE * 20_000
_MAX_PROGRAM_SIZE = 16_000
_EXAMPLE_OVERHEAD = 50
"""
Budget used by the example outside of the verification: splitting arg 0 into r and s, hashing
the transaction id and taking 48 bytes of the hash, and pushing the two template variables.
Measured as 32, the difference between this logic sig and one passing its five args straight
to the op, for the same signature
"""
_AMOUNT = au.AlgoAmount.from_algo(1)
_OVER_BUDGET_LEVELS = frozenset({0})
"""optimization levels at which a verification can run out of budget"""
_OPTIMIZED_LEVELS = [1, 2]

_KEY = ec.derive_private_key(int.from_bytes(b"puya p384 account example key"), ec.SECP384R1())
_OTHER_KEY = ec.derive_private_key(int.from_bytes(b"some other key"), ec.SECP384R1())


@functools.cache
def _program(optimization_level: int) -> bytes:
    public = _KEY.public_key().public_numbers()
    result = compile_from_test_case(
        PuyaTestCase(EXAMPLES_DIR / "p384_account"),
        output_bytecode=True,
        optimization_level=optimization_level,
        cli_template_definitions={
            "P384_PUBKEY_X": public.x.to_bytes(48),
            "P384_PUBKEY_Y": public.y.to_bytes(48),
        },
    )
    (lsig,) = result.teal
    assert isinstance(lsig, CompiledLogicSig)
    bytecode = lsig.program.bytecode
    assert bytecode is not None
    return bytecode


def _sign(key: ec.EllipticCurvePrivateKey, txn: Transaction) -> bytes:
    """r || s signature of a transaction, as the logic sig expects it in arg 0"""
    digest = hashlib.sha512(get_transaction_id_raw(txn)).digest()[:48]
    # the digest is already a hash, SHA384 only states that it is 48 bytes long
    r, s = decode_dss_signature(key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA384()))))
    return r.to_bytes(48) + s.to_bytes(48)


def _lsig_signer(program: bytes, key: ec.EllipticCurvePrivateKey) -> TransactionSigner:
    """Signs each transaction with the logic sig, passing it the key's signature of the ID"""

    def signer(txns: Sequence[Transaction], indexes: Sequence[int]) -> list[bytes]:
        return [
            encode_signed_transaction(
                SignedTransaction(
                    txn=txns[index],
                    lsig=LogicSigSignature(logic=program, args=[_sign(key, txns[index])]),
                )
            )
            for index in indexes
        ]

    return signer


def _payment_group(
    client: au.AlgorandClient,
    sender: str,
    receiver: str,
    filler: au.AddressWithSigners,
    sender_signer: TransactionSigner,
) -> au.TransactionComposer:
    """
    A payment from `sender`, followed by 0 ALGO self-payments that `filler` signs as usual. They
    only add to the pooled logic sig budget and size limit, so the logic sig runs once. The first
    of them pays the fees of the group
    """
    group = client.new_group()
    group.add_payment(
        au.PaymentParams(
            sender=sender,
            receiver=receiver,
            amount=_AMOUNT,
            static_fee=au.AlgoAmount.from_micro_algo(0),
            signer=sender_signer,
        )
    )
    for index in range(1, _GROUP_SIZE):
        fee = _GROUP_SIZE * 1_000 if index == 1 else 0
        group.add_payment(
            au.PaymentParams(
                sender=filler.addr,
                receiver=filler.addr,
                amount=au.AlgoAmount.from_micro_algo(0),
                static_fee=au.AlgoAmount.from_micro_algo(fee),
                note=randbytes(8),  # keeps the transactions distinct
                signer=filler.signer,
            )
        )
    return group


def _unsigned_payment_group(
    client: au.AlgorandClient, sender: str, receiver: str, filler: au.AddressWithSigners
) -> Sequence[Transaction]:
    """The transactions of the group, to sign and simulate"""
    group = _payment_group(client, sender, receiver, filler, make_empty_transaction_signer())
    return group.build().transactions


def _simulate_failure(
    client: au.AlgorandClient,
    optimization_level: int,
    signature: bytes,
    txns: Sequence[Transaction],
) -> str | None:
    lsig = LogicSigSignature(logic=_program(optimization_level), args=[signature])
    signed = [
        SignedTransaction(txn=txns[0], lsig=lsig),
        *(SignedTransaction(txn=txn) for txn in txns[1:]),
    ]
    response = client.client.algod.simulate_transactions(
        SimulateRequest(
            txn_groups=[SimulateRequestTransactionGroup(txns=signed)],
            allow_empty_signatures=True,  # of the fillers
        )
    )
    (group,) = response.txn_groups
    return group.failure_message


def _assert_rejected(failure: str | None, optimization_level: int) -> None:
    """
    Asserts the logic sig returned false, or ran out of budget at a level where that can happen
    """
    assert failure is not None
    if optimization_level in _OVER_BUDGET_LEVELS and is_over_budget(failure):
        return
    assert failure.endswith("rejected by logic"), failure


def _assert_accepted(failure: str | None, optimization_level: int) -> None:
    """Asserts the logic sig approved, or ran out of budget at a level where that can happen"""
    if optimization_level in _OVER_BUDGET_LEVELS and is_over_budget(failure):
        return
    assert failure is None, failure


@pytest.fixture
def lsig_account(
    future_localnet: au.AlgorandClient,
    future_dispenser: au.AddressWithSigners,
    optimization_level: int,
) -> str:
    address = au.LogicSigAccount(logic=_program(optimization_level)).addr
    future_localnet.send.payment(
        au.PaymentParams(
            sender=future_dispenser.addr,
            receiver=address,
            amount=au.AlgoAmount.from_algo(2),
            note=randbytes(8),
        )
    )
    return address


# unoptimized, the transaction may run out of budget, which the other tests cover
@pytest.mark.parametrize("optimization_level", _OPTIMIZED_LEVELS)
def test_p384_account_pays(
    future_localnet: au.AlgorandClient,
    future_dispenser: au.AddressWithSigners,
    lsig_account: str,
    optimization_level: int,
) -> None:
    receiver = future_localnet.account.random().addr
    group = _payment_group(
        future_localnet,
        lsig_account,
        receiver,
        future_dispenser,
        _lsig_signer(_program(optimization_level), _KEY),
    )

    group.send()

    assert future_localnet.account.get_information(receiver).amount == _AMOUNT


def test_p384_account_wrong_key_rejected(
    future_localnet: au.AlgorandClient,
    future_dispenser: au.AddressWithSigners,
    lsig_account: str,
    optimization_level: int,
) -> None:
    receiver = future_localnet.account.random().addr
    txns = _unsigned_payment_group(future_localnet, lsig_account, receiver, future_dispenser)
    signature = _sign(_OTHER_KEY, txns[0])

    failure = _simulate_failure(future_localnet, optimization_level, signature, txns)

    _assert_rejected(failure, optimization_level)


def test_p384_account_tampered_txn_rejected(
    future_localnet: au.AlgorandClient,
    future_dispenser: au.AddressWithSigners,
    lsig_account: str,
    optimization_level: int,
) -> None:
    receiver = future_localnet.account.random().addr
    txns = _unsigned_payment_group(future_localnet, lsig_account, receiver, future_dispenser)
    signature = _sign(_KEY, txns[0])
    payment = txns[0].payment
    assert payment is not None
    changed = dataclasses.replace(
        txns[0], payment=dataclasses.replace(payment, amount=payment.amount + 1)
    )
    # the group id commits to the payment, so it has to be assigned again
    tampered = group_transactions(
        [dataclasses.replace(txn, group=None) for txn in (changed, *txns[1:])]
    )

    original_failure = _simulate_failure(future_localnet, optimization_level, signature, txns)
    tampered_failure = _simulate_failure(future_localnet, optimization_level, signature, tampered)

    _assert_accepted(original_failure, optimization_level)
    _assert_rejected(tampered_failure, optimization_level)


def test_p384_account_cost_and_size(
    future_localnet: au.AlgorandClient, optimization_level: int
) -> None:
    program = _program(optimization_level)

    result = simulate_lsig(future_localnet, program, lambda txn: [_sign(_KEY, txn)])

    print(  # noqa: T201
        f"P-384 account at O{optimization_level}, budget: {result.budget_consumed},"
        f" size: {len(program)}"
    )
    assert len(program) <= _MAX_PROGRAM_SIZE
    if optimization_level in _OVER_BUDGET_LEVELS:
        # cost_estimate only bounds the cost when optimized
        _assert_accepted(result.failure_message, optimization_level)
        return
    assert result.passed, result.failure_message
    assert result.budget_consumed is not None
    # it fits in the budget of one transaction group
    assert 0 < result.budget_consumed <= _MAX_BUDGET
    # and costs no more than the verification plus the little the example does around it
    cost_estimate = PseudoOp.ecdsa_p384_verify.value.cost_estimate
    assert result.budget_consumed <= cost_estimate + _EXAMPLE_OVERHEAD


def test_p384_account_small_group_fails(
    future_localnet: au.AlgorandClient, optimization_level: int
) -> None:
    result = simulate_lsig(
        future_localnet,
        _program(optimization_level),
        lambda txn: [_sign(_KEY, txn)],
        group_size=8,
    )

    assert not result.passed
    assert result.failure_message is not None
    assert "budget" in result.failure_message, result.failure_message

"""Simulates logic sigs on the future-consensus network, see scripts/future_net/README.md"""

import os
from collections.abc import Callable, Sequence
from random import randbytes

import algokit_utils as au
import attrs
from algokit_algod_client.models import SimulateRequest, SimulateRequestTransactionGroup
from algokit_transact import (
    LogicSigSignature,
    SignedTransaction,
    Transaction,
    make_empty_transaction_signer,
)

ALGOD_SERVER_ENV = "PUYA_FUTURE_ALGOD_SERVER"
ALGOD_TOKEN_ENV = "PUYA_FUTURE_ALGOD_TOKEN"
DISPENSER_MNEMONIC_ENV = "PUYA_FUTURE_DISPENSER_MNEMONIC"

_LSIG_FUNDING = au.AlgoAmount.from_algo(1)
# far more than any group needs, including surcharges for large programs and args
_GROUP_FEE = au.AlgoAmount.from_algo(1)


@attrs.frozen
class LsigSimResult:
    passed: bool
    budget_consumed: int | None
    """budget used by the logic sig, as simulate reports it, None if it reports none"""
    failure_message: str | None

    @property
    def over_budget(self) -> bool:
        """True if the group failed because the logic sig ran out of budget"""
        return is_over_budget(self.failure_message)


def is_over_budget(failure_message: str | None) -> bool:
    """True if a simulated group's failure message is for a logic sig running out of budget"""
    return failure_message is not None and "dynamic cost budget exceeded" in failure_message


def get_future_dispenser(client: au.AlgorandClient) -> au.AddressWithSigners:
    return client.account.from_mnemonic(mnemonic=os.environ[DISPENSER_MNEMONIC_ENV])


def simulate_lsig(
    client: au.AlgorandClient,
    program: bytes,
    args: Sequence[bytes] | Callable[[Transaction], Sequence[bytes]],
    *,
    group_size: int = 16,
) -> LsigSimResult:
    """
    Simulates a 0 ALGO self-payment signed by the logic sig `program`, as the first transaction
    of a group of `group_size`, the rest being 0 ALGO payments from the dispenser.

    The logic sig budget is pooled across the group. If `args` is callable, it is called with the
    logic sig signed transaction after the group id has been assigned, so its ID is final.
    """
    dispenser = get_future_dispenser(client)
    lsig_address = au.LogicSigAccount(logic=program).addr
    _ensure_funded(client, dispenser, lsig_address)

    txns = _build_group(client, lsig_address, dispenser.addr, group_size)
    lsig_args = args(txns[0]) if callable(args) else args
    lsig = LogicSigSignature(logic=program, args=list(lsig_args) or None)
    signed = [
        SignedTransaction(txn=txns[0], lsig=lsig),
        *(SignedTransaction(txn=txn) for txn in txns[1:]),
    ]
    response = client.client.algod.simulate_transactions(
        SimulateRequest(
            txn_groups=[SimulateRequestTransactionGroup(txns=signed)],
            allow_empty_signatures=True,
        )
    )
    (group,) = response.txn_groups
    return LsigSimResult(
        passed=group.failure_message is None,
        budget_consumed=group.txn_results[0].logic_sig_budget_consumed,
        failure_message=group.failure_message,
    )


def _ensure_funded(
    client: au.AlgorandClient, dispenser: au.AddressWithSigners, address: str
) -> None:
    if client.account.get_information(address).amount.micro_algo >= _LSIG_FUNDING.micro_algo:
        return
    client.send.payment(
        au.PaymentParams(
            sender=dispenser.addr,
            receiver=address,
            amount=_LSIG_FUNDING,
            note=randbytes(8),
        )
    )


def _build_group(
    client: au.AlgorandClient, lsig_address: str, dispenser: str, group_size: int
) -> Sequence[Transaction]:
    # transactions are never signed by the composer, so any signer will do
    signer = make_empty_transaction_signer()
    group = client.new_group()
    for index in range(group_size):
        sender = dispenser if index else lsig_address
        # the first filler pays the fees of the whole group (fee pooling)
        if group_size == 1:
            fee = None
        elif index == 1:
            fee = _GROUP_FEE
        else:
            fee = au.AlgoAmount.from_micro_algo(0)
        group.add_payment(
            au.PaymentParams(
                sender=sender,
                receiver=sender,
                amount=au.AlgoAmount.from_micro_algo(0),
                static_fee=fee,
                note=index.to_bytes(1),  # keeps the filler transactions distinct
                signer=signer,
            )
        )
    return group.build().transactions

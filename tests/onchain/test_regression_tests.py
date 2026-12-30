import random
from collections.abc import Sequence

import algokit_utils as au
import pytest

from tests import AWST_DIR, TEST_CASES_DIR
from tests.test_logic_sig import compile_logic_sig
from tests.utils.deployer import Deployer


def test_regression_194(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "issue_194.py")


def test_box_read_box_len_existence_check(deployer_o: Deployer) -> None:
    # self.box.value.length on a missing box should reject the txn
    create_result = deployer_o.create_bare(
        TEST_CASES_DIR / "regression_tests" / "box_read_box_len_existence_check.py"
    )
    with pytest.raises(au.LogicError, match="check self.box exists"):
        create_result.client.send.call(
            au.AppClientMethodCallParams(method="len_via_value", box_references=[b"k"])
        )


def test_div_identity_fold_uint64(deployer_o: Deployer) -> None:
    # self_div(UInt64(0)) does `0 // 0` which should panic on the AVM.
    # Without the fix, the optimizer folds `x // x` to `1` and the panic is lost.
    with pytest.raises(au.LogicError, match="had error '/ 0'"):
        deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "div_identity_fold_uint64.py")


def test_div_identity_fold_biguint(deployer_o: Deployer) -> None:
    # self_div(BigUInt(0)) does `0 b/ 0` which should panic on the AVM.
    # Without the fix, the optimizer folds `x // x` to `1` and the panic is lost.
    with pytest.raises(au.LogicError, match="had error 'division by zero'"):
        deployer_o.create_bare(
            TEST_CASES_DIR / "regression_tests" / "div_identity_fold_biguint.py"
        )


def test_xor_identity_fold_biguint(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "xor_identity_fold_biguint.py")


def test_getbit_bytes_fold_oob(deployer_o: Deployer) -> None:
    # solves compiler crash when trying to fold OOB getbit acces into Bytes constant.
    with pytest.raises(au.LogicError, match="had error 'getbit index beyond byteslice'"):
        deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "getbit_fold_oob_bytes.py")


def test_getbit_uint64_fold_oob(deployer_o: Deployer) -> None:
    # OOB getbit access in uint64 should panic on the AVM.
    # Without the fix, the optimizer folds this to UInt64(0) and the panic is lost.
    with pytest.raises(au.LogicError, match="had error 'getbit index > 63 with Uint'"):
        deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "getbit_fold_oob_uint64.py")


def test_setbit_uint64_fold_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match="setbit index > 63 with Uint"):
        deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "setbit_fold_oob_uint64.py")


def test_shl_fold_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"shl arg too big, \(64\)"):
        deployer_o.create_bare(
            (TEST_CASES_DIR / "regression_tests" / "shift_fold_oob.py", "ShlFoldOOB")
        )


def test_shr_fold_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"shr arg too big, \(64\)"):
        deployer_o.create_bare(
            (TEST_CASES_DIR / "regression_tests" / "shift_fold_oob.py", "ShrFoldOOB")
        )


def test_replace_fold_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match="replacement end 3 beyond original length: 0"):
        deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "replace_fold_oob.py")


def test_uint64_add_overflow_fold(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"\+ overflowed"):
        deployer_o.create_bare(
            (TEST_CASES_DIR / "regression_tests" / "uint64_overflow_fold.py", "UInt64AddOverflow")
        )


def test_uint64_mul_overflow_fold(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"\* overflowed"):
        deployer_o.create_bare(
            (TEST_CASES_DIR / "regression_tests" / "uint64_overflow_fold.py", "UInt64MulOverflow")
        )


def test_uint64_exp_overflow_fold(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"2\^64 overflow"):
        deployer_o.create_bare(
            (TEST_CASES_DIR / "regression_tests" / "uint64_overflow_fold.py", "UInt64ExpOverflow")
        )


def test_uint64_triple_add_overflow_fold(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"\+ overflowed"):
        deployer_o.create_bare(
            (
                TEST_CASES_DIR / "regression_tests" / "uint64_triple_overflow_fold.py",
                "UInt64TripleAddOverflow",
            )
        )


def test_uint64_triple_mul_overflow_fold(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match=r"\* overflowed"):
        deployer_o.create_bare(
            (
                TEST_CASES_DIR / "regression_tests" / "uint64_triple_overflow_fold.py",
                "UInt64TripleMulOverflow",
            )
        )


@pytest.mark.parametrize(
    "contract_name", ["BigUIntTripleOverflowFold", "BigUIntTripleOverflowFoldAVM14"]
)
def test_biguint_triple_overflow_fold(deployer_o: Deployer, contract_name: str) -> None:
    deployer_o.create_bare(
        (TEST_CASES_DIR / "regression_tests" / "biguint_triple_overflow_fold.py", contract_name)
    )


_EXTRACT_PATH = TEST_CASES_DIR / "regression_tests" / "extract_fold_oob.py"


def test_extract_length_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match="extraction end 5 is beyond length: 1"):
        deployer_o.create_bare((_EXTRACT_PATH, "ExtractLengthOOB"))


def test_extract_start_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match="extraction start 5 is beyond length: 1"):
        deployer_o.create_bare((_EXTRACT_PATH, "ExtractStartOOB"))


def test_substring_end_oob(deployer_o: Deployer) -> None:
    with pytest.raises(au.LogicError, match="substring3: end index beyond end of source"):
        deployer_o.create_bare((_EXTRACT_PATH, "SubstringEndOOB"))


def test_logical_fold_non_bool(deployer_o: Deployer) -> None:
    # && and || with non-boolean constant operands should return 0 or 1 on the AVM.
    # Without the fix, the optimizer folds 5 && 3 to 3 instead of 1.
    deployer_o.create_bare(AWST_DIR / "logical_fold_non_bool")


def test_logical_fold_or_identity(deployer_o: Deployer) -> None:
    # 0 || x and x || 0 should return 0 or 1 on the AVM when x is a non-bool uint64.
    # Without the fix, the optimizer folds these to x unconditionally.
    deployer_o.create_bare(AWST_DIR / "logical_fold_or_identity", args=[5])


_OP_SELECTION_PATH = TEST_CASES_DIR / "regression_tests" / "op_variant_selection.py"


def test_replace_op_selection(deployer_o: Deployer) -> None:
    # index > 255 must select replace3 (uint64 stack) over replace2 (uint8 immediate)
    deployer_o.create_bare((_OP_SELECTION_PATH, "ReplaceOpSelection"))


def test_extract_op_selection(deployer_o: Deployer) -> None:
    # index/length > 255 must select extract3 (uint64 stack args) over extract (uint8 immediates)
    deployer_o.create_bare((_OP_SELECTION_PATH, "ExtractOpSelection"))


def test_substring_op_selection(deployer_o: Deployer) -> None:
    # start/end > 255 must select substring3 (uint64 stack args) over substring (uint8 immediates)
    deployer_o.create_bare((_OP_SELECTION_PATH, "SubstringOpSelection"))


def test_gaid_op_selection(deployer_o: Deployer) -> None:
    # T > 255 must select gaids (uint64 stack arg) over gaid (uint8 immediate).
    # Compile selects the stack variant; at runtime 256 exceeds the group index so it logic-errors.
    with pytest.raises(au.LogicError, match=r"gaids lookup TxnGroup\[256\] but it only has 1"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GaidOpSelection"))


def test_gload_t_op_selection(deployer_o: Deployer) -> None:
    # T > 255, I <= 255: optimizer downgrades gloadss -> gloads at O1+ (I immediate,
    # T on stack) or leaves as gloadss at O0. Runtime fails since T is unreachable.
    with pytest.raises(au.LogicError, match=r"gloadss? lookup TxnGroup\[256\] but it only has 1"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GloadTOpSelection"))


def test_gload_i_op_selection(deployer_o: Deployer) -> None:
    # T <= 255, I > 255: no op variant has T immediate with I on stack, so gloadss
    # must be preserved at all optimization levels. Runtime fails on the scratch
    # slot lookup.
    with pytest.raises(au.LogicError, match=r"gloadss scratch index >= 256"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GloadIOpSelection"))


def test_txn_array_op_selection(deployer_o: Deployer) -> None:
    # I > 255 must select txnas (uint64 stack arg) over txna (uint8 immediate).
    # At runtime 256 exceeds ApplicationArgs length so it logic-errors.
    with pytest.raises(au.LogicError, match=r"invalid ApplicationArgs index 256"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "TxnArrayOpSelection"))


def test_gtxn_op_selection(deployer_o: Deployer) -> None:
    # T > 255 must select gtxns (uint64 stack arg) over gtxn (uint8 immediate).
    # At runtime 256 exceeds the group index so it logic-errors.
    with pytest.raises(au.LogicError, match=r"txn index 256, len\(group\) is 1"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GTxnOpSelection"))


def test_gtxn_array_group_op_selection(deployer_o: Deployer) -> None:
    # T > 255, I <= 255 must select gtxnsa (I immediate, T on stack) at O1+, or leave as
    # gtxnsas at O0. Either way the group index 256 is unreachable at runtime.
    with pytest.raises(au.LogicError, match=r"txn index 256, len\(group\) is 1"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GTxnArrayGroupOpSelection"))


def test_gtxn_array_index_op_selection(deployer_o: Deployer) -> None:
    # T <= 255, I > 255 must select gtxnas (T immediate, I on stack) at O1+, or leave as
    # gtxnsas at O0. Either way ApplicationArgs[256] is beyond the array at runtime.
    with pytest.raises(au.LogicError, match=r"invalid ApplicationArgs index 256"):
        deployer_o.create_bare((_OP_SELECTION_PATH, "GTxnArrayIndexOpSelection"))


def test_router_override_non_noop_oca(deployer_o: Deployer) -> None:
    # The trigger for this bug was an overriden approval program and
    # both noop and non-noop on completion methods present.
    # The update call would fall through into a no-op check
    # and always fail.
    client = deployer_o.create_bare(
        TEST_CASES_DIR / "regression_tests" / "router_override_non_noop_oca.py"
    ).client

    result = client.send.update(au.AppClientMethodCallParams(method="update_application"))
    assert result.confirmation.confirmed_round
    assert result.confirmation.logs == [b"update"]

    # the noop methods should still route correctly alongside the non-noop method
    noop_result = client.send.call(au.AppClientMethodCallParams(method="noop_method"))
    assert noop_result.confirmation.logs == [b"noop"]

    another_noop_result = client.send.call(
        au.AppClientMethodCallParams(method="another_noop_method", args=[42])
    )
    assert another_noop_result.confirmation.logs == [b"another noop" + (42).to_bytes(8)]


def test_branch_to_proto(deployer_o: Deployer) -> None:
    client = deployer_o.create(TEST_CASES_DIR / "regression_tests" / "branch_to_proto.py").client

    deployer_o.localnet.account.ensure_funded(
        account_to_fund=client.app_address,
        dispenser_account=deployer_o.account,
        min_spending_balance=au.AlgoAmount.from_micro_algo(100_000),
    )
    # message can be any size, however for coverage using a size distinct from the other params
    message = b"M" * 64
    proof = b"P" * 80  # vrf_verify proof must be 80 bytes
    pubkey = b"K" * 32  # vrf_verify pubkey must be 32 bytes

    result = client.send.call(
        au.AppClientMethodCallParams(method="verify", args=[message, proof, pubkey])
    )
    abi_return = result.abi_return
    assert isinstance(abi_return, Sequence)
    output, verified = abi_return
    assert verified is False  # inputs are not valid, so verification failure is expected
    assert isinstance(output, bytes)
    assert len(output) == 64  # vrf_verify output is 64 bytes


def test_unobserved_write_stale_read(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "unobserved_write_stale_read.py")


def test_box_bool_array_append_read(deployer_o: Deployer) -> None:
    # appending to a bool array in a box would always add a byte per element,
    # while reads correctly used a bit per element
    client = deployer_o.create(
        TEST_CASES_DIR / "regression_tests" / "box_bool_array_append_read.py"
    ).client
    deployer_o.localnet.account.ensure_funded(
        account_to_fund=client.app_address,
        dispenser_account=deployer_o.account,
        min_spending_balance=au.AlgoAmount.from_algo(1),
    )

    client.send.call(
        au.AppClientMethodCallParams(
            method="box_round_trip",
            max_fee=au.AlgoAmount.from_micro_algo(100_000),
        ),
        au.SendParams(cover_app_call_inner_transaction_fees=True),
    )
    with pytest.raises(au.LogicError, match="index out of bounds"):
        client.send.call(au.AppClientMethodCallParams(method="box_out_of_bounds"))


def test_box_read_forwarding(deployer_o: Deployer) -> None:
    # a value read from a box must not observe later modifications to that box,
    # each case asserts this itself
    client = deployer_o.create(
        TEST_CASES_DIR / "regression_tests" / "box_read_forwarding.py"
    ).client
    deployer_o.localnet.account.ensure_funded(
        account_to_fund=client.app_address,
        dispenser_account=deployer_o.account,
        min_spending_balance=au.AlgoAmount.from_algo(1),
    )
    # pad the group with calls that do nothing, to pool their opcode budget
    group = client.algorand.new_group()
    group.add_app_call_method_call(
        client.params.call(
            au.AppClientMethodCallParams(
                method="run_all", box_references=[b"a", b"b", b"d", b"t", b"n", b"o"]
            )
        )
    )
    for i in range(3):
        group.add_app_call_method_call(
            client.params.call(au.AppClientMethodCallParams(method="pad", note=bytes([i])))
        )
    group.send()


def test_conditional_expression_order(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "conditional_expression_order.py")


def test_bytes_slice_negative_start(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "bytes_slice_negative_start.py")


def test_tuple_slice_end(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "tuple_slice_end.py")


def test_inlined_constant_branch(deployer_o: Deployer) -> None:
    path = TEST_CASES_DIR / "regression_tests" / "inlined_constant_branch.py"
    deployer_o.create_bare((path, "InlinedConstantBranch"))
    deployer_o.create_bare((path, "InlinedConstantBranchLoop"))


def test_return_param_rebind(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "return_param_rebind.py")


def test_scratch_store_order(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "scratch_store_order.py")


def test_itxn_aliasing_fields(deployer_o: Deployer) -> None:
    deployer_o.create_bare(
        TEST_CASES_DIR / "regression_tests" / "itxn_aliasing_fields.py",
        static_fee=au.AlgoAmount.from_micro_algo(2000),
    )


def test_dynamic_array_empty_result(deployer_o: Deployer) -> None:
    deployer_o.create_bare(TEST_CASES_DIR / "regression_tests" / "dynamic_array_empty_result.py")


def test_lsig_unused_arg(
    localnet: au.AlgorandClient, account: au.AddressWithSigners, optimization_level: int
) -> None:
    # a LogicSig is rejected if any of its args is not read, so the unused read must be kept
    bytecode = compile_logic_sig(
        TEST_CASES_DIR / "regression_tests" / "lsig_unused_arg.py",
        optimization_level=optimization_level,
    )
    lsig = au.LogicSigAccount(logic=bytecode, args=[b"a", b"b"])
    localnet.send.payment(
        au.PaymentParams(
            sender=account.addr,
            receiver=lsig.addr,
            amount=au.AlgoAmount.from_algo(1),
            note=random.randbytes(8),
        )
    )
    localnet.account.set_signer(lsig.addr, lsig.signer)
    localnet.send.payment(
        au.PaymentParams(
            sender=lsig.addr,
            receiver=account.addr,
            amount=au.AlgoAmount.from_micro_algo(0),
            note=random.randbytes(8),
        )
    )

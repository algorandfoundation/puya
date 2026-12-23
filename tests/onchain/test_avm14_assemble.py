"""Checks puya's AVM v14 bytecode against the fnet6 assembler, to catch encoding drift.

See scripts/future_net/README.md for how to start the network.
"""

import base64
from pathlib import Path

import algokit_utils as au
import pytest

from puya.compilation_artifacts import CompiledContract, CompiledLogicSig, CompiledProgram
from tests import TEST_CASES_DIR
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case

pytestmark = pytest.mark.avm14

# test cases that use many kinds of ops, none of which pins an AVM version below 14
_TEST_CASES = ["avm_14", "pseudo_ops", "intrinsics", "stubs", "match", "inner_transactions"]


@pytest.mark.parametrize("test_case", _TEST_CASES)
def test_v14_bytecode_matches_fnet6_assembler(
    future_localnet: au.AlgorandClient, tmp_path: Path, test_case: str, optimization_level: int
) -> None:
    result = compile_from_test_case(
        PuyaTestCase(TEST_CASES_DIR / test_case),
        out_dir=tmp_path,
        output_bytecode=True,
        target_avm_version=14,
        optimization_level=optimization_level,
    )
    programs = list[tuple[str, CompiledProgram]]()
    for artifact in result.teal:
        name = artifact.metadata.name
        match artifact:
            case CompiledContract(approval_program=approval, clear_program=clear):
                programs.extend(((f"{name} approval", approval), (f"{name} clear", clear)))
            case CompiledLogicSig(program=program):
                programs.append((name, program))
    assert programs

    for name, program in programs:
        assert program.teal_src.startswith("#pragma version 14\n"), name
        compiled = future_localnet.client.algod.teal_compile(program.teal_src.encode())
        assert base64.b64decode(compiled.result) == program.bytecode, name


@pytest.mark.avm14_ec
def test_network_assembles_p384_ec_add(future_localnet: au.AlgorandClient) -> None:
    # the assembler's type tracking would otherwise reject ec_add on an empty stack
    teal = b"#pragma version 14\n#pragma typetrack false\nec_add P384"
    compiled = future_localnet.client.algod.teal_compile(teal)
    # ec_add is opcode 0xe0, P384 is EcGroup 6
    assert bytes((0xE0, 0x06)) in base64.b64decode(compiled.result)


_EC_P384_SRC = """
from algopy import logicsig, op


@logicsig(avm_version=14)
def ec_p384() -> bool:
    a = op.EllipticCurve.add(op.EC.P384, op.arg(0), op.arg(1))
    b = op.EllipticCurve.scalar_mul(op.EC.P384, a, op.arg(2))
    c = op.EllipticCurve.scalar_mul_multi(op.EC.P384, b, op.arg(2))
    return op.EllipticCurve.subgroup_check(op.EC.P384, c)
"""


@pytest.mark.avm14_ec
def test_p384_ec_bytecode_matches_assembler(
    future_localnet: au.AlgorandClient, tmp_path: Path, optimization_level: int
) -> None:
    test_case_dir = tmp_path / "ec_p384"
    test_case_dir.mkdir()
    (test_case_dir / "contract.py").write_text(_EC_P384_SRC, encoding="utf-8")
    result = compile_from_test_case(
        PuyaTestCase(test_case_dir),
        out_dir=tmp_path / "out",
        output_bytecode=True,
        optimization_level=optimization_level,
    )
    (logic_sig,) = result.teal
    assert isinstance(logic_sig, CompiledLogicSig)
    program = logic_sig.program
    assert program.bytecode is not None

    compiled = future_localnet.client.algod.teal_compile(program.teal_src.encode())
    assert base64.b64decode(compiled.result) == program.bytecode
    # ec_add, ec_scalar_mul, ec_multi_scalar_mul and ec_subgroup_check are 0xe0, 0xe1, 0xe3 and
    # 0xe4, P384 is EcGroup 6
    for op_code in (0xE0, 0xE1, 0xE3, 0xE4):
        assert bytes((op_code, 0x06)) in program.bytecode, hex(op_code)

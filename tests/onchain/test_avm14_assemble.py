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

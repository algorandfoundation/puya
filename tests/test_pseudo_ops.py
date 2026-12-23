import ast
import json
import textwrap
import typing
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import attrs
import pytest

from puya.algo_constants import SUPPORTED_AVM_VERSIONS
from puya.awst import (
    nodes as awst_nodes,
    pseudo_ops,
    wtypes,
)
from puya.awst.function_traverser import FunctionTraverser
from puya.awst.pseudo_ops import PseudoOp, PseudoOpMode
from puya.awst.serialize import awst_from_json, get_converter
from puya.compilation_artifacts import CompiledContract, CompiledLogicSig
from puya.errors import CodeError
from puya.ir._puya_lib import PuyaLibIR
from puya.ir.avm_ops import AVMOp
from puya.ir.validation import pseudo_op_validator
from puya.parse import SourceLocation
from tests import TEST_CASES_DIR, VCS_ROOT
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case

_EMBEDDED_LIB_PATH = VCS_ROOT / "src" / "puya" / "ir" / "_puya_lib.awst.json"
_LOC = SourceLocation(file=None, line=1)


def _embedded_lib_functions() -> Mapping[str, awst_nodes.Subroutine]:
    awst = awst_from_json(_EMBEDDED_LIB_PATH.read_text(encoding="utf8"))
    return {node.id: node for node in awst if isinstance(node, awst_nodes.Subroutine)}


def _bytes_arg() -> awst_nodes.Expression:
    return awst_nodes.BytesConstant(
        value=b"\x01" * 48, encoding=awst_nodes.BytesEncoding.base16, source_location=_LOC
    )


@pytest.mark.parametrize("op", list(PseudoOp), ids=lambda op: op.name)
def test_registry_matches_lib(op: PseudoOp) -> None:
    spec = op.value
    assert spec.name == op.name
    assert spec.implementation in PuyaLibIR.__members__.values()

    lib_func = _embedded_lib_functions()[spec.implementation]

    assert [(arg.name, arg.wtype) for arg in lib_func.args] == list(spec.params)
    assert lib_func.return_type == spec.returns
    # the call site must survive optimisation, as the version and mode gate checks it
    assert lib_func.inline is False


@pytest.mark.parametrize("op", list(PseudoOp), ids=lambda op: op.name)
def test_pseudo_op_name_is_unique(op: PseudoOp) -> None:
    # puyapy registers pseudo-op builders after the native ops' builders, in the same dict, so a
    # pseudo-op with the name of a native op would silently replace it
    # (imported here as importing intrinsic_data before pytypes is circular)
    from puyapy.awst_build import intrinsic_data

    name = op.value.name
    stub_names = _op_stub_names()

    assert name not in intrinsic_data.FUNC_TO_AST_MAPPER
    assert name not in intrinsic_data.NAMESPACE_CLASSES
    assert name not in intrinsic_data.ENUM_CLASSES
    assert name not in AVMOp.__members__
    assert name not in {avm_op.code for avm_op in AVMOp}
    # the generated stub for the pseudo-op is the only stub of that name
    assert stub_names.count(name) == 1


@pytest.mark.parametrize("op", list(PseudoOp), ids=lambda op: op.name)
def test_pseudo_op_implementation_within_min_avm_version(op: PseudoOp) -> None:
    spec = op.value
    intrinsics = _reachable_intrinsics(_embedded_lib_functions(), spec.implementation)

    too_new = {
        call.op_code
        for call in intrinsics
        if _intrinsic_min_avm_version(call) > spec.min_avm_version
    }

    assert intrinsics
    assert too_new == set()


def test_pseudo_op_call_arity() -> None:
    with pytest.raises(CodeError, match="expected 5 arguments"):
        awst_nodes.PseudoOpCall(
            op=PseudoOp.ecdsa_p384_verify,
            stack_args=[_bytes_arg() for _ in range(4)],
            source_location=_LOC,
        )


def test_pseudo_op_call_arg_types() -> None:
    uint64_arg = awst_nodes.UInt64Constant(value=1, source_location=_LOC)
    with pytest.raises(CodeError, match="invalid argument type"):
        awst_nodes.PseudoOpCall(
            op=PseudoOp.ecdsa_p384_verify,
            stack_args=[*(_bytes_arg() for _ in range(4)), uint64_arg],
            source_location=_LOC,
        )


def test_pseudo_op_call_wtype() -> None:
    call = awst_nodes.PseudoOpCall(
        op=PseudoOp.ecdsa_p384_verify,
        stack_args=[_bytes_arg() for _ in range(5)],
        source_location=_LOC,
    )
    assert call.wtype == wtypes.bool_wtype


def test_pseudo_op_awst_json_roundtrip() -> None:
    call = awst_nodes.PseudoOpCall(
        op=PseudoOp.ecdsa_p384_verify,
        stack_args=[_bytes_arg() for _ in range(5)],
        source_location=_LOC,
    )
    converter = get_converter()

    json_text = converter.dumps(call, awst_nodes.Expression)

    assert json.loads(json_text)["op"] == "ecdsa_p384_verify"
    restored = converter.loads(json_text, awst_nodes.Expression)  # type: ignore[type-abstract]
    assert restored == call


def test_pseudo_op_lowered_to_callsub() -> None:
    result = compile_from_test_case(PuyaTestCase(TEST_CASES_DIR / "pseudo_ops"))

    teal_sources = list[str]()
    for artifact in result.teal:
        match artifact:
            case CompiledContract(approval_program=approval):
                teal_sources.append(approval.teal_src)
            case CompiledLogicSig(program=program):
                teal_sources.append(program.teal_src)
    assert teal_sources
    for teal_src in teal_sources:
        assert "callsub ecdsa_p384_verify" in teal_src


_SHARED_CALL_LINE = "    return op.ecdsa_p384_verify(digest, r, s, pubkey_x, pubkey_y)"
_SHARED_SUBROUTINE_SRC = f"""
from algopy import Bytes, Contract, Txn, op, subroutine


@subroutine
def verify(digest: Bytes, r: Bytes, s: Bytes, pubkey_x: Bytes, pubkey_y: Bytes) -> bool:
{_SHARED_CALL_LINE}


@subroutine
def verify_app_args() -> bool:
    return verify(
        Txn.application_args(0),
        Txn.application_args(1),
        Txn.application_args(2),
        Txn.application_args(3),
        Txn.application_args(4),
    )


class VerifierV13(Contract, avm_version=13):
    def approval_program(self) -> bool:
        return verify_app_args()

    def clear_state_program(self) -> bool:
        return True


class VerifierV14(Contract, avm_version=14):
    def approval_program(self) -> bool:
        return verify_app_args()

    def clear_state_program(self) -> bool:
        return True
"""


def test_pseudo_op_version_gate_o2(tmp_path: Path) -> None:
    test_case_dir = tmp_path / "pseudo_op_version_gate"
    test_case_dir.mkdir()
    contract_path = test_case_dir / "contract.py"
    source = textwrap.dedent(_SHARED_SUBROUTINE_SRC)
    contract_path.write_text(source, encoding="utf-8")
    call_line = source.splitlines().index(_SHARED_CALL_LINE) + 1

    with pytest.raises(ExceptionGroup) as exc_info:
        compile_from_test_case(PuyaTestCase(test_case_dir), optimization_level=2)

    errors = exc_info.value.exceptions
    assert [str(e) for e in errors] == [
        "Pseudo-op 'ecdsa_p384_verify' requires a min AVM version of 14"
        " but the target AVM version is 13"
    ]
    (error,) = errors
    assert isinstance(error, CodeError)
    assert error.location is not None
    assert error.location.file == contract_path
    assert error.location.line == call_line


_LSIG_SRC = """
from algopy import logicsig, op


@logicsig(avm_version=14)
def verifier() -> bool:
    return op.ecdsa_p384_verify(op.arg(0), op.arg(1), op.arg(2), op.arg(3), op.arg(4))
"""


def test_pseudo_op_mode_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app_only_spec = attrs.evolve(PseudoOp.ecdsa_p384_verify.value, modes=PseudoOpMode.app)

    def app_only_pseudo_op(func_id: str) -> object:
        pseudo_op = pseudo_ops.pseudo_op_for_implementation(func_id)
        return None if pseudo_op is None else SimpleNamespace(value=app_only_spec)

    monkeypatch.setattr(pseudo_op_validator, "pseudo_op_for_implementation", app_only_pseudo_op)
    test_case_dir = tmp_path / "pseudo_op_mode_gate"
    test_case_dir.mkdir()
    (test_case_dir / "contract.py").write_text(_LSIG_SRC, encoding="utf-8")

    with pytest.raises(ExceptionGroup) as exc_info:
        compile_from_test_case(PuyaTestCase(test_case_dir))

    assert [str(e) for e in exc_info.value.exceptions] == [
        "Pseudo-op 'ecdsa_p384_verify' is only allowed in smart contracts"
    ]


def test_non_pseudo_op_lib_functions_need_no_newer_avm() -> None:
    lib_funcs = _embedded_lib_functions()
    pseudo_op_impls = {op.value.implementation for op in PseudoOp}
    min_supported = min(SUPPORTED_AVM_VERSIONS)

    too_new = dict[str, set[str]]()
    seen_any_intrinsic = False
    for func_id in PuyaLibIR:
        if func_id in pseudo_op_impls:
            continue
        for call in _reachable_intrinsics(lib_funcs, func_id):
            seen_any_intrinsic = True
            if _intrinsic_min_avm_version(call) > min_supported:
                too_new.setdefault(func_id, set()).add(call.op_code)

    assert seen_any_intrinsic
    assert too_new == {}


def test_lib_functions_use_no_capped_ops() -> None:
    # MaxAvmVersionValidator also checks library code, so a capped op in it would fail every
    # program that targets a later AVM version and calls the function
    lib_funcs = _embedded_lib_functions()
    max_supported = max(SUPPORTED_AVM_VERSIONS)

    capped = {
        call.op_code
        for func_id in PuyaLibIR
        for call in _reachable_intrinsics(lib_funcs, func_id)
        if (AVMOp(call.op_code).max_avm_version or max_supported) < max_supported
    }

    assert capped == set()


def _op_stub_names() -> list[str]:
    """Names defined at the top level of the algopy.op stub, with repeats"""
    stub_path = VCS_ROOT / "stubs" / "algopy-stubs" / "op.pyi"
    names = list[str]()
    for node in ast.parse(stub_path.read_text(encoding="utf8")).body:
        match node:
            case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
                names.append(name)
            case ast.AnnAssign(target=ast.Name(id=name)):
                names.append(name)
            case ast.Assign(targets=targets):
                names.extend(target.id for target in targets if isinstance(target, ast.Name))
    return names


def _intrinsic_min_avm_version(call: awst_nodes.IntrinsicCall) -> int:
    return AVMOp(call.op_code).get_variant(call.immediates).min_avm_version


def _reachable_intrinsics(
    lib_funcs: Mapping[str, awst_nodes.Subroutine], entry_id: str
) -> list[awst_nodes.IntrinsicCall]:
    collector = _LibCallCollector()
    pending = [entry_id]
    visited = set[str]()
    while pending:
        func_id = pending.pop()
        if func_id in visited:
            continue
        visited.add(func_id)
        lib_funcs[func_id].body.accept(collector)
        pending.extend(collector.callees)
        collector.callees.clear()
    return collector.intrinsics


class _LibCallCollector(FunctionTraverser):
    def __init__(self) -> None:
        self.intrinsics = list[awst_nodes.IntrinsicCall]()
        self.callees = list[str]()

    @typing.override
    def visit_intrinsic_call(self, call: awst_nodes.IntrinsicCall) -> None:
        super().visit_intrinsic_call(call)
        self.intrinsics.append(call)

    @typing.override
    def visit_subroutine_call_expression(self, expr: awst_nodes.SubroutineCallExpression) -> None:
        super().visit_subroutine_call_expression(expr)
        assert isinstance(expr.target, awst_nodes.SubroutineID)
        self.callees.append(expr.target.target)

    @typing.override
    def visit_puya_lib_call(self, call: awst_nodes.PuyaLibCall) -> None:
        super().visit_puya_lib_call(call)
        self.callees.append(call.func.value.id)

    @typing.override
    def visit_pseudo_op_call(self, call: awst_nodes.PseudoOpCall) -> None:
        super().visit_pseudo_op_call(call)
        self.callees.append(call.op.value.implementation)

import json
from pathlib import Path

import pytest

from puya.compilation_artifacts import CompiledLogicSig
from puya.errors import CodeError
from tests import TEST_CASES_DIR, VCS_ROOT
from tests.utils import PuyaTestCase
from tests.utils.compile import compile_from_test_case

_AVM_14_CONTRACT = TEST_CASES_DIR / "avm_14" / "contract.py"


def _copy_test_case(tmp_path: Path, source: str) -> PuyaTestCase:
    test_case_dir = tmp_path / "avm_14"
    test_case_dir.mkdir()
    (test_case_dir / "contract.py").write_text(source, encoding="utf-8")
    return PuyaTestCase(test_case_dir)


def test_bmodexp_compiles_v14(tmp_path: Path) -> None:
    test_case = _copy_test_case(tmp_path, _AVM_14_CONTRACT.read_text(encoding="utf-8"))

    result = compile_from_test_case(test_case)

    (logic_sig,) = result.teal
    assert isinstance(logic_sig, CompiledLogicSig)
    assert "bmodexp" in logic_sig.program.teal_src.split()


def test_bmodexp_rejected_v13(tmp_path: Path) -> None:
    source = _AVM_14_CONTRACT.read_text(encoding="utf-8")
    assert "avm_version=14" in source
    test_case = _copy_test_case(tmp_path, source.replace("avm_version=14", "avm_version=13"))

    with pytest.raises(ExceptionGroup) as exc_info:
        compile_from_test_case(test_case)

    assert [str(e) for e in exc_info.value.exceptions] == [
        "Opcode 'bmodexp' requires a min AVM version of 14 but the target AVM version is 13"
    ]


_FALCON_CALL_LINE = "    return op.falcon_verify(op.arg(0), op.arg(1), op.arg(2))"
_FALCON_SRC = f"""
from algopy import logicsig, op


@logicsig(avm_version=AVM_VERSION)
def falcon() -> bool:
{_FALCON_CALL_LINE}
"""


def test_falcon_verify_compiles_v13(tmp_path: Path) -> None:
    test_case = _copy_test_case(tmp_path, _FALCON_SRC.replace("AVM_VERSION", "13"))

    result = compile_from_test_case(test_case)

    (logic_sig,) = result.teal
    assert isinstance(logic_sig, CompiledLogicSig)
    assert "falcon_verify" in logic_sig.program.teal_src.split()


def test_falcon_verify_rejected_v14(tmp_path: Path) -> None:
    # falcon_verify takes an immediate from AVM 14, which the compiler doesn't model yet
    source = _FALCON_SRC.replace("AVM_VERSION", "14")
    test_case = _copy_test_case(tmp_path, source)

    with pytest.raises(ExceptionGroup) as exc_info:
        compile_from_test_case(test_case)

    errors = exc_info.value.exceptions
    assert [str(e) for e in errors] == [
        "Opcode 'falcon_verify' is only supported up to AVM version 13"
        " but the target AVM version is 14"
    ]
    (error,) = errors
    assert isinstance(error, CodeError)
    assert error.location is not None
    assert error.location.file == test_case.test_case / "contract.py"
    assert error.location.line == source.splitlines().index(_FALCON_CALL_LINE) + 1


def test_bmodexp_doc_matches_v14_langspec() -> None:
    reference_path = VCS_ROOT / "tests" / "data" / "langspec_v14_bmodexp.json"
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    lang_spec = json.loads((VCS_ROOT / "langspec.puya.json").read_text(encoding="utf-8"))
    bmodexp = lang_spec["ops"]["bmodexp"]

    assert "\n".join(bmodexp["doc"]) == reference["Doc"]
    assert bmodexp["cost"]["doc"] == reference["DocCost"]

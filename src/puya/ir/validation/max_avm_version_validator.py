import typing

from puya import log
from puya.ir.models import Intrinsic
from puya.ir.validation._base import DestructuredIRValidator

logger = log.get_logger(__name__)


class MaxAvmVersionValidator(DestructuredIRValidator):
    """
    Reports ops that changed in a later AVM version than the compiler models, when targeting
    that version, which would otherwise be assembled with their old encoding
    """

    # unlike MinAvmVersionValidator this also checks embedded library code, as compiling a capped
    # op past its max version is a miscompile wherever it is
    @typing.override
    def visit_intrinsic_op(self, intrinsic: Intrinsic) -> None:
        max_avm_version = intrinsic.op.max_avm_version
        program_avm_version = self.active_program.avm_version
        if max_avm_version is not None and program_avm_version > max_avm_version:
            logger.error(
                f"Opcode {intrinsic.op.value!r} is only supported up to AVM version"
                f" {max_avm_version} but the target AVM version is {program_avm_version}",
                location=intrinsic.source_location,
            )

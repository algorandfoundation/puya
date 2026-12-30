import typing

from puya import log
from puya.ir.models import Intrinsic
from puya.ir.validation._base import DestructuredIRValidator

logger = log.get_logger(__name__)

_PUYA_LIB_PREFIX = "_puya_lib."


class MinAvmVersionValidator(DestructuredIRValidator):
    @typing.override
    def visit_intrinsic_op(self, intrinsic: Intrinsic) -> None:
        # embedded library code is gated at the user's call site instead (see PseudoOpValidator),
        # library functions that are not pseudo-ops only use ops from the min supported version
        if self.active_subroutine.id.startswith(_PUYA_LIB_PREFIX):
            return
        program_avm_version = self.active_program.avm_version
        op_avm_version = intrinsic.op_variant.min_avm_version
        if op_avm_version > program_avm_version:
            op_desc = intrinsic.op.value
            # if variant min version differs from op min version, then include variant enum
            if op_avm_version != intrinsic.op.min_avm_version:
                op_desc += f" {intrinsic.op_variant.enum}"
            logger.error(
                f"Opcode {op_desc!r} requires a min AVM version of "
                f"{op_avm_version} but the target AVM version is"
                f" {program_avm_version}",
                location=intrinsic.source_location,
            )

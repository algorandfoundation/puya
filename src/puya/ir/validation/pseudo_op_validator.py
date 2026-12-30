import typing

from puya import log
from puya.awst.pseudo_ops import PseudoOpMode, pseudo_op_for_implementation
from puya.ir.avm_ops_models import RunMode
from puya.ir.models import InvokeSubroutine
from puya.ir.validation._base import DestructuredIRValidator

logger = log.get_logger(__name__)

_RUN_MODE_TO_PSEUDO_OP_MODE: typing.Final = {
    RunMode.app: PseudoOpMode.app,
    RunMode.lsig: PseudoOpMode.lsig,
}
_MODE_DESCRIPTIONS: typing.Final = {
    PseudoOpMode.app: "smart contracts",
    PseudoOpMode.lsig: "logic signatures",
}


class PseudoOpValidator(DestructuredIRValidator):
    """Checks that each pseudo-op call is allowed by the target AVM version and program kind"""

    @typing.override
    def visit_invoke_subroutine(self, callsub: InvokeSubroutine) -> None:
        super().visit_invoke_subroutine(callsub)
        pseudo_op = pseudo_op_for_implementation(callsub.target.id)
        if pseudo_op is None:
            return
        spec = pseudo_op.value
        program_avm_version = self.active_program.avm_version
        if spec.min_avm_version > program_avm_version:
            logger.error(
                f"Pseudo-op {spec.name!r} requires a min AVM version of"
                f" {spec.min_avm_version} but the target AVM version is {program_avm_version}",
                location=callsub.source_location,
            )
        if _RUN_MODE_TO_PSEUDO_OP_MODE[self.current_run_mode] not in spec.modes:
            allowed = " and ".join(
                description
                for mode, description in _MODE_DESCRIPTIONS.items()
                if mode in spec.modes
            )
            logger.error(
                f"Pseudo-op {spec.name!r} is only allowed in {allowed}",
                location=callsub.source_location,
            )

import abc
import typing

from puya.context import CompileContext
from puya.ir.avm_ops_models import RunMode
from puya.ir.models import Contract, LogicSignature, ModuleArtifact, Program, Subroutine
from puya.ir.visitor import IRTraverser


class DestructuredIRValidator(IRTraverser, abc.ABC):
    def __init__(
        self,
        context: CompileContext,
        program: Program,
        run_mode: typing.Literal[RunMode.app, RunMode.lsig],
    ):
        self.context = context
        self.current_run_mode = run_mode
        self.active_program = program
        self.active_subroutine = program.main

    @classmethod
    def validate(cls, context: CompileContext, artifact: ModuleArtifact) -> None:
        match artifact:
            case LogicSignature() as l_sig:
                cls.validate_logic_sig(context, l_sig)
            case Contract() as contract:
                cls.validate_contract(context, contract)
            case _:
                typing.assert_never(artifact)

    @classmethod
    def validate_logic_sig(cls, context: CompileContext, logic_sig: LogicSignature) -> None:
        cls._validate_program(context, logic_sig.program, RunMode.lsig)

    @classmethod
    def validate_contract(cls, context: CompileContext, contract: Contract) -> None:
        for program in contract.all_programs():
            cls._validate_program(context, program, RunMode.app)

    @classmethod
    def _validate_program(
        cls,
        context: CompileContext,
        program: Program,
        run_mode: typing.Literal[RunMode.app, RunMode.lsig],
    ) -> None:
        validator = cls(context, program, run_mode)
        for sub in program.all_subroutines:
            validator.visit_subroutine(sub)

    def visit_subroutine(self, sub: Subroutine) -> None:
        self.active_subroutine = sub
        self.visit_all_blocks(sub.body)

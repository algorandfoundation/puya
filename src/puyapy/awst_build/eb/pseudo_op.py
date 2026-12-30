import typing
from collections.abc import Mapping, Sequence

from puya.awst import wtypes
from puya.awst.nodes import Expression, PseudoOpCall
from puya.awst.pseudo_ops import PseudoOp
from puya.errors import InternalError
from puya.parse import SourceLocation
from puyapy import models
from puyapy.awst_build import pytypes
from puyapy.awst_build.eb import _expect as expect
from puyapy.awst_build.eb._base import FunctionBuilder
from puyapy.awst_build.eb._utils import dummy_value
from puyapy.awst_build.eb.factories import builder_for_instance
from puyapy.awst_build.eb.interface import InstanceBuilder, NodeBuilder

# accepted Python types for each pseudo-op parameter type, the first is the canonical type
_PARAM_PYTYPES: typing.Final[Mapping[wtypes.WType, Sequence[pytypes.PyType]]] = {
    wtypes.bytes_wtype: (pytypes.BytesType, pytypes.BytesBackedType),
    wtypes.uint64_wtype: (pytypes.UInt64Type,),
    wtypes.biguint_wtype: (pytypes.BigUIntType,),
    wtypes.bool_wtype: (pytypes.BoolType,),
}
_RESULT_PYTYPES: typing.Final[Mapping[wtypes.WType, pytypes.RuntimeType]] = {
    wtypes.bytes_wtype: pytypes.BytesType,
    wtypes.uint64_wtype: pytypes.UInt64Type,
    wtypes.biguint_wtype: pytypes.BigUIntType,
    wtypes.bool_wtype: pytypes.BoolType,
}


def pseudo_op_param_pytypes(wtype: wtypes.WType) -> Sequence[pytypes.PyType]:
    try:
        return _PARAM_PYTYPES[wtype]
    except KeyError:
        raise InternalError(f"unsupported pseudo-op parameter type: {wtype}") from None


def pseudo_op_result_pytype(wtype: wtypes.WType) -> pytypes.RuntimeType:
    try:
        return _RESULT_PYTYPES[wtype]
    except KeyError:
        raise InternalError(f"unsupported pseudo-op result type: {wtype}") from None


class PseudoOpFunctionBuilder(FunctionBuilder):
    def __init__(self, op: PseudoOp, location: SourceLocation) -> None:
        super().__init__(location)
        self._op = op

    @typing.override
    def call(
        self,
        args: Sequence[NodeBuilder],
        arg_kinds: list[models.ArgKind],
        arg_names: list[str | None],
        location: SourceLocation,
    ) -> InstanceBuilder:
        spec = self._op.value
        result_pytype = pseudo_op_result_pytype(spec.returns)
        if not expect.exactly_n_args(args, location, len(spec.params)):
            return dummy_value(result_pytype, location)
        stack_args = [
            _convert_arg(arg, param_wtype)
            for arg, (_, param_wtype) in zip(args, spec.params, strict=True)
        ]
        expr = PseudoOpCall(op=self._op, stack_args=stack_args, source_location=location)
        return builder_for_instance(result_pytype, expr)


def _convert_arg(arg: NodeBuilder, param_wtype: wtypes.WType) -> Expression:
    builder = expect.argument_of_type_else_dummy(
        arg, *pseudo_op_param_pytypes(param_wtype), resolve_literal=True
    )
    if param_wtype == wtypes.bytes_wtype:
        # bytes backed values (and sized bytes) are passed as their unsized bytes value
        return builder.to_bytes(builder.source_location)
    return builder.resolve()

import puya.ir.models as ir
from puya.awst import nodes as awst_nodes
from puya.errors import InternalError
from puya.ir._puya_lib import PuyaLibIR
from puya.ir.builder.callsub import call_puya_lib
from puya.ir.context import IRFunctionBuildContext


def visit_pseudo_op_call(
    context: IRFunctionBuildContext, call: awst_nodes.PseudoOpCall
) -> ir.ValueProvider:
    spec = call.op.value
    try:
        implementation = PuyaLibIR(spec.implementation)
    except ValueError:
        raise InternalError(
            f"pseudo-op {spec.name!r} implementation {spec.implementation!r}"
            " is not a puya_lib function",
            call.source_location,
        ) from None
    # the call must survive optimisation, as PseudoOpValidator gates the program on it
    if context.resolve_embedded_func(implementation).inline is not False:
        raise InternalError(
            f"pseudo-op {spec.name!r} implementation must be declared with"
            " @subroutine(inline=False)",
            call.source_location,
        )
    args = [awst_nodes.CallArg(name=None, value=arg) for arg in call.stack_args]
    result = call_puya_lib(context, implementation, args, call.source_location)
    if result is None:
        raise InternalError(
            f"pseudo-op {spec.name!r} implementation did not return a value",
            call.source_location,
        )
    return result

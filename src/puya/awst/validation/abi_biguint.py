import typing

from puya import log
from puya.awst import (
    nodes as awst_nodes,
    wtypes,
)
from puya.awst.awst_traverser import AWSTTraverser

logger = log.get_logger(__name__)


class AbiBigUIntValidator(AWSTTraverser):
    """
    Warns when an ABI method implicitly encodes a biguint parameter or return value as uint512.
    """

    @classmethod
    def validate(cls, module: awst_nodes.AWST) -> None:
        for module_statement in module:
            validator = cls()
            module_statement.accept(validator)

    @typing.override
    def visit_contract_method(self, statement: awst_nodes.ContractMethod) -> None:
        if isinstance(statement.arc4_method_config, awst_nodes.ARC4ABIMethodConfig):
            for arg in statement.args:
                if _contains_biguint(arg.wtype):
                    logger.warning(
                        f"biguint values in parameter {arg.name!r} are restricted to 512 bits"
                        " by uint512 encoding",
                        location=arg.source_location,
                    )
            if _contains_biguint(statement.return_type):
                logger.warning(
                    "biguint values in the return value are restricted to 512 bits"
                    " by uint512 encoding",
                    location=statement.source_location,
                )
        super().visit_contract_method(statement)


def _contains_biguint(wtype: wtypes.WType) -> bool:
    match wtype:
        case wtypes.biguint_wtype:
            return True
        case wtypes.WTuple(types=types) | wtypes.ARC4Tuple(types=types):
            return any(map(_contains_biguint, types))
        case wtypes.ReferenceArray(element_type=element) | wtypes.ARC4Array(element_type=element):
            return _contains_biguint(element)
        case wtypes.ARC4Struct(fields=fields):
            return any(_contains_biguint(field.wtype) for field in fields)
        case _:
            return False

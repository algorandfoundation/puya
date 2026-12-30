import typing

from puya import log
from puya.awst import (
    nodes as awst_nodes,
    wtypes,
)
from puya.awst.awst_traverser import AWSTTraverser

logger = log.get_logger(__name__)

_AVM_UINT512_RESTRICTED_VERSION = 14


class AbiBigUIntValidator(AWSTTraverser):
    """
    Warns when an ABI method implicitly encodes a biguint parameter or return value as uint512.
    Only relevant from AVM 14, before that biguint math is already limited to 512 bits.
    """

    def __init__(self, default_avm_version: int) -> None:
        self._default_avm_version = default_avm_version
        self._seen = set[tuple[str, str]]()

    @classmethod
    def validate(cls, module: awst_nodes.AWST, default_avm_version: int) -> None:
        validator = cls(default_avm_version)
        for module_statement in module:
            module_statement.accept(validator)

    @typing.override
    def visit_contract(self, statement: awst_nodes.Contract) -> None:
        avm_version = statement.avm_version or self._default_avm_version
        if avm_version >= _AVM_UINT512_RESTRICTED_VERSION:
            super().visit_contract(statement)

    @typing.override
    def visit_contract_method(self, statement: awst_nodes.ContractMethod) -> None:
        # visit_contract walks all_methods, so an inherited method is visited once per contract
        # that has it; check each definition only once.
        # Filtering to methods defined on the visited contract instead would miss methods
        # defined on a base that is skipped for its AVM version (e.g. an abstract base
        # without avm_version falls back to the default) but inherited by a v14+ contract.
        key = (statement.cref, statement.member_name)
        if key in self._seen:
            return
        self._seen.add(key)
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

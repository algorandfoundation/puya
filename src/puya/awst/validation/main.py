from puya.awst import nodes as awst_nodes
from puya.awst.validation.abi_biguint import AbiBigUIntValidator
from puya.awst.validation.abi_method_name import AbiMethodNameValidator
from puya.awst.validation.arc4_create_actions import ARC4CreateActionsValidator
from puya.awst.validation.autosalt import AutosaltValidator
from puya.awst.validation.base_invoker import BaseInvokerValidator
from puya.awst.validation.immutable import ImmutableValidator
from puya.awst.validation.inner_transactions import (
    InnerTransactionsValidator,
    InnerTransactionUsedInALoopValidator,
    StaleInnerTransactionsValidator,
)
from puya.awst.validation.labels import LabelsValidator
from puya.awst.validation.logged_errors import LoggedErrorsValidator
from puya.awst.validation.storage import StorageTypesValidator


def validate_awst(module: awst_nodes.AWST, default_avm_version: int) -> None:
    InnerTransactionsValidator.validate(module)
    InnerTransactionUsedInALoopValidator.validate(module)
    StaleInnerTransactionsValidator.validate(module)
    BaseInvokerValidator.validate(module)
    StorageTypesValidator.validate(module)
    LabelsValidator.validate(module)
    ImmutableValidator.validate(module)
    AbiMethodNameValidator.validate(module)
    AbiBigUIntValidator.validate(module, default_avm_version)
    ARC4CreateActionsValidator.validate(module)
    LoggedErrorsValidator.validate(module)
    AutosaltValidator.validate(module)

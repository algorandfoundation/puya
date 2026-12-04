from algopy import Bytes, Contract, OnCompleteAction, Txn, op


class ItxnAliasingFields(Contract):
    def approval_program(self) -> bool:
        # non-constant values to avoid const prop and have both values in stack
        # triggering the `swap; itxn_field A; itxn_field A';` pattern
        # aliasing fields should keep their order
        txn_type, type_enum = op.bzero(Txn.num_app_args) + b"pay", Txn.num_app_args + 6
        op.ITxnCreate.begin()
        op.ITxnCreate.set_type(txn_type)
        op.ITxnCreate.set_type_enum(type_enum)
        op.ITxnCreate.set_approval_program(Bytes.from_hex("0a810143"))
        op.ITxnCreate.set_clear_state_program(Bytes.from_hex("0a8101"))
        op.ITxnCreate.set_on_completion(OnCompleteAction.DeleteApplication)
        op.ITxnCreate.set_fee(0)
        op.ITxnCreate.submit()
        return True

    def clear_state_program(self) -> bool:
        return True

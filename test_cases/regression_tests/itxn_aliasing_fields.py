from algopy import Bytes, Contract, OnCompleteAction, TransactionType, Txn, op


class ItxnAliasingFields(Contract):
    def approval_program(self) -> bool:
        # non-constant values to avoid const prop and have both values in stack
        # triggering the `swap; itxn_field A; itxn_field A';` pattern
        # aliasing fields should keep their order
        n = Txn.application_id.id
        op.ITxnCreate.begin()
        txn_type, type_enum = op.bzero(n) + b"pay", n + 6
        op.ITxnCreate.set_type(txn_type)
        op.ITxnCreate.set_type_enum(type_enum)
        # if reordered, the program field would overwrite the page appended to it
        approval, approval_page = (
            op.bzero(n) + Bytes.from_hex("0a"),
            op.bzero(n) + Bytes.from_hex("810143"),
        )
        op.ITxnCreate.set_approval_program(approval)
        op.ITxnCreate.set_approval_program_pages(approval_page)
        clear, clear_page = op.bzero(n), op.bzero(n) + Bytes.from_hex("0a8101")
        op.ITxnCreate.set_clear_state_program(clear)
        op.ITxnCreate.set_clear_state_program_pages(clear_page)
        op.ITxnCreate.set_on_completion(OnCompleteAction.DeleteApplication)
        op.ITxnCreate.set_fee(0)
        op.ITxnCreate.submit()
        assert op.ITxn.type_enum() == TransactionType.ApplicationCall, "wrong type"
        assert op.ITxn.approval_program() == Bytes.from_hex("0a810143"), "wrong approval"
        assert op.ITxn.clear_state_program() == Bytes.from_hex("0a8101"), "wrong clear"
        return True

    def clear_state_program(self) -> bool:
        return True

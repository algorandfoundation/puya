from algopy import Contract, Txn


class BytesSliceNegativeStart(Contract):
    def approval_program(self) -> bool:
        b = Txn.sender.bytes
        # an end before a negative start must give an empty slice, not fail
        assert b[-3:0] == b""
        assert b[-3 : Txn.num_app_args] == b""
        return True

    def clear_state_program(self) -> bool:
        return True

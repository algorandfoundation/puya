from algopy import Contract, Txn


class TupleSliceEnd(Contract):
    def approval_program(self) -> bool:
        x = Txn.num_app_args
        t = (x, x + 1, x + 2)
        # a slice end equal to the tuple length must keep the last item
        assert t[1:3][1] == x + 2
        return True

    def clear_state_program(self) -> bool:
        return True

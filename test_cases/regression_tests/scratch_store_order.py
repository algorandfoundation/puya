from algopy import Contract, Txn, op


class ScratchStoreOrder(Contract, scratch_slots=(0,)):
    def approval_program(self) -> bool:
        # hi=0, lo=67
        hi, lo = op.addw(Txn.num_app_args, 67)
        op.Scratch.store(0, hi)
        op.Scratch.store(0, lo)
        assert op.Scratch.load_uint64(0) == 67
        return True

    def clear_state_program(self) -> bool:
        return True

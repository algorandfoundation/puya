from algopy import Contract, UInt64, op, subroutine


@subroutine
def check(f: bool) -> UInt64:
    if f and f:
        return UInt64(1)
    return UInt64(0)


class InlinedConstantBranch(Contract):
    def approval_program(self) -> bool:
        # check is inlined at the start of main with a constant argument,
        # which previously caused the entry block to be dropped (PL-72)
        assert check(False) == 0
        return True

    def clear_state_program(self) -> bool:
        return True


@subroutine
def count_odd(f: bool) -> UInt64:
    if f:
        return UInt64(99)
    # scratch is used instead of locals so that the loop header has no phi nodes
    while op.Scratch.load_uint64(0) < 5:
        op.Scratch.store(0, op.Scratch.load_uint64(0) + 1)
        if op.Scratch.load_uint64(0) % 2:
            op.Scratch.store(1, op.Scratch.load_uint64(1) + 1)
            continue
    return op.Scratch.load_uint64(1)


class InlinedConstantBranchLoop(Contract, scratch_slots=(0, 1)):
    def approval_program(self) -> bool:
        # after inlining with a constant argument, the entry block becomes a jump
        # to the loop header, which is also re-entered via a conditional branch
        assert count_odd(False) == 3
        return True

    def clear_state_program(self) -> bool:
        return True

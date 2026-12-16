from algopy import Contract, UInt64, arc4, subroutine


class ReturnParamRebind(Contract):
    def approval_program(self) -> bool:
        arr = arc4.DynamicArray(arc4.UInt64(1))
        assert copy_then_append(arr) == 2
        assert arr.length == 1, "caller arr modified"
        return True

    def clear_state_program(self) -> bool:
        return True


@subroutine
def copy_then_append(arr: arc4.DynamicArray[arc4.UInt64]) -> UInt64:
    # explicit return after rebinding a mutable param must not write the rebound value back
    arr = arr.copy()
    arr.append(arc4.UInt64(2))
    return arr.length

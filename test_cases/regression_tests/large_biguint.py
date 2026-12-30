from algopy import BigUInt, Contract


class LargeBigUInt(Contract):
    """Regression test: compiler crashes with AssertionError when BigUInt
    constants exceed 4096 bytes (e.g. 2**32768)."""

    def approval_program(self) -> bool:
        big = BigUInt(2**1024) * BigUInt(2**1024) + 1
        bigger = big + 1
        assert bigger.bytes.length
        return True

    def clear_state_program(self) -> bool:
        return True

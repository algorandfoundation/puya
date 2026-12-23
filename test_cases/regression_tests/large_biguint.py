from algopy import BigUInt, Contract


class LargeBigUInt(Contract):
    """Regression test: compiler crashes with AssertionError when BigUInt
    constants exceed 4096 bytes (e.g. 2**32768)."""

    def approval_program(self) -> bool:
        big = BigUInt.from_bytes(b"\xff" * 4095 + b"\xfe") + 1
        bigger = big + 1
        assert bigger.bytes.length
        return True

    def clear_state_program(self) -> bool:
        return True

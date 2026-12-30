from algopy import BigUInt, Contract, Global


class BigUIntTripleOverflowFold(Contract):
    def approval_program(self) -> bool:
        x = BigUInt(Global.group_size)
        # results exceeding 512 bits are valid outputs of b+ / b* (as long as inputs fit)
        assert (x + BigUInt(2**511) + BigUInt(2**511)).bytes.length == 65
        assert (x * BigUInt(2**264) * BigUInt(2**264)).bytes.length == 67
        return True

    def clear_state_program(self) -> bool:
        return True


class BigUIntTripleOverflowFoldAVM14(BigUIntTripleOverflowFold, avm_version=14):
    """From AVM 14 the folded constants are valid operands, so the triple fold applies"""

    def approval_program(self) -> bool:
        zero = BigUInt(Global.group_size - 1)
        # 2**16384 * 2**16384 is too big to be an operand, so this must not be folded
        assert zero * BigUInt(2**16384) * BigUInt(2**16384) == 0
        return super().approval_program()

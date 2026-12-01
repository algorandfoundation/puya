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

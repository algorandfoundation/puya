from algopy import Contract, Global, UInt64


class ConditionalExpressionOrder(Contract):
    def approval_program(self) -> bool:
        a = UInt64(0)
        # the condition reassigns a, so the ternary must return the new value
        result = a if (a := Global.group_size) else UInt64(0)
        assert result == Global.group_size
        return True

    def clear_state_program(self) -> bool:
        return True

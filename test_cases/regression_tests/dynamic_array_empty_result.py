from algopy import Contract, arc4


class DynamicArrayEmptyResult(Contract):
    def approval_program(self) -> bool:
        # popping the only element should leave an empty array
        popped = arc4.DynamicArray(arc4.String("a"))
        popped.pop()
        assert popped.length == 0

        # extending an empty array with an empty array should leave an empty array
        extended = arc4.DynamicArray[arc4.String]()
        extended.extend(arc4.DynamicArray[arc4.String]())
        assert extended.length == 0
        return True

    def clear_state_program(self) -> bool:
        return True

from algopy import Box, Contract, Txn, arc4, log, op


class UserRecord(arc4.Struct):
    balance: arc4.UInt64
    name: arc4.String


class Ledger(arc4.Struct):
    owner: arc4.UInt64
    amounts: arc4.DynamicArray[arc4.UInt64]


class DynamicElementArray(Contract):
    def __init__(self) -> None:
        self.users = Box(arc4.DynamicArray[UserRecord], key=b"u")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            idx = op.btoi(Txn.application_args(0))
            self.users.value[idx].balance = arc4.UInt64(5)
        elif Txn.application_id:
            self.users.value = arc4.DynamicArray(UserRecord(arc4.UInt64(1), arc4.String("alice")))
        return True

    def clear_state_program(self) -> bool:
        return True


class OversizedBox(Contract):
    def __init__(self) -> None:
        self.ledger = Box(Ledger, key=b"l")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            idx = op.btoi(Txn.application_args(0))
            log(self.ledger.value.amounts[idx])
        elif Txn.application_id:
            self.ledger.value = Ledger(arc4.UInt64(1), arc4.DynamicArray(arc4.UInt64(7)))
            self.ledger.resize(self.ledger.length + 8)
        return True

    def clear_state_program(self) -> bool:
        return True

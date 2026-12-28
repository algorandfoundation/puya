from algopy import Box, Contract, Global, Txn, UInt64, log, op, subroutine


class PutThenAssert(Contract):
    def __init__(self) -> None:
        self.box = Box(UInt64, key=b"b")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            value, exists = self.box.maybe()
            self.box.value = value + 1
            # exists was read before the put, so this assert must not be removed
            assert exists, "box exists"
        return True

    def clear_state_program(self) -> bool:
        return True


class WriteThenLength(Contract):
    def __init__(self) -> None:
        self.box = Box(UInt64, key=b"b")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            _value, exists = self.box.maybe()
            self.box.value = UInt64(5)
            assert self.box.length == 8
            # exists was read before the write, so this assert must not be removed
            assert exists, "box exists"
        return True

    def clear_state_program(self) -> bool:
        return True


class AppBoxPutThenRead(Contract, avm_version=13):
    def __init__(self) -> None:
        self.box = Box(UInt64, key=b"b")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            _value, exists = self.box.maybe()
            op.AppBox.put(Global.current_application_id, self.box.key, op.bzero(8))
            assert self.box.value == 0
            # exists was read before the app box put, so this assert must not be removed
            assert exists, "box exists"
        return True

    def clear_state_program(self) -> bool:
        return True


class DelThenRead(Contract):
    def __init__(self) -> None:
        self.box = Box(UInt64, key=b"b")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            _value, exists = self.box.maybe()
            del self.box.value
            assert exists, "box exists"
            # the box was deleted, so this read's existence check must not be removed
            log(self.box.value)
        elif Txn.application_id:
            self.box.value = UInt64(1)
        return True

    def clear_state_program(self) -> bool:
        return True


class CallThenRead(Contract):
    def __init__(self) -> None:
        self.box = Box(UInt64, key=b"b")

    def approval_program(self) -> bool:
        if Txn.num_app_args:
            _value, exists = self.box.maybe()
            self.delete_box()
            assert exists, "box exists"
            # the subroutine deleted the box, so this read's existence check must not be removed
            log(self.box.value)
        elif Txn.application_id:
            self.box.value = UInt64(1)
        return True

    @subroutine(inline=False)
    def delete_box(self) -> None:
        del self.box.value

    def clear_state_program(self) -> bool:
        return True

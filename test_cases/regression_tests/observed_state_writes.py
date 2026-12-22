from algopy import Box, Contract, Global, GlobalState, LocalState, Txn, UInt64, itxn, op


class ObservedStateWrites(Contract, avm_version=13):
    def __init__(self) -> None:
        self.global_flag = GlobalState(UInt64(0), key=b"flag")
        self.local_flag = LocalState(UInt64, key=b"flag")
        self.box_flag = Box(UInt64, key=b"flag")

    def approval_program(self) -> bool:
        account = Txn.sender
        if Txn.application_id:
            # a write observed by an inner app must not be eliminated
            self.global_flag.value = UInt64(1)
            self.local_flag[account] = UInt64(1)
            itxn.ApplicationCall(
                app_id=Txn.applications(1),
                apps=(Global.current_application_id,),
                accounts=(account,),
            ).submit()
            self.global_flag.value = UInt64(0)
            self.local_flag[account] = UInt64(0)

            # same as above for self app box read
            self.box_flag.value = UInt64(1)
            box_value, _exists = op.AppBox.get(Global.current_application_id, b"flag")
            self.box_flag.value = UInt64(0)
            assert op.btoi(box_value) == 1, "app box read saw flag unset"
        else:
            # same as above for self external app global read
            self.global_flag.value = UInt64(1)
            global_value, _exists = op.AppGlobal.get_ex_uint64(
                Global.current_application_id, b"flag"
            )
            self.global_flag.value = UInt64(0)
            assert global_value == 1, "read saw flag unset"

            # same as above for self external app local read
            self.local_flag[account] = UInt64(1)
            local_value, _exists = op.AppLocal.get_ex_uint64(
                account, Global.current_application_id, b"flag"
            )
            self.local_flag[account] = UInt64(0)
            assert local_value == 1, "local read saw flag unset"
        return True

    def clear_state_program(self) -> bool:
        return True


class External(Contract):
    def approval_program(self) -> bool:
        if Txn.application_id:
            global_value, _exists = op.AppGlobal.get_ex_uint64(Txn.applications(1), b"flag")
            assert global_value == 1, "external saw global flag unset"
            local_value, _exists = op.AppLocal.get_ex_uint64(
                Txn.accounts(1), Txn.applications(1), b"flag"
            )
            assert local_value == 1, "external saw local flag unset"
        return True

    def clear_state_program(self) -> bool:
        return True

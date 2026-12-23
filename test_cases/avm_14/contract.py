from algopy import Bytes, logicsig, op


@logicsig(avm_version=14)
def avm_14_sig() -> bool:
    # 3 ** 5 % 7 == 5
    return op.bmodexp(Bytes(b"\x03"), Bytes(b"\x05"), Bytes(b"\x07")) == Bytes(b"\x05")

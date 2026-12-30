from algopy import logicsig, op


@logicsig
def lsig_unused_arg() -> bool:
    # a LogicSig is rejected if any of its args is not read,
    # so this read must be kept even though its value is unused
    op.arg(1)
    return op.arg(0) == b"a"

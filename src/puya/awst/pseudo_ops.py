"""
Registry of puya pseudo-ops.

A pseudo-op looks like an AVM opcode to frontends, but the compiler implements it by calling
an embedded `_puya_lib` subroutine. Each `PseudoOp` member is the single source of truth for
its op: the AWST node, IR lowering, call-site validation, frontend builders and generated
stubs are all driven by its `PseudoOpSpec`.
"""

import enum
from collections.abc import Sequence

import attrs

from puya.awst import wtypes


class PseudoOpMode(enum.Flag):
    """Program kinds a pseudo-op can be used in"""

    app = enum.auto()
    lsig = enum.auto()
    any = app | lsig


@attrs.frozen(kw_only=True)
class PseudoOpSpec:
    name: str
    """name exposed to frontends, matches the `PseudoOp` member name"""
    params: Sequence[tuple[str, wtypes.WType]] = attrs.field(
        converter=tuple[tuple[str, wtypes.WType], ...]
    )
    """positional parameters as (name, type) pairs, these match the implementation exactly"""
    returns: wtypes.WType
    min_avm_version: int
    modes: PseudoOpMode
    implementation: str
    """id of the implementing `_puya_lib` function, must be a public `PuyaLibIR` member"""
    cost_estimate: int
    """
    the most opcode budget one call can use, when compiled at optimization level 1 or higher:
    the implementation is compiled with the user's program, at the program's optimization level,
    and can cost more unoptimized
    """
    doc: str


_ECDSA_VERIFY_PARAMS = (
    ("digest", wtypes.bytes_wtype),
    ("r", wtypes.bytes_wtype),
    ("s", wtypes.bytes_wtype),
    ("pubkey_x", wtypes.bytes_wtype),
    ("pubkey_y", wtypes.bytes_wtype),
)


@enum.unique
class PseudoOp(enum.Enum):
    ecdsa_p384_verify = PseudoOpSpec(
        name="ecdsa_p384_verify",
        params=_ECDSA_VERIFY_PARAMS,
        returns=wtypes.bool_wtype,
        min_avm_version=14,
        modes=PseudoOpMode.any,
        implementation="_puya_lib.p384.ecdsa_p384_verify",
        cost_estimate=318_000,
        doc=(
            "Verify the ECDSA signature (r, s) of digest against the public key"
            " (pubkey_x, pubkey_y) on the NIST P-384 (secp384r1) curve\n"
            "All values are big-endian and must be exactly 48 bytes long, otherwise the program"
            " fails. The digest is used as is, so pass in an already hashed value such as a"
            " SHA-384 digest. Returns False if the signature or the public key is invalid."
            " Signatures are accepted in both low-S and high-S form.\n"
            "A verification typically costs about 300,000 opcode budget, so it needs the pooled"
            " budget of a logic sig in a group of 16 transactions. Compile logic sigs that use it"
            " at optimization level 1 or higher: unoptimized, a verification usually exceeds that"
            " budget."
        ),
    )


_BY_IMPLEMENTATION = {op.value.implementation: op for op in PseudoOp}


def pseudo_op_for_implementation(func_id: str) -> PseudoOp | None:
    """Return the pseudo-op implemented by the `_puya_lib` function `func_id`, if any"""
    return _BY_IMPLEMENTATION.get(func_id)

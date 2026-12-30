import typing

from algopy import ARC4Contract, Bytes, FixedBytes, arc4, logicsig, op

Bytes48: typing.TypeAlias = FixedBytes[typing.Literal[48]]


class PseudoOpsContract(ARC4Contract, avm_version=14):
    @arc4.abimethod
    def verify_p384(
        self, digest: Bytes, r: Bytes, s: Bytes, pubkey_x: Bytes, pubkey_y: Bytes
    ) -> bool:
        return op.ecdsa_p384_verify(digest, r, s, pubkey_x, pubkey_y)

    @arc4.abimethod
    def verify_p384_fixed_bytes(
        self, digest: Bytes48, r: Bytes48, s: Bytes48, pubkey_x: Bytes48, pubkey_y: Bytes48
    ) -> bool:
        return op.ecdsa_p384_verify(digest, r, s, pubkey_x, pubkey_y)

    @arc4.abimethod
    def verify_p384_literal_digest(
        self, r: Bytes, s: Bytes, pubkey_x: Bytes, pubkey_y: Bytes
    ) -> bool:
        return op.ecdsa_p384_verify(
            b"0123456789abcdef0123456789abcdef0123456789abcdef", r, s, pubkey_x, pubkey_y
        )


@logicsig(avm_version=14)
def p384_verifier() -> bool:
    return op.ecdsa_p384_verify(op.arg(0), op.arg(1), op.arg(2), op.arg(3), op.arg(4))

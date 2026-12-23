# This file is auto-generated, do not modify
# flake8: noqa
# fmt: off
import typing

import algopy


class PseudoOpsContract(algopy.arc4.ARC4Client, typing.Protocol):
    @algopy.arc4.abimethod
    def verify_p384(
        self,
        digest: algopy.arc4.DynamicBytes,
        r: algopy.arc4.DynamicBytes,
        s: algopy.arc4.DynamicBytes,
        pubkey_x: algopy.arc4.DynamicBytes,
        pubkey_y: algopy.arc4.DynamicBytes,
    ) -> algopy.arc4.Bool: ...

    @algopy.arc4.abimethod
    def verify_p384_fixed_bytes(
        self,
        digest: algopy.arc4.StaticArray[algopy.arc4.Byte, typing.Literal[48]],
        r: algopy.arc4.StaticArray[algopy.arc4.Byte, typing.Literal[48]],
        s: algopy.arc4.StaticArray[algopy.arc4.Byte, typing.Literal[48]],
        pubkey_x: algopy.arc4.StaticArray[algopy.arc4.Byte, typing.Literal[48]],
        pubkey_y: algopy.arc4.StaticArray[algopy.arc4.Byte, typing.Literal[48]],
    ) -> algopy.arc4.Bool: ...

    @algopy.arc4.abimethod
    def verify_p384_literal_digest(
        self,
        r: algopy.arc4.DynamicBytes,
        s: algopy.arc4.DynamicBytes,
        pubkey_x: algopy.arc4.DynamicBytes,
        pubkey_y: algopy.arc4.DynamicBytes,
    ) -> algopy.arc4.Bool: ...

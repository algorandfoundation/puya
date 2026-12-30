import typing

ZERO_ADDRESS = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAY5HFKQ"
ENCODED_ADDRESS_LENGTH = 58
PUBLIC_KEY_HASH_LENGTH = 32
ADDRESS_CHECKSUM_LENGTH = 4
MAX_BIGUINT_BITS = 32768
MAX_UINT64 = 2**64 - 1
MAX_BYTES_LENGTH = 4096
MAX_LOG_LENGTH = 1024
MAX_SCRATCH_SLOT_NUMBER = 255
MAX_GLOBAL_STATE_KEYS = 64
MAX_LOCAL_STATE_KEYS = 16
MAX_STATE_KEY_LENGTH = 64
MIN_BOX_KEY_LENGTH = 1
MAX_BOX_KEY_LENGTH = 64
MAX_BOX_BYTES_LENGTH = 32_768
MAX_TRANSACTION_GROUP_SIZE = 16
MAX_APP_PAGE_SIZE = 2048
MAX_EXTRA_APP_PAGES = 7
"""Maximum value of an application's ExtraProgramPages field"""
MAX_APP_TOTAL_PROGRAM_SIZE = (1 + MAX_EXTRA_APP_PAGES) * MAX_APP_PAGE_SIZE
"""Combined maximum size of an application's approval and clear state programs"""
MAX_PROGRAM_PAGE_VALUES = (MAX_APP_TOTAL_PROGRAM_SIZE + MAX_BYTES_LENGTH - 1) // MAX_BYTES_LENGTH
"""Number of AVM values (bytearray) required to hold a maximally sized program"""
HASH_PREFIX_PROGRAM = b"Program"
"""Represents the prefix added to a program before hashing e.g. for a LogicSigs address"""
# Which language versions does this version of puya support targeting
# This will typically just be the current mainnet version and potentially the vNext if it doesn't
# contain breaking changes
SUPPORTED_AVM_VERSIONS: typing.Final = (10, 11, 12, 13, 14)
# Which language version is currently deployed to mainnet
MAINNET_AVM_VERSION: typing.Final = 11


def max_biguint_operand_bits(avm_version: int) -> int:
    """Maximum size of a byte math operand, AVM 14 raised it from 512 to MAX_BIGUINT_BITS"""
    return MAX_BIGUINT_BITS if avm_version >= 14 else 512

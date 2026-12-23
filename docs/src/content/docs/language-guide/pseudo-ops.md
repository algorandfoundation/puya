---
title: Pseudo-ops
description: Operations of the algopy.op module that the compiler implements with library code, such as ecdsa_p384_verify
---

A pseudo-op is an operation in the [`algopy.op`](/puya/api/algopy/algopyop/) module that you call like an [AVM op](/puya/language-guide/ops/), but that the AVM has no opcode for. The compiler implements it with a subroutine of its own, which it adds to your program and calls with `callsub`. Unlike a native op, a pseudo-op can therefore add a lot to your program's size and use a lot of opcode budget, so check both before using one. How they are implemented is described in the [compiler architecture](https://github.com/algorandfoundation/puya/blob/main/ARCHITECTURE.md#5-pseudo-ops).

## `ecdsa_p384_verify`

`op.ecdsa_p384_verify(digest, r, s, pubkey_x, pubkey_y)` verifies an ECDSA signature over the NIST P-384 (secp384r1) curve. It requires AVM version 14 or later, and can be used in smart contracts and logic sigs, but see [budget](#budget) below.

- Every argument is exactly 48 bytes, big-endian. Any other length fails the program.
- It returns `True` for a valid signature, and `False` for an invalid signature, including `r` or `s` outside `[1, n - 1]` and a public key that is not a point on the curve.
- Low-S is not enforced: if `(r, s)` is valid then so is `(r, n - s)`. If your application relies on a signature being unique, for example by using its hash to prevent replays, check that `s` is at most `n / 2` yourself.

### Digests and padding

The op does not hash: `digest` is the already hashed message, such as a SHA-384 hash. To use a shorter hash, such as SHA-256, left-pad it to 48 bytes with zeros. To use a longer one, such as SHA-512, pass its first 48 bytes. Both match how ECDSA libraries treat these hashes.

`r`, `s` and the public key coordinates are numbers, so left-pad them with zeros to 48 bytes. Libraries often return `r` and `s` in a DER encoded signature, which you need to decode off chain.

### Budget

In practice, this op can only be used in logic sigs. A verification typically costs about 300,000 opcode budget, and at most 318,000, when compiled at optimization level 1 (the default) or higher. An app call group can't have more than about 190,000 (16 app calls and 256 inner app calls, at 700 each), which is less than a single verification.

A logic sig's budget is 20,000 for each transaction in the group, so the transaction must be in a group of 16, the maximum, which gives 320,000. The budget is pooled, but the logic sig runs again for each transaction it signs, so only one transaction in the group can be signed by such a logic sig. Note that this leaves little budget for anything else the logic sig does.

Don't compile logic sigs that use this op unoptimized (`--optimization-level 0`). The op's implementation is compiled with your program, at your program's optimization level, and unoptimized a verification costs about 8% more. That exceeds 320,000 for most signatures, so the transaction fails.

### Size

The implementation adds about 4.9 KB to your program. A logic sig's program and arguments share a size limit of 1,000 bytes for each transaction in the group, so the example below, a 5,059 byte program with a 96 byte argument, needs a group of at least 6 transactions for its size, or fees for the bytes beyond the limit on networks that let a group buy them. The group of 16 that the budget needs covers this.

### Example

The [P-384 account example](https://github.com/algorandfoundation/puya/blob/main/examples/p384_account/contract.py) is a logic sig account controlled by a P-384 key, which approves any transaction whose ID the key has signed:

```python
from algopy import Bytes, TemplateVar, Txn, logicsig, op


@logicsig(avm_version=14)
def p384_account() -> bool:
    signature = op.arg(0)  # r || s
    digest = op.extract(op.sha512(Txn.tx_id), 0, 48)
    return op.ecdsa_p384_verify(
        digest,
        signature[:48],
        signature[48:],
        TemplateVar[Bytes]("P384_PUBKEY_X"),
        TemplateVar[Bytes]("P384_PUBKEY_Y"),
    )
```

The transaction ID covers every field of the transaction, including the genesis hash, so the logic sig doesn't need to check any of them. It also means the key holder must check everything they sign.

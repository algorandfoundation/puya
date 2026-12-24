---
title: Pseudo-ops
description: Operations of the algopy.op module that the compiler implements with library code, such as ecdsa_p384_verify
---

A pseudo-op is an operation in the [`algopy.op`](/puya/api/algopy/algopyop/) module that you call like an [AVM op](/puya/language-guide/ops/), but that the AVM has no opcode for. The compiler implements it with a subroutine of its own, which it adds to your program and calls with `callsub`. Unlike a native op, a pseudo-op can therefore add a lot to your program's size and use a lot of opcode budget, so check both before using one. How they are implemented is described in the [compiler architecture](https://github.com/algorandfoundation/puya/blob/main/ARCHITECTURE.md#5-pseudo-ops).

## `ecdsa_p384_verify`

`op.ecdsa_p384_verify(digest, r, s, pubkey_x, pubkey_y)` verifies an ECDSA signature over the NIST P-384 (secp384r1) curve. It requires AVM version 14 or later and a [custom algod](#network-requirement), and can be used in smart contracts and logic sigs, but see [budget](#budget) below.

- Every argument is exactly 48 bytes, big-endian. Any other length fails the program.
- It returns `True` for a valid signature, and `False` for an invalid signature, including `r` or `s` outside `[1, n - 1]` and a public key that is not a point on the curve.
- Low-S is not enforced: if `(r, s)` is valid then so is `(r, n - s)`. If your application relies on a signature being unique, for example by using its hash to prevent replays, check that `s` is at most `n / 2` yourself.

### Network requirement

The op uses the `ec_multi_scalar_mul P384` opcode, which neither released `algod` versions nor the stock `fnet6` network have. It needs a network running a custom `algod`: go-algorand branch [`fnet6-ec-p384`](https://github.com/tasosbit/go-algorand/tree/fnet6-ec-p384), which is `fnet6` with [go-algorand PR 6707](https://github.com/algorand/go-algorand/pull/6707) (AVM: Edwards math) and a `P384` group for the `ec_` opcodes. [`scripts/future_net/start.sh`](https://github.com/algorandfoundation/puya/blob/main/scripts/future_net/start.sh) pins the commit. [The future network README](https://github.com/algorandfoundation/puya/blob/main/scripts/future_net/README.md) explains how to run it.

A logic sig account that uses `ecdsa_p384_verify` can only approve on a network whose `algod` has `ec_multi_scalar_mul P384`, and can never approve on any other, so check that before funding it.

The same group is available directly as `op.EC.P384` for `op.EllipticCurve.add`, `scalar_mul`, `scalar_mul_multi` and `subgroup_check`. Using it with `pairing_check` or `map_to` is a compile error. P384 points are 96 bytes (48 byte X followed by 48 byte Y), `scalar_mul_multi` takes exactly 48 bytes per scalar, one scalar for each point, and `scalar_mul` takes a scalar of up to 48 bytes.

### Algorithm

The op checks that `r` and `s` are in `[1, n - 1]`, and that the public key Q has coordinates less than the field prime and is on the curve. It then computes `w = s^-1 mod n` with one `bmodexp` (`s^(n - 2) mod n`), `u1 = z * w mod n` and `u2 = r * w mod n`, where `z` is the digest, and `R = u1 * G + u2 * Q` with one two point `ec_multi_scalar_mul P384`. The signature is valid if R is not the point at infinity and the x coordinate of R mod n equals `r`.

### Digests and padding

The op does not hash: `digest` is the already hashed message, such as a SHA-384 hash. To use a shorter hash, such as SHA-256, left-pad it to 48 bytes with zeros. To use a longer one, such as SHA-512, pass its first 48 bytes. Both match how ECDSA libraries treat these hashes.

`r`, `s` and the public key coordinates are numbers, so left-pad them with zeros to 48 bytes. Libraries often return `r` and `s` in a DER encoded signature, which you need to decode off chain.

### Budget

A verification costs at most 39,500 opcode budget, at any optimization level. The cost depends only on the lengths of the operands, so a typical verification costs about the same as the most expensive one. Nearly all of it is in two opcodes: `ec_multi_scalar_mul P384` costs 500 plus 15,800 for each point, 32,100 in total, and `bmodexp` about 6,800. The rest is about 450.

The P384 opcode costs on this branch are provisional, calibrated on one machine against the ED25519 costs. The worst case (39,462) leaves about 1% headroom under a group of 2, so slightly higher final prices could need a third transaction.

A logic sig's budget is 20,000 for each transaction in the group, so the transaction must be in a group of at least 2, which gives 40,000. This leaves only about 500 for anything else the logic sig does. The budget is pooled, but the logic sig runs again for each transaction it signs, so allow for two transactions' worth of budget for each transaction signed by such a logic sig.

An app call has a budget of 700, so a smart contract needs the pooled budget of at least 57 app calls, which [`ensure_budget`](/puya/api/algopy/algopy/#ensure_budget) can provide with inner app calls.

### Size

The implementation adds about 500 bytes to your program. A logic sig's program and arguments share a size limit of 1,000 bytes for each transaction in the group, which the group of 2 that the budget needs easily covers for the example below.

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

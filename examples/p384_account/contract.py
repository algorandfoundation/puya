from algopy import Bytes, TemplateVar, Txn, logicsig, op


@logicsig(avm_version=14)
def p384_account() -> bool:
    """
    An account controlled by a P-384 ECDSA key, such as one held in a hardware security module
    (HSM). It approves any transaction whose ID is signed by the key in TMPL_P384_PUBKEY_X and
    TMPL_P384_PUBKEY_Y (48 byte big-endian coordinates).

    Arg 0 is the signature as r || s (48 bytes each), over the first 48 bytes of SHA-512 of the
    32 byte transaction ID. The signer treats those 48 bytes as an already hashed message, for
    example with `ec.ECDSA(Prehashed(SHA384()))` from the `cryptography` package.

    No transaction fields are checked, because the signature covers all of them: the transaction
    ID is a hash of the whole transaction, including the sender, fee, validity rounds, lease,
    rekey and close-to addresses, group ID and genesis hash. A signature is therefore good for
    exactly one transaction on one network, which the ledger only accepts once. This also means
    the key holder must check everything they sign, a signed rekey or close is carried out.

    The digest has the 48 byte length that a P-384 signature uses in full. It is derived from the
    transaction ID, which is itself a collision resistant hash of the transaction, and hashing
    it again doesn't weaken that, so truncated SHA-512 is as good as any pre-hashed digest here.

    Low-S is not enforced, so for every signature (r, s) the signature (r, n - s) is also
    accepted. This malleability doesn't matter: the signature is a logic sig argument, which is
    not part of the transaction ID, so it can't be used to create a second transaction.

    Verifying costs about 39,500 of the pooled logic sig budget, most of it the AVM's
    ec_multi_scalar_mul P384, so the transaction must be in a group of at least 2, which gives
    40,000. The logic sig does little else, as there is not much budget left.

    This needs a network running a custom algod with a P384 group for the ec_ opcodes, see
    scripts/future_net/README.md in the puya repository. On any other network the account can
    never approve, so check for ec_multi_scalar_mul P384 before funding it.
    """
    signature = op.arg(0)
    digest = op.extract(op.sha512(Txn.tx_id), 0, 48)
    return op.ecdsa_p384_verify(
        digest,
        # anything but 96 bytes fails, as the op only accepts 48 byte values
        signature[:48],
        signature[48:],
        TemplateVar[Bytes]("P384_PUBKEY_X"),
        TemplateVar[Bytes]("P384_PUBKEY_Y"),
    )

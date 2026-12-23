#!/usr/bin/env python3
import contextlib
import enum
import json
import logging
import typing
from pathlib import Path

import attrs
import cattrs

logger = logging.getLogger(__name__)


STACK_INPUT_NAMES = "ABCDE"
STACK_OUTPUT_NAMES_FEW = "XYZ"  # 3 or less var
STACK_OUTPUT_NAMES_MANY = "WXYZ"  # 4 var


VARIABLE_SIZE_OPCODES = {
    "intcblock",
    "bytecblock",
    "pushbytes",
    "pushbytess",
    "pushint",
    "pushints",
    "switch",
    "match",
    # branch offsets are varint encoded from v13
    "b",
    "bz",
    "bnz",
    "callsub",
}


class NamedType(typing.TypedDict):
    """
    {
      "Name": "uint64",
      "Abbreviation": "i",
      "Bound": [
        0,
        18446744073709551615
      ],
      "AVMType": "uint64"
    },
    """

    Name: str
    Abbreviation: str
    AVMType: str


class ArgDetail(typing.TypedDict, total=False):
    """
    {
      "Name": "AppForeignBoxReads",
      "Type": "bool",
      "Doc": "This app's boxes may be read by any app",
      "ByteEncoding": 11,
      "Version": 13
    }
    """

    Name: str
    Type: str
    """only present when the enum value determines a stack type"""
    Doc: str
    ByteEncoding: int
    Modes: int
    """only present when it restricts the parent op's mode"""
    Version: int
    """only present when it differs from the parent op's IntroducedVersion"""


class ImmediateNote(typing.TypedDict, total=False):
    """
    {
      "Comment": "transaction field index",
      "Encoding": "uint8",
      "Name": "F",
      "Reference": "txn"
    }
    """

    Comment: str
    Encoding: str
    Name: str
    Reference: str


class Operation(typing.TypedDict, total=False):
    """
    {
      "Opcode": 0,
      "Name": "err",
      "Size": 1,
      "Doc": "Fail immediately.",
      "IntroducedVersion": 1,
      "Groups": [
        "Flow Control"
      ]
    },
    {
      "Opcode": 1,
      "Name": "sha256",
      "Args": [
        "[]byte"
      ],
      "Returns": [
        "[32]byte"
      ],
      "Size": 1,
      "Doc": "SHA256 hash of value A, yields [32]byte",
      "IntroducedVersion": 1,
      "Groups": [
        "Arithmetic"
      ]
    }
    """

    Doc: str
    Opcode: int | list[int]
    Size: int
    Name: str
    IntroducedVersion: int
    Groups: list[str]
    Args: list[str]
    Returns: list[str]
    DocExtra: str
    DocCost: str
    ArgEnum: list[str]
    ArgEnumTypes: list[str]
    ImmediateNote: list[ImmediateNote]
    ArgDetails: list[ArgDetail]
    Modes: int

    # the following values are not in the original langspec.json
    # these values are manually patched in during transform
    ArgEnumIsInput: bool
    ArgEnumIsSubset: bool
    """ArgEnum holds only the values of the shared arg enum this op accepts"""
    Halts: bool
    MaxVersion: int


class AlgorandLanguageSpec(typing.TypedDict):
    NamedTypes: list[NamedType]
    Ops: list[Operation]


class StackType(enum.StrEnum):
    uint64 = enum.auto()
    bytes = "[]byte"
    bytes_8 = "[8]byte"
    bytes_32 = "[32]byte"
    bytes_33 = "[33]byte"
    bytes_64 = "[64]byte"
    bytes_80 = "[80]byte"
    bytes_1232 = "[1232]byte"
    bytes_1793 = "[1793]byte"
    bool = enum.auto()
    bool_only = enum.auto()
    address = enum.auto()
    address_or_index = enum.auto()
    any = enum.auto()
    bigint = enum.auto()
    box_name = "boxName"
    asset = enum.auto()
    application = enum.auto()
    state_key = "stateKey"


class RunMode(enum.StrEnum):
    app = enum.auto()
    sig = enum.auto()
    any = enum.auto()


@attrs.define
class StackValue:
    name: str
    """Name used to refer to this value in the Op.doc"""
    stack_type: StackType
    doc: str | None = None


@attrs.define
class ArgEnum:
    name: str
    doc: str | None
    stack_type: StackType | None
    mode: RunMode
    value: int
    min_avm_version: int


class ImmediateKind(enum.StrEnum):
    uint8 = enum.auto()
    int8 = enum.auto()
    label = enum.auto()
    varuint = enum.auto()
    bytes = enum.auto()

    # array types
    label_array = enum.auto()
    varuint_array = enum.auto()
    bytes_array = enum.auto()

    # not in original lang spec
    arg_enum = enum.auto()


@attrs.frozen(kw_only=True)
class Immediate:
    name: str
    """Name used to refer to this value in the Op.doc"""
    immediate_type: ImmediateKind
    arg_enum: str | None = None
    modifies_stack_input: int | None = None
    """Index of stack input type that this immediate modifies"""
    modifies_stack_output: int | None = None
    """Index of stack output type that this immediate modifies"""
    """field_group reference if immediate_type is field_group"""
    doc: str | None = None
    arg_enum_values: list[str] | None = None
    """Names of the arg_enum values this op accepts, None if it accepts all of them"""


@attrs.define
class Cost:
    value: int | None
    """Static cost of op, or None if cost is not static"""
    doc: str
    """Documentation describing how cost is calculated"""


@attrs.define
class Op:
    name: str
    """Name of op in TEAL"""
    code: int
    """Bytecode value (the prefix byte for multi-byte opcodes)"""
    size: int
    """Size in bytes of compiled op, 0 indicate size is variable"""
    doc: list[str]
    cost: Cost
    min_avm_version: int
    """AVM version op was introduced"""
    halts: bool
    """True if this op halts the program"""
    mode: RunMode
    sub_code: int | None = None
    """Second opcode byte for multi-byte opcodes, None for single-byte opcodes"""
    max_avm_version: int | None = None
    """Last AVM version puya can compile this op for, None if there is no limit"""
    groups: list[str] = attrs.field(factory=list)
    """Groups op belongs to"""
    stack_inputs: list[StackValue] = attrs.field(factory=list)
    """Inputs that come from the stack"""
    immediate_args: list[Immediate] = attrs.field(factory=list)
    """Arguments that are passed as immediate values in TEAL"""
    stack_outputs: list[StackValue] = attrs.field(factory=list)
    """Outputs left on the stack"""


@attrs.define
class LanguageSpec:
    ops: dict[str, Op] = attrs.field(factory=dict)
    arg_enums: dict[str, list[ArgEnum]] = attrs.field(factory=dict)

    @staticmethod
    def from_json(json: dict[str, typing.Any]) -> "LanguageSpec":
        return cattrs.structure(json, LanguageSpec)

    def to_json(self) -> dict[str, typing.Any]:
        return attrs.asdict(self)


# the langspec references field groups by their doc headings (e.g. "app_params Fields"),
# normalise these to the short names used as enum keys throughout the puya codebase
_ENUM_REFERENCE_OVERRIDES = {
    "MimcConfigurations Parameters": "Mimc Configurations",
    "Poseidon2 Configurations Parameters": "Poseidon2 Configurations",
}
_ENUM_REFERENCE_SUFFIXES = (" Fields", " Curves", " Groups", " Encodings", " Types", " Standards")


def _normalise_enum_reference(reference: str) -> str:
    try:
        return _ENUM_REFERENCE_OVERRIDES[reference]
    except KeyError:
        pass
    if reference.endswith(_ENUM_REFERENCE_SUFFIXES):
        return reference.rpartition(" ")[0]
    return reference


def _patch_lang_spec(lang_spec: dict[str, typing.Any]) -> None:
    ops = {op["Name"]: op for op in lang_spec["Ops"]}

    for op in ops.values():
        for immediate_note in op.get("ImmediateNote", []):
            with contextlib.suppress(KeyError):
                immediate_note["Reference"] = _normalise_enum_reference(
                    immediate_note["Reference"]
                )

    # patch ops that use a stack type of any
    # for arguments that should be an Address or Address index
    for op_name in (
        "acct_params_get",
        "app_local_get",
        "app_local_put",
        "app_local_del",
        "app_local_get_ex",
        "app_opted_in",
        "asset_holding_get",
        "balance",
        "min_balance",
        "voter_params_get",
    ):
        _patch_arg_type(ops, op_name, 0, "any", "address_or_index")

    # patch ops that use a stack type of uint64
    # for arguments that should be an Application
    for op_name, arg_index in {
        "app_opted_in": 1,
        "app_global_get_ex": 0,
        "app_local_get_ex": 1,
        "app_params_get": 0,
        # foreign app box access: the leading arg is the target app id
        "app_box_create": 0,
        "app_box_extract": 0,
        "app_box_replace": 0,
        "app_box_del": 0,
        "app_box_len": 0,
        "app_box_get": 0,
        "app_box_put": 0,
        "app_box_splice": 0,
        "app_box_resize": 0,
    }.items():
        _patch_arg_type(ops, op_name, arg_index, "uint64", "application")

    # patch ops that use a stack type of uint64
    # for return types that should be a bool
    for op_name in [
        "!",
        "getbit",
    ]:
        _patch_return_type(ops, op_name, 0, "uint64", "bool")

    # patch ops that use a stack type of uint64
    # for arguments that should be a bool and only a bool
    for op_name, arg_index in {
        "setbit": 2,
    }.items():
        _patch_arg_type(ops, op_name, arg_index, "uint64", "bool_only")

    # patch ops that use a stack type of uint64
    # for arguments that should be an Asset
    for op_name, arg_index in {
        "asset_holding_get": 1,
        "asset_params_get": 0,
    }.items():
        _patch_arg_type(ops, op_name, arg_index, "uint64", "asset")

    for op_name, arg_index in {
        "select": 2,
    }.items():
        _patch_arg_type(ops, op_name, arg_index, "uint64", "bool")

    # patch return bytes -> bigint
    for op_name in [
        "b+",
        "b*",
    ]:
        _patch_return_type(ops, op_name, 0, "[]byte", "bigint")

    # patch txn enum fields with asset and application types
    txn = ops["txn"]
    itxn_field = ops["itxn_field"]
    for op in (txn, itxn_field):
        for immediate in [
            "XferAsset",
            "ConfigAsset",
            "FreezeAsset",
        ]:
            _patch_arg_enum_type(op, immediate, "uint64", "asset")

        _patch_arg_enum_type(op, "ApplicationID", "uint64", "application")
    _patch_arg_enum_type(txn, "CreatedApplicationID", "uint64", "application")
    _patch_arg_enum_type(txn, "CreatedAssetID", "uint64", "asset")

    # patch txn enum fields with bool only types
    for op in (txn, itxn_field):
        for immediate in [
            "ConfigAssetDefaultFrozen",
            "FreezeAssetFrozen",
            "Nonparticipation",
        ]:
            _patch_arg_enum_type(op, immediate, "bool", "bool_only")

    # patch txna enums
    txna = ops["txna"]
    _patch_arg_enum_type(txna, "Assets", "uint64", "asset")
    _patch_arg_enum_type(txna, "Applications", "uint64", "application")

    # patch global enums
    _patch_arg_enum_type(ops["global"], "CurrentApplicationID", "uint64", "application")

    # base64_decode has an ArgEnumTypes array when it probably shouldn't
    # as all stack outputs are bytes
    del ops["base64_decode"]["ArgEnumTypes"]

    # itxn_field reuses the same field group as txn, however it only uses a subset of fields
    # additionally ArgEnumTypes refers to the stack input types not the output types
    itxn_field = ops["itxn_field"]
    itxn_field["ImmediateNote"][0]["Reference"] = "itxn_field"
    itxn_field["ArgEnumIsInput"] = True
    # app_params_set sets a field from a stack value, so its arg enum describes the input
    ops["app_params_set"]["ArgEnumIsInput"] = True
    # ops that never return encode this with a single return type of none
    # however currently this information is stripped when generating langspec.json
    ops["err"]["Halts"] = True
    ops["return"]["Halts"] = True

    # these ops change their encoding or signature in a later AVM version than puya models,
    # cap them at the last version puya does model, so targeting a later one is an error rather
    # than a miscompile
    for op_name, max_version in {
        # from AVM 14 falcon_verify takes an immediate (FalconDet1024 or FalconDet512)
        "falcon_verify": 13,
    }.items():
        ops[op_name]["MaxVersion"] = max_version

    # sumhash512 is gated to AVM 14 on go-algorand master and so is absent from
    # langspec_v13.json, patch it in with its v14 min version so it remains known to the compiler
    # and we avoid introducing a breaking change for this
    lang_spec["Ops"].append(
        {
            "Opcode": 134,
            "Name": "sumhash512",
            "Args": ["[]byte"],
            "Returns": ["[64]byte"],
            "Size": 1,
            "DocCost": "150 + 7 per 4 bytes of A",
            "Doc": "sumhash512 of value A, yields [64]byte",
            "IntroducedVersion": 14,
            "Groups": ["Cryptography"],
            "Modes": 3,
        }
    )

    # bmodexp is introduced in AVM 14 (go-algorand PR #6788) and so is absent from
    # langspec_v13.json, patch it in with its v14 min version so it can be used when
    # targeting AVM 14
    lang_spec["Ops"].append(
        {
            "Opcode": 153,
            "Name": "bmodexp",
            "Args": ["[]byte", "[]byte", "[]byte"],
            "Returns": ["[]byte"],
            "Size": 1,
            "DocCost": (
                "10 + 1 per 32 bytes of A, B, and C, plus a cost that depends on bitlen(B). "
                "Let S = 2 + 2W + W^2/10, where W = len(C)/8, rounded up. If bitlen(B) == 0, "
                "nothing more. If bitlen(B) == 1, the cost of A b% C. If bitlen(B) <= 64, "
                "(bitlen(B) + popcount(B)) * (S + 2), plus, if len(A) > len(C), popcount(B) "
                "* (1 + (len(A)-len(C))/8) * (1 + len(C)/8) / 2 + 3 * (A b* A) + (2*len(A) "
                "b% C). Otherwise, (64 * ceil(bitlen(B)/64) + 16) * S + (A b% C). Costs in "
                "parentheses are the costs of those operations on inputs of those lengths. "
                "Like b% itself, the b% terms are based on the lengths of A and C without "
                "their leading zero bytes."
            ),
            "Doc": (
                "A raised to the Bth power modulo C. A, B and C are interpreted as "
                "big-endian unsigned integers limited to 4096 bytes. Fail if C is zero, or "
                "if A and B are both zero."
            ),
            "IntroducedVersion": 14,
            "Groups": ["Byte Array Arithmetic"],
            "Modes": 3,
        }
    )

    # the P384 EC group (value 6) is introduced in AVM 14 for ec_add, ec_scalar_mul,
    # ec_multi_scalar_mul and ec_subgroup_check, it is absent from langspec_v13.json so patch it
    # in, from go-algorand branch fnet6-ec-p384 (fnet6 + go-algorand PR #6707 + a P384 group for
    # the ec_ opcodes, scripts/future_net/start.sh pins the commit). PR #6707 also adds
    # ED25519 (4) and ED25519_Monero (5), which puya does not expose.
    # ec_pairing_check and ec_map_to share the EC enum but do not accept P384, so their ArgEnum is
    # a subset of it
    p384 = {
        "Name": "P384",
        "Doc": (
            "NIST P-384 (secp384r1). Points encoded as 48 byte X followed by 48 byte Y."
            " Not valid for ec_pairing_check or ec_map_to."
        ),
        "ByteEncoding": 6,
        "Version": 14,
    }
    for op_name, p384_cost in {
        "ec_add": "1000",
        "ec_scalar_mul": "16100",
        "ec_multi_scalar_mul": "500 + 15800 per 48 bytes of B",
        "ec_subgroup_check": "50",
    }.items():
        op = ops[op_name]
        op["ArgEnum"].append(p384["Name"])
        op["ArgDetails"].append(dict(p384))
        op["DocCost"] += f"; P384={p384_cost}"
    for op_name in ("ec_pairing_check", "ec_map_to"):
        ops[op_name]["ArgEnumIsSubset"] = True
    # P384 scalars are wider than the other curves', so the sizes these two ops document change,
    # the wording is that of the AVM v14 langspec
    _patch_doc_extra(
        ops["ec_scalar_mul"],
        "Fails if B exceeds 32 bytes.",
        "Fails if B exceeds the group's scalar size, which is 32 bytes, or 48 bytes for `P384`"
        " (starting at v14).",
    )
    _patch_doc_extra(
        ops["ec_multi_scalar_mul"],
        "must all be exactly 32 bytes long.",
        "must all be exactly the group's scalar size long: 32 bytes, or 48 bytes for `P384`"
        " (starting at v14).",
    )


def _patch_doc_extra(op: dict[str, typing.Any], current: str, new: str) -> None:
    assert op["DocExtra"].count(current) == 1, f"Expected {current!r} in the docs of {op['Name']}"
    op["DocExtra"] = op["DocExtra"].replace(current, new)


def _patch_arg_enum_type(
    op: dict[str, typing.Any], immediate: str, current_type: str, new_type: str
) -> None:
    matches = [d for d in op["ArgDetails"] if d["Name"] == immediate]
    assert matches, f"Expected {immediate} arg enum for {op['Name']}"
    (detail,) = matches
    assert detail["Type"] == current_type, f"Expected {immediate} to be {current_type}"
    detail["Type"] = new_type


def _patch_arg_type(
    ops: dict[str, typing.Any], op_name: str, arg_index: int, current_type: str, new_type: str
) -> None:
    op_args = ops[op_name]["Args"]
    assert (
        op_args[arg_index] == current_type
    ), f"Expected {op_name} arg {arg_index} to be {current_type}"
    op_args[arg_index] = new_type


def _patch_return_type(
    ops: dict[str, typing.Any], op_name: str, return_index: int, current_type: str, new_type: str
) -> None:
    returns = ops[op_name]["Returns"]
    assert (
        returns[return_index] == current_type
    ), f"Expected {op_name} return {return_index} to be {current_type}"
    returns[return_index] = new_type


def create_indexed_enum(op: Operation) -> list[ArgEnum]:
    enum_details = op["ArgDetails"]
    assert len(enum_details) == len(op["ArgEnum"]), f"ArgDetails mismatch for {op['Name']}"
    # ArgEnumTypes and ArgDetails.Type are only present when the enum value
    # determines a stack type
    typed = "ArgEnumTypes" in op

    result = list[ArgEnum]()
    for detail in enum_details:
        stack_type = StackType(detail["Type"]) if typed else None
        enum_value = ArgEnum(
            name=detail["Name"],
            doc=detail["Doc"] or None,
            stack_type=stack_type,
            mode=_map_enum_mode(op["Modes"], detail.get("Modes", 0)),
            value=detail["ByteEncoding"],
            min_avm_version=detail.get("Version", op["IntroducedVersion"]),
        )
        result.append(enum_value)
    return result


def _map_enum_mode(op_mode: int, arg_mode: int = 0) -> RunMode:
    mode = arg_mode or op_mode
    match mode:
        case 1:
            return RunMode.sig
        case 2:
            return RunMode.app
        case 3:
            return RunMode.any
        case _:
            raise ValueError("Unexpected run mode")


def transform_encoding(value: str) -> ImmediateKind:
    match value:
        case "uint8":
            result = ImmediateKind.uint8
        case "int8":
            result = ImmediateKind.int8
        case "int16 (big-endian)":
            result = ImmediateKind.label
        case "varuint":
            result = ImmediateKind.varuint
        case "varuint length, bytes":
            result = ImmediateKind.bytes
        case "varuint count, [varuint ...]":
            result = ImmediateKind.varuint_array
        case "varuint count, [varuint length, bytes ...]":
            result = ImmediateKind.bytes_array
        case "varuint count, [int16 (big-endian) ...]":
            result = ImmediateKind.label_array
        case _:
            raise ValueError(f"Unknown Encoding: {value}")
    return result


def transform_stack_args(op: Operation) -> list[StackValue]:
    result = list[StackValue]()
    args = op.get("Args", [])
    assert len(args) <= len(STACK_INPUT_NAMES), f"More args than expected for {op['Name']}"
    for index, arg_type in enumerate(op.get("Args", [])):
        name = STACK_INPUT_NAMES[index]
        stack_type = StackType(arg_type)
        result.append(StackValue(name=name, stack_type=stack_type))
    return result


def transform_immediates(
    arg_enums: dict[str, list[ArgEnum]],
    algorand_ops: dict[str, Operation],
    op: Operation,
) -> list[Immediate]:
    op_name = op["Name"]
    result = list[Immediate]()
    for immediate in op.get("ImmediateNote", []):
        arg_enum_reference = immediate.get("Reference")
        arg_enum_values: list[str] | None = None
        if arg_enum_reference is not None:
            arg_enum = op.get("ArgEnum")
            if op.get("ArgEnumIsSubset"):
                # the shared enum must come from an op that accepts all of its values
                assert (
                    arg_enum_reference in arg_enums
                ), f"Expected {arg_enum_reference} to be defined before {op_name}"
                assert arg_enum, f"Expected enum for {op_name}"
                values = {e.name: e for e in arg_enums[arg_enum_reference]}
                subset = create_indexed_enum(op)
                assert all(
                    values.get(e.name) == e for e in subset
                ), f"Arg Enum of {op_name} is not a subset of {arg_enum_reference}"
                assert len(subset) < len(values), f"Arg Enum of {op_name} is not a subset"
                arg_enum_values = [e.name for e in subset]
            else:
                if arg_enum_reference not in arg_enums:
                    try:
                        enum_op = algorand_ops[arg_enum_reference]
                    except KeyError:
                        enum_op = op
                    assert arg_enum, f"Expected enum for {op_name}"
                    arg_enums[arg_enum_reference] = create_indexed_enum(enum_op)

                if arg_enum is not None:
                    assert len(arg_enum) == len(
                        arg_enums[arg_enum_reference]
                    ), f"Arg Enum lengths don't match for {op_name}"

        modifies_stack_input: int | None = None
        modifies_stack_output: int | None = None

        if arg_enum_reference and any(a.stack_type for a in arg_enums[arg_enum_reference]):
            assert all(a.stack_type for a in arg_enums[arg_enum_reference])
            if op.get("ArgEnumIsInput"):
                modifies_stack_input = 0
            else:
                modifies_stack_output = 0

        result.append(
            Immediate(
                name=immediate["Name"],
                immediate_type=(
                    transform_encoding(immediate["Encoding"])
                    if arg_enum_reference is None
                    else ImmediateKind.arg_enum
                ),
                modifies_stack_input=modifies_stack_input,
                modifies_stack_output=modifies_stack_output,
                arg_enum=arg_enum_reference,
                doc=immediate["Comment"],
                arg_enum_values=arg_enum_values,
            )
        )
    return result


def transform_returns(op: Operation) -> list[StackValue]:
    try:
        returns = op["Returns"]
    except KeyError:
        return []
    num_returns = len(returns)
    if num_returns <= len(STACK_OUTPUT_NAMES_FEW):
        return_argument_names = STACK_OUTPUT_NAMES_FEW
    elif num_returns <= len(STACK_OUTPUT_NAMES_MANY):
        return_argument_names = STACK_OUTPUT_NAMES_MANY
    else:
        raise AssertionError(f"More returns than expected for {op['Name']}")
    return [
        StackValue(
            name=name,
            stack_type=StackType(return_type),
        )
        for name, return_type in zip(return_argument_names, returns, strict=False)
    ]


def transform_doc(op: Operation) -> list[str]:
    doc = op["Doc"].splitlines()

    doc_extra = op.get("DocExtra")
    if doc_extra:
        doc.extend(doc_extra.splitlines())
    return doc


def get_immediate_encoded_size(immediate: Immediate) -> int:
    match immediate.immediate_type:
        case ImmediateKind.uint8 | ImmediateKind.int8 | ImmediateKind.arg_enum:
            return 1
        case ImmediateKind.label:
            return 2
        case ImmediateKind():
            return 0
        case _:
            raise ValueError(f"Cannot determine size of {immediate.immediate_type}")


def transform_cost(op: Operation) -> Cost:
    algorand_cost = op["DocCost"]
    cost = Cost(value=None, doc=algorand_cost)
    with contextlib.suppress(ValueError):
        cost.value = int(algorand_cost)

    return cost


def transform_spec(lang_spec: AlgorandLanguageSpec) -> LanguageSpec:
    result = LanguageSpec()
    arg_enums = result.arg_enums
    algorand_ops = {o["Name"]: o for o in sorted(lang_spec["Ops"], key=lambda x: x["Name"])}
    for op_name, algorand_op in algorand_ops.items():
        opcode = algorand_op["Opcode"]
        if isinstance(opcode, list):
            code, sub_code = opcode[0], opcode[1]
        else:
            code, sub_code = opcode, None
        op = Op(
            name=op_name,
            code=code,
            sub_code=sub_code,
            size=algorand_op["Size"],
            doc=transform_doc(algorand_op),
            cost=transform_cost(algorand_op),
            min_avm_version=algorand_op["IntroducedVersion"],
            groups=algorand_op["Groups"],
            immediate_args=transform_immediates(arg_enums, algorand_ops, algorand_op),
            stack_inputs=transform_stack_args(algorand_op),
            stack_outputs=transform_returns(algorand_op),
            halts=algorand_op.get("Halts", False),
            mode=_map_enum_mode(algorand_op["Modes"]),
            max_avm_version=algorand_op.get("MaxVersion"),
        )
        validate_op(result, op)
        result.ops[op.name] = op
    return result


def validate_op(lang_spec: LanguageSpec, op: Op) -> None:
    assert (
        op.max_avm_version is None or op.max_avm_version >= op.min_avm_version
    ), f"Max AVM version of {op.name} is before its min AVM version"

    # validate op size
    if op.name in VARIABLE_SIZE_OPCODES:
        assert op.size == 0, f"Expected variable size op {op.name} to have size 0"
    else:
        instruction_size = 1 if op.sub_code is None else 2  # prefix byte + sub-opcode byte
        expected_size = (
            sum([get_immediate_encoded_size(a) for a in op.immediate_args]) + instruction_size
        )
        assert (
            op.size == expected_size
        ), f"Unexpected size for specified immediate args for {op.name}"

    # validate immediate modifiers
    for immediate in op.immediate_args:
        if immediate.immediate_type == ImmediateKind.arg_enum:
            assert immediate.arg_enum in lang_spec.arg_enums
            if immediate.arg_enum_values is not None:
                enum_names = {e.name for e in lang_spec.arg_enums[immediate.arg_enum]}
                assert set(immediate.arg_enum_values) < enum_names, (
                    f"Immediate for {op.name} accepts values that are not"
                    f" a subset of {immediate.arg_enum}"
                )
            if immediate.modifies_stack_input is not None:
                assert immediate.modifies_stack_input < len(op.stack_inputs), (
                    f"Immediate for {op.name} references stack input "
                    f"that does not exist {immediate.modifies_stack_input}"
                )
            if immediate.modifies_stack_output is not None:
                assert immediate.modifies_stack_output < len(op.stack_outputs), (
                    f"Immediate for {op.name} references stack output "
                    f"that does not exist {immediate.modifies_stack_output}"
                )
        else:
            assert not immediate.arg_enum
            assert immediate.arg_enum_values is None
            assert not immediate.modifies_stack_input
            assert not immediate.modifies_stack_output


def main() -> None:
    vcs_root = Path(__file__).parent.parent
    spec_path = vcs_root / "langspec.json"

    output_path = vcs_root / "langspec.puya.json"
    logger.info(f"Transforming {spec_path} to {output_path}")

    lang_spec_json = json.loads(spec_path.read_text(encoding="utf-8"))
    _patch_lang_spec(lang_spec_json)
    lang_spec = typing.cast("AlgorandLanguageSpec", lang_spec_json)

    puya_spec = transform_spec(lang_spec)
    puya_json = json.dumps(puya_spec.to_json(), indent=4)
    output_path.write_text(puya_json, encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()

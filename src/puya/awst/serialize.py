import decimal
import enum
import functools
import typing
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from cattrs.literals import is_literal_containing_enums
from cattrs.preconf.json import JsonConverter, make_converter
from cattrs.strategies import configure_tagged_union, include_subclasses
from immutabledict import immutabledict

from puya import log
from puya.awst import nodes, txn_fields, wtypes
from puya.awst.pseudo_ops import PseudoOp
from puya.errors import InternalError, PuyaError

logger = log.get_logger(__name__)

ID_KEY = "_$%!#ID"
REF_KEY = "_$%!#REF"


def _unstructure_optional_enum_literal(value: object) -> object:
    if value is None:
        return None
    if not isinstance(value, enum.Enum):
        raise TypeError("expected enum value")
    return value.value


def _resolve_json_references_inplace(obj: object) -> None:
    definitions: dict[int, dict[str, object]] = {}
    visited_nodes: set[int]

    def gather_definitions(v: object) -> None:
        if id(v) in visited_nodes:
            return
        visited_nodes.add(id(v))

        if isinstance(v, dict):
            id_key = v.get(ID_KEY)
            if id_key is not None:
                assert id_key not in definitions, f"{id_key} was defined multiple times"
                definitions[id_key] = v
                del v[ID_KEY]
            for child in v.values():
                gather_definitions(child)
        if isinstance(v, list):
            for child in v:
                gather_definitions(child)

    def replace_references(
        v: object,
    ) -> tuple[Literal[True], object] | tuple[Literal[False], None]:
        already_visited = id(v) in visited_nodes
        visited_nodes.add(id(v))

        if isinstance(v, dict):
            ref_key = v.get(REF_KEY)
            if ref_key is not None:
                assert ref_key in definitions, f"{ref_key} was not defined"
                return True, definitions[ref_key]
            if already_visited:
                return False, None

            keys = v.keys()
            for k in keys:
                should_update, new_field_value = replace_references(v[k])
                if should_update:
                    v[k] = new_field_value

        if isinstance(v, list):
            if already_visited:
                return False, None

            length = len(v)
            for i in range(length):
                should_update, new_field_value = replace_references(v[i])
                if should_update:
                    v[i] = new_field_value

        return False, None

    visited_nodes = set()
    gather_definitions(obj)
    visited_nodes = set()
    replace_references(obj)


@functools.cache
def get_converter() -> JsonConverter:
    converter = make_converter(detailed_validation=False)

    # literals with optional enum
    converter.register_unstructure_hook_factory(
        is_literal_containing_enums, lambda _: _unstructure_optional_enum_literal
    )

    # TxnField, PuyaLibFunction and PseudoOp as name
    for enum_type in (txn_fields.TxnField, nodes.PuyaLibFunction, PseudoOp, log.LogLevel):
        converter.register_unstructure_hook(enum_type, lambda v: v.name)
        converter.register_structure_hook(enum_type, lambda v, t: t[v])

    # decimals as str
    converter.register_unstructure_hook(decimal.Decimal, str)
    converter.register_structure_hook(decimal.Decimal, lambda v, _: decimal.Decimal(v))

    @functools.cache
    def cached_path(value: str | None, _: object) -> Path | None:
        if value is None:
            return None
        return Path(value)

    converter.register_structure_hook(Path, cached_path)

    # nodes.Switch has a mapping of Expression -> Block
    # which can't be serialized with that structure as a JSON object
    # need to convert into a list of pairs instead
    def is_switch_cases(typ: object) -> bool:
        if typing.get_origin(typ) is Mapping:
            args = typing.get_args(typ)
            return args == (nodes.Expression, nodes.Block)
        return False

    def unstructure_switch_cases(value: Mapping[nodes.Expression, nodes.Block]) -> object:
        return converter.unstructure(value.items(), list[tuple[nodes.Expression, nodes.Block]])

    def structure_switch_cases(value: object, _: type) -> object:
        items = converter.structure(value, list[tuple[nodes.Expression, nodes.Block]])
        return immutabledict(items)

    converter.register_unstructure_hook_func(is_switch_cases, unstructure_switch_cases)
    converter.register_structure_hook_func(is_switch_cases, structure_switch_cases)

    # register AWST types and unions, order is important to ensure correct configuration
    union_strategy = configure_tagged_union
    include_subclasses(wtypes.WType, converter, union_strategy=union_strategy)
    union_strategy(nodes.SubroutineTarget, converter)
    union_strategy(
        wtypes.ARC4DynamicArray | wtypes.ARC4StaticArray | wtypes.ReferenceArray,
        converter,
    )
    include_subclasses(nodes.Expression, converter, union_strategy=union_strategy)
    union_strategy(nodes.Lvalue, converter)
    union_strategy(nodes.StorageExpression, converter)
    union_strategy(nodes.CompileTimeConstantExpression, converter)
    include_subclasses(nodes.Statement, converter, union_strategy=union_strategy)
    include_subclasses(nodes.RootNode, converter, union_strategy=union_strategy)

    structure_method = converter.structure

    @functools.wraps(structure_method)
    def wrapped_structure[T](obj: object, cl: type[T]) -> T:
        try:
            _resolve_json_references_inplace(obj)

            # ignore DeprecationWarning while structuring
            with warnings.catch_warnings(action="ignore", category=DeprecationWarning):
                return structure_method(obj, cl)
        except PuyaError:
            raise
        except (ValueError, TypeError) as err:
            raise InternalError(
                f"invalid value encountered during deserialization: {err}"
            ) from err
        except Exception as err:
            raise InternalError(f"deserialization failed: {err}") from err

    converter.structure = wrapped_structure  # type: ignore[method-assign,assignment]

    return converter


def awst_to_json(awst: nodes.AWST) -> str:
    return get_converter().dumps(awst, indent=4)


def awst_from_json(json: str) -> nodes.AWST:
    return get_converter().loads(json, nodes.AWST)  # type: ignore[type-abstract]


def source_annotations_to_json(sources_by_path: Mapping[Path, Sequence[str] | None]) -> str:
    return get_converter().dumps(sources_by_path, indent=4)


def source_annotations_from_json(json: str) -> dict[Path, list[str] | None]:
    return get_converter().loads(json, dict[Path, list[str] | None])

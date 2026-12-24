import typing
from collections.abc import Callable, Iterable, Sequence, Set

import attrs

from puya import log
from puya.algo_constants import MAX_BYTES_LENGTH
from puya.errors import InternalError
from puya.ir import encodings, models
from puya.ir._puya_lib import PuyaLibIR
from puya.ir.avm_ops import AVMOp
from puya.ir.encodings import ArrayEncoding, BoolEncoding, Encoding, TupleEncoding
from puya.ir.mutating_register_context import MutatingRegisterContext
from puya.ir.op_utils import OpFactory
from puya.ir.optimize._call_graph import CallGraph
from puya.ir.optimize.context import IROptimizationContext
from puya.ir.optimize.dead_code_elimination import SIDE_EFFECT_FREE_AVM_OPS
from puya.ir.types_ import EncodedType, PrimitiveIRType
from puya.ir.visitor import NoOpIRVisitor
from puya.parse import SourceLocation, sequential_source_locations_merge
from puya.utils import bits_to_bytes

logger = log.get_logger(__name__)


def replace_aggregate_box_ops(
    context: IROptimizationContext, subroutine: models.Subroutine
) -> bool:
    aggregates = _AggregateCollector(box_modifying_subroutines=context.box_modifying_subroutines)
    for block in subroutine.body:
        aggregates.block_ops[block] = block.ops.copy()
        for index, block_op in enumerate(block.ops):
            aggregates.positions[block_op] = (block, index)
        for op in block.all_ops:
            op.accept(aggregates)
    aggregates.resolve_copies()
    # all optimizations involve a box read, so exit if none were found
    if not aggregates.box_reads:
        return False
    # also exit early if none of the nodes we modify were found
    if not (
        aggregates.has_box_write
        or aggregates.extract_values
        or aggregates.intrinsic_reads
        or aggregates.intrinsic_lens
        or aggregates.has_array_length
    ):
        return False
    replacer = _AddInplaceBoxReadWritesVisitor(
        temp_prefix="box",
        aggregates=aggregates,
        subroutine=subroutine,
        embedded_funcs=context.embedded_funcs,
    )
    for block in subroutine.body:
        replacer.visit_block(block)
    return replacer.modified


@attrs.define(kw_only=True)
class _AggregateCollector(NoOpIRVisitor[None]):
    aggregate_mutations: dict[
        models.Value, models.ReplaceValue | models.ArrayPop | models.ArrayConcat
    ] = attrs.field(factory=dict)
    extract_values: dict[models.Value, models.ExtractValue] = attrs.field(factory=dict)
    intrinsic_reads: dict[models.Value, models.Intrinsic] = attrs.field(factory=dict)
    intrinsic_lens: dict[models.Value, models.Intrinsic] = attrs.field(factory=dict)
    box_reads: dict[models.Value, models.BoxRead] = attrs.field(factory=dict)
    box_read_ops: dict[models.Value, models.Assignment] = attrs.field(factory=dict)
    copies: dict[models.Register, models.Register] = attrs.field(factory=dict)
    positions: dict[models.Op, tuple[models.BasicBlock, int]] = attrs.field(factory=dict)
    """position of each op in the original IR"""
    block_ops: dict[models.BasicBlock, list[models.Op]] = attrs.field(factory=dict)
    """ops of each block in the original IR"""
    box_modifying_subroutines: Set[str]
    _assignment: models.Assignment | None = None
    _target: models.Register | None = None
    has_array_length: bool = False
    has_box_write: bool = False

    @typing.override
    def visit_assignment(self, ass: models.Assignment) -> None:
        try:
            (self._target,) = ass.targets
        except ValueError:
            return
        if isinstance(ass.source, models.Register):
            self.copies[self._target] = ass.source
        self._assignment = ass
        ass.source.accept(self)
        self._assignment = None
        self._target = None

    def resolve_copies(self) -> None:
        """Treat copies of values as the values themselves"""
        mappings: Sequence[dict[models.Value, typing.Any]] = (
            self.aggregate_mutations,
            self.extract_values,
            self.box_reads,
            self.box_read_ops,
        )
        modified = True
        while modified:
            modified = False
            for target, source in self.copies.items():
                for mapping in mappings:
                    if target not in mapping and source in mapping:
                        mapping[target] = mapping[source]
                        modified = True

    def is_box_unchanged_between(self, read_value: models.Value, use: models.Op) -> bool:
        """
        Checks no op on any path from the box read of read_value to use could modify a box,
        in which case reading directly from the box at use is equivalent to using the read value.
        Paths that pass through the box read again don't need to be considered, as the box
        is read again.
        """
        read_block, read_index = self.positions[self.box_read_ops[read_value]]
        use_block, use_index = self.positions[use]
        if read_block is use_block and read_index < use_index:
            between = self.block_ops[read_block][read_index + 1 : use_index]
        else:
            after_read = _reachable(read_block.successors, lambda b: b.successors, read_block)
            before_use = _reachable(use_block.predecessors, lambda b: b.predecessors, read_block)
            between = self.block_ops[read_block][read_index + 1 :]
            for block in after_read & before_use:
                if block is not use_block:
                    between.extend(self.block_ops[block])
            # the use block is only fully between if it is part of a cycle not containing the
            # read, otherwise only the ops before the use are between
            use_block_ops = self.block_ops[use_block]
            between.extend(use_block_ops if use_block in before_use else use_block_ops[:use_index])
        return all(_cannot_modify_boxes(op, self.box_modifying_subroutines) for op in between)

    @typing.override
    def visit_array_length(self, read: models.ArrayLength) -> None:
        self.has_array_length = True

    @typing.override
    def visit_box_write(self, write: models.BoxWrite) -> None:
        self.has_box_write = True

    @typing.override
    def visit_replace_value(self, write: models.ReplaceValue) -> None:
        if self._target:
            self.aggregate_mutations[self._target] = write

    @typing.override
    def visit_array_pop(self, pop: models.ArrayPop) -> None:
        if self._target:
            self.aggregate_mutations[self._target] = pop

    @typing.override
    def visit_array_concat(self, concat: models.ArrayConcat) -> None:
        if self._target:
            self.aggregate_mutations[self._target] = concat

    @typing.override
    def visit_extract_value(self, read: models.ExtractValue) -> None:
        if self._target:
            self.extract_values[self._target] = read

    @typing.override
    def visit_box_read(self, read: models.BoxRead) -> None:
        if self._target and self._assignment:
            self.box_reads[self._target] = read
            self.box_read_ops[self._target] = self._assignment

    @typing.override
    def visit_intrinsic_op(self, intrinsic: models.Intrinsic) -> None:
        if _is_box_read_intrinsic_op(intrinsic):
            self.intrinsic_reads[intrinsic.args[0]] = intrinsic
        elif _is_box_len_intrinsic_op(intrinsic):
            self.intrinsic_lens[intrinsic.args[0]] = intrinsic
        else:
            return


def _is_box_read_intrinsic_op(intrinsic: models.Intrinsic) -> bool:
    match intrinsic.op, intrinsic.immediates:
        case (AVMOp.extract3 | AVMOp.substring3, []):
            return True
        case (AVMOp.extract, [int(), int(l)]) if l > 0:
            return True
        case _:
            return False


def _is_box_len_intrinsic_op(intrinsic: models.Intrinsic) -> bool:
    return intrinsic.op is AVMOp.len_


@attrs.frozen
class _TupleOffsets:
    update_relative_offsets: list[int]
    offset_delta: int
    offset_delta_is_element_offset: bool


@attrs.define
class _AddInplaceBoxReadWritesVisitor(MutatingRegisterContext):
    """
    Optimises BoxRead and BoxWrite ops into box operations that operate directly on a box's
    content without loading it into a register.
    This allows having data types in boxes whose size exceed the AVM stack limit (4k)

    Currently, will optimise fixed size types or a dynamic array of fixed size elements
    """

    aggregates: _AggregateCollector
    modified: bool = False
    _current_op: models.Op | None = None

    @typing.override
    def visit_assignment(self, ass: models.Assignment) -> None:
        self._current_op = ass
        super().visit_assignment(ass)
        self._current_op = None

    def _is_box_unchanged(self, read_value: models.Value, use: models.Op | None) -> bool:
        assert use is not None, "expected use to be an op"
        return self.aggregates.is_box_unchanged_between(read_value, use)

    def visit_array_length(self, length: models.ArrayLength) -> models.ValueProvider | None:
        if not length.array_encoding.length_header:
            return None

        # look through extract values to find underlying box read
        base = length.base
        maybe_extract_value = None
        try:
            maybe_extract_value = self.aggregates.extract_values[base]
        except KeyError:
            maybe_box_register = base
            extract_location = None
        else:
            maybe_box_register = maybe_extract_value.base
            extract_location = maybe_extract_value.source_location

        try:
            box_read = self.aggregates.box_reads[maybe_box_register]
        except KeyError:
            return None
        if not self._is_box_unchanged(maybe_box_register, self._current_op):
            return None

        loc = sequential_source_locations_merge(
            (length.source_location, extract_location, box_read.source_location)
        )

        factory = OpFactory(self, loc)
        if not maybe_extract_value:
            offset: models.Value | int = 0
        else:
            fixed_offset = _get_fixed_byte_offset(
                factory,
                box_key=box_read.key,
                encoding=maybe_extract_value.base_type.encoding,
                indexes=maybe_extract_value.indexes,
                stop_at_valid_stack_value=False,
            )
            offset = fixed_offset.offset
        return factory.box_extract_u16(box_read.key, offset)

    def visit_extract_value(self, read: models.ExtractValue) -> models.ValueProvider | None:
        # find box read
        try:
            box_read = self.aggregates.box_reads[read.base]
        except KeyError:
            return None
        if not self._is_box_unchanged(read.base, self._current_op):
            return None

        aggregate_encoding = read.base_type.encoding
        # box_extract is only required if the aggregate doesn't fit on the stack or aggregate
        # is dynamic
        if (
            aggregate_encoding.is_fixed
            and aggregate_encoding.checked_num_bytes <= MAX_BYTES_LENGTH
        ):
            return None
        # TODO: there are more scenarios where it can be more efficient e.g.
        #       a box_extract with constant offsets can be more efficient if it also eliminates
        #       the exists assertion, however this requires knowledge of other consumers of the
        #       box read

        merged_loc = sequential_source_locations_merge(
            (read.source_location, box_read.source_location)
        )

        final_encoding = _get_element_encoding(
            aggregate_encoding, read.indexes, read.source_location
        )
        factory = OpFactory(self, merged_loc)
        if final_encoding.is_fixed:
            new_read = _combine_box_read_and_extract_value(factory, box_read.key, read)
        elif _is_dynamic_array_fixed_element(final_encoding):
            new_read = _combine_box_read_and_dynamic_array_read(factory, box_read.key, read)
        else:
            # unsupported
            return None

        assert new_read.types == read.types, "expected replacement types to match"
        self.modified = True
        logger.debug(
            f"combined BoxRead `{read.base !s} = {box_read!s}`\n"
            f"and ExtractValue `{read!s}`\n"
            f"into {new_read!s}",
            location=merged_loc,
        )
        return new_read

    def visit_intrinsic_op(self, intrinsic: models.Intrinsic) -> models.ValueProvider | None:
        if _is_box_read_intrinsic_op(intrinsic):
            return self._handle_intrinsic_read(intrinsic)
        elif _is_box_len_intrinsic_op(intrinsic):
            return self._handle_intrinsic_len(intrinsic)
        else:
            return None

    def visit_box_write(self, write: models.BoxWrite) -> models.Op | None:
        # see if this box write relates to a mutation we can potentially optimise
        try:
            mutation = self.aggregates.aggregate_mutations[write.value]
        except KeyError:
            return None

        # find corresponding read
        try:
            read_src = self.aggregates.box_reads[mutation.base]
        except KeyError:
            return None

        # can only do an update if the mutation was for a value from the same box
        if write.key != read_src.key:
            return None
        # and the box still contains the read value
        if not self._is_box_unchanged(mutation.base, write):
            return None

        if isinstance(mutation, models.ReplaceValue):
            # TODO: support writing a whole dynamic array
            #       e.g self.box.value.arr = Array[UInt64]()
            if _get_element_encoding(
                mutation.base_type.encoding, mutation.indexes, mutation.source_location
            ).is_fixed:
                return self._combine_box_write_and_replace_value_fixed_size(
                    write, mutation, read_src
                )

            if (
                (array_mutation := self.aggregates.aggregate_mutations.get(mutation.value))
                and self._is_mutation_of_extracted_value(array_mutation, mutation)
                and _is_dynamic_array_fixed_element(array_mutation.base_type.encoding)
                and (
                    tuple_offsets := _get_tuple_dynamic_offsets(
                        mutation.base_type.encoding, mutation.indexes
                    )
                )
                is not None
            ):
                match array_mutation:
                    # e.g. self.box.value.array_member.pop()
                    case models.ArrayPop():
                        return self._combine_box_write_and_nested_array_pop(
                            write, mutation, array_mutation, read_src, tuple_offsets
                        )
                    # e.g. self.box.value.array_member.extend(some_iterable) OR
                    #      self.box.value.array_member.append(item)
                    case models.ArrayConcat():
                        return self._combine_box_write_and_nested_array_concat(
                            write, mutation, array_mutation, read_src, tuple_offsets
                        )

        base_encoding = mutation.base_type.encoding
        if _is_dynamic_array_fixed_element(base_encoding):
            match mutation:
                case models.ArrayPop():
                    # e.g. self.box.value.pop()
                    return self._combine_box_write_and_array_pop(
                        write, mutation, read_src, base_encoding.element.checked_num_bytes
                    )
                case models.ArrayConcat():
                    # e.g. self.box.value.extend(some_iterable) OR
                    #      self.box.value.append(item)
                    return self._combine_box_write_and_array_concat(
                        write, mutation, read_src, base_encoding.element.checked_num_bytes
                    )
        return None

    def _is_mutation_of_extracted_value(
        self,
        array_mutation: models.ReplaceValue | models.ArrayPop | models.ArrayConcat,
        replace_value: models.ReplaceValue,
    ) -> bool:
        """
        Checks array_mutation is a mutation of the same value that replace_value replaces,
        e.g. self.box.value.array_member.append(item)
        """
        extract = self.aggregates.extract_values.get(array_mutation.base)
        return (
            extract is not None
            and extract.indexes == replace_value.indexes
            and self.aggregates.box_read_ops.get(extract.base)
            is self.aggregates.box_read_ops.get(replace_value.base)
        )

    def _handle_intrinsic_read(self, intrinsic: models.Intrinsic) -> models.ValueProvider | None:
        # find box read
        try:
            box_read = self.aggregates.box_reads[intrinsic.args[0]]
        except KeyError:
            return None
        if not self._is_box_unchanged(intrinsic.args[0], self._current_op or intrinsic):
            return None

        merged_loc = sequential_source_locations_merge(
            (intrinsic.source_location, box_read.source_location)
        )

        factory = OpFactory(self, merged_loc)

        match (intrinsic.op, intrinsic.args, intrinsic.immediates):
            case (AVMOp.extract3, [_, offset, length], []):
                pass
            case (AVMOp.extract, _, [int(offset), int(length)]) if length > 0:
                pass
            case (AVMOp.substring3, [_, offset, end], []):
                length = factory.sub(end, offset, "substring3_length")
            case _:
                raise InternalError("unexpected intrinsic op", merged_loc)

        box_extract = factory.box_extract(
            box_read.key,
            offset,
            length,
            ir_type=intrinsic.types[0],
        )

        self.modified = True
        logger.debug(
            f"combined BoxRead `{intrinsic.args[0] !s} = {box_read!s}`\n"
            f"and Intrinsic `{intrinsic!s}`\n"
            f"into {box_extract!s}",
            location=merged_loc,
        )
        return box_extract

    def _handle_intrinsic_len(self, intrinsic: models.Intrinsic) -> models.ValueProvider | None:
        # find box read
        try:
            box_read = self.aggregates.box_reads[intrinsic.args[0]]
        except KeyError:
            return None
        if not self._is_box_unchanged(intrinsic.args[0], self._current_op or intrinsic):
            return None

        merged_loc = sequential_source_locations_merge(
            (intrinsic.source_location, box_read.source_location)
        )

        get_box_len = models.Intrinsic(
            op=AVMOp.box_len,
            args=[box_read.key],
            types=[PrimitiveIRType.uint64, PrimitiveIRType.bool],
            source_location=merged_loc,
        )

        box_len, exists = self.materialise_value_provider(get_box_len, ("box_len", "exists"))
        # preserve the existence assertion
        OpFactory(self, merged_loc).assert_value(
            exists, error_message=box_read.exists_assertion_message
        )

        self.modified = True
        logger.debug(
            f"combined BoxRead `{intrinsic.args[0] !s} = {box_read!s}`\n"
            f"and Intrinsic `{intrinsic!s}`\n"
            f"into {box_len!s}",
            location=merged_loc,
        )
        return box_len

    def _combine_box_write_and_array_pop(
        self,
        write: models.BoxWrite,
        array_pop: models.ArrayPop,
        read_src: models.BoxRead,
        fixed_element_size: int,
    ) -> models.Op:
        loc = array_pop.source_location
        factory = OpFactory(self, loc)
        pop = _pop_index_from_array_in_place(
            factory,
            fixed_element_size,
            box_key=write.key,
            array_offset=0,
            bit_packed=array_pop.array_encoding.element.is_bit,
        )
        self.modified = True
        logger.debug(
            f"combined `{array_pop.base!s} = {read_src!s}"
            f"; {write.value!s} = {array_pop!s}"
            f"; {write}`"
            f" into `{pop!s}`",
            location=array_pop.source_location,
        )
        return pop

    def _combine_box_write_and_array_concat(
        self,
        write: models.BoxWrite,
        array_concat: models.ArrayConcat,
        read_src: models.BoxRead,
        fixed_element_size: int,
    ) -> models.Op:
        loc = array_concat.source_location
        factory = OpFactory(self, loc)
        concat = _extend_array_in_place(
            factory,
            fixed_element_size,
            box_key=write.key,
            array_offset=0,
            new_items_bytes=array_concat.items,
            new_items_count=array_concat.num_items,
            bit_packed=array_concat.array_encoding.element.is_bit,
            read_step=array_concat.item_encoding.checked_num_bits,
        )
        self.modified = True
        logger.debug(
            f"combined `{array_concat.base!s} = {read_src!s}"
            f"; {write.value!s} = {array_concat!s}"
            f" into `{concat!s}`",
            location=loc,
        )
        return concat

    def _combine_box_write_and_nested_array_pop(
        self,
        write: models.BoxWrite,
        replace_value: models.ReplaceValue,
        mutation: models.ArrayPop,
        read_src: models.BoxRead,
        tuple_offsets: Sequence[_TupleOffsets],
    ) -> models.Op:
        loc = mutation.source_location
        replacement = self._update_tuple_nested_array_offsets(
            box_key=write.key,
            replace_value=replace_value,
            mutation=mutation,
            tuple_offsets=tuple_offsets,
            loc=loc,
        )
        self.modified = True
        logger.debug(
            f"combined `{replace_value.base!s} = {read_src!s}"
            f"; {write.value!s} = {replace_value!s}"
            f"; {replace_value.value!s} = {mutation!s}"
            f"; {write!s}`"
            f" into `{replacement}`",
            location=mutation.source_location,
        )
        return replacement

    def _combine_box_write_and_nested_array_concat(
        self,
        write: models.BoxWrite,
        replace_value: models.ReplaceValue,
        mutation: models.ArrayConcat,
        read_src: models.BoxRead,
        tuple_offsets: Sequence[_TupleOffsets],
    ) -> models.Op:
        """
        Combines a BoxWrite, ReplaceValue and ArrayConcat into operations that work
        directly on the box.
        """
        loc = mutation.source_location
        replacement = self._update_tuple_nested_array_offsets(
            box_key=write.key,
            replace_value=replace_value,
            mutation=mutation,
            tuple_offsets=tuple_offsets,
            loc=loc,
        )
        self.modified = True
        logger.debug(
            f"combined `{replace_value.base!s} = {read_src!s}"
            f"; {write.value!s} = {replace_value!s}"
            f"; {replace_value.value!s} = {mutation!s}"
            f"; {write!s}`"
            f" into `{replacement}`",
            location=mutation.source_location,
        )
        return replacement

    def _update_tuple_nested_array_offsets(
        self,
        box_key: models.Value,
        replace_value: models.ReplaceValue,
        mutation: models.ArrayPop | models.ArrayConcat,
        tuple_offsets: Sequence[_TupleOffsets],
        loc: SourceLocation | None,
    ) -> models.Op:
        """
        When a dynamic array is nested inside a tuple, this will update relevant head pointers
        by the change in the array's encoded byte size to ensure offsets are correct
        after resizing.

        Return the op that replaces the original box write.
        """
        factory = OpFactory(self, loc)
        element_size = mutation.array_encoding.element.checked_num_bytes
        bit_packed = mutation.array_encoding.element.is_bit
        fixed_offset_delta: models.Value | int | None = None
        if not bit_packed:
            fixed_offset_delta = element_size
            if isinstance(mutation, models.ArrayConcat):
                fixed_offset_delta = factory.mul(mutation.num_items, element_size)

        tuple_dynamic_offsets = list[models.Value]()
        box_offset = factory.constant(0)
        for tuple_offset in tuple_offsets:
            for relative_offset in tuple_offset.update_relative_offsets:
                tuple_dynamic_offsets.append(factory.add(box_offset, relative_offset))
            if tuple_offset.offset_delta_is_element_offset:
                box_offset = factory.add(box_offset, tuple_offset.offset_delta)
            else:
                # Calculate the offset that contains the offset to read from the box
                offset_ptr_position = factory.add(box_offset, tuple_offset.offset_delta)
                # Read the actual offset from the box
                element_offset = factory.box_extract_u16(box_key, offset_ptr_position)
                box_offset = factory.add(box_offset, element_offset)
        array_offset = _get_fixed_byte_offset(
            factory,
            box_key=box_key,
            encoding=replace_value.base_type.encoding,
            indexes=replace_value.indexes,
            stop_at_valid_stack_value=False,
        )
        if isinstance(mutation, models.ArrayPop):
            update_offset = PuyaLibIR.box_update_offset_dec
            invoke = _pop_index_from_array_in_place(
                factory,
                element_size,
                box_key=box_key,
                array_offset=array_offset.offset,
                bit_packed=bit_packed,
            )
        else:
            update_offset = PuyaLibIR.box_update_offset_inc
            invoke = _extend_array_in_place(
                factory,
                element_size,
                box_key=box_key,
                array_offset=array_offset.offset,
                new_items_bytes=mutation.items,
                new_items_count=mutation.num_items,
                bit_packed=bit_packed,
                read_step=mutation.item_encoding.checked_num_bits,
            )

        if fixed_offset_delta is not None:
            # the byte delta is known, so update heads before mutating the array
            for offset in tuple_dynamic_offsets:
                self.add_op(factory.invoke(update_offset, [box_key, offset, fixed_offset_delta]))
        elif tuple_dynamic_offsets:
            # bit mutations return the byte delta, so mutate the array before updating heads
            offset_delta = factory.materialise_single(invoke, "offset_delta")
            for offset in tuple_dynamic_offsets[:-1]:
                self.add_op(factory.invoke(update_offset, [box_key, offset, offset_delta]))
            # return the final head update
            return factory.invoke(
                update_offset, [box_key, tuple_dynamic_offsets[-1], offset_delta]
            )
        return invoke

    def _combine_box_write_and_replace_value_fixed_size(
        self, write: models.BoxWrite, replace_value: models.ReplaceValue, read_src: models.BoxRead
    ) -> models.Op:
        merged_loc = sequential_source_locations_merge(
            (replace_value.source_location, write.source_location)
        )
        factory = OpFactory(self, merged_loc)
        # TODO: determine for writes if calculating the offset and asserting indexes
        #       is more efficient than doing N reads & writes
        box_key = write.key
        fixed_offset = _get_fixed_byte_offset(
            factory,
            box_key=box_key,
            encoding=replace_value.base_type.encoding,
            indexes=replace_value.indexes,
            stop_at_valid_stack_value=False,
        )
        if not fixed_offset.remaining_indexes:
            value = replace_value.value
        else:
            # currently only occurs when agg_write.encoding.is_bit
            encoding = fixed_offset.encoding
            extract_ir_type = EncodedType(encoding)
            box_extract = factory.box_extract(
                box_key,
                fixed_offset.offset,
                fixed_offset.encoding.checked_num_bytes,
                ir_type=extract_ir_type,
            )
            assert isinstance(
                encoding, TupleEncoding | ArrayEncoding
            ), "expected aggregate encoding"
            value = factory.materialise_single(
                models.ReplaceValue(
                    base=box_extract,
                    base_type=extract_ir_type,
                    value=replace_value.value,
                    indexes=fixed_offset.remaining_indexes,
                    source_location=merged_loc,
                )
            )
        replace = factory.box_replace(
            box_key, fixed_offset.offset, value, error_message="index out of bounds"
        )
        self.modified = True
        logger.debug(
            f"combined `{replace_value.base!s} = {read_src!s}"
            f"; {write.value!s} = {replace_value!s}"
            f"; {write!s}`"
            f" into `{replace!s}`",
            location=replace.source_location,
        )
        return replace


def _get_element_encoding(
    encoding: encodings.Encoding, indexes: Sequence[int | models.Value], loc: SourceLocation | None
) -> encodings.Encoding:
    """Get the encoding of the final element after following the index path."""
    indexes = list(reversed(indexes))
    while indexes:
        index = indexes.pop()
        if isinstance(encoding, encodings.TupleEncoding) and isinstance(index, int):
            encoding = encoding.elements[index]
        elif isinstance(encoding, encodings.ArrayEncoding):
            encoding = encoding.element
        else:
            raise InternalError("invalid index sequence", loc)
    return encoding


def _get_tuple_dynamic_offsets(
    encoding: encodings.Encoding, indexes: Sequence[models.Value | int]
) -> list[_TupleOffsets] | None:
    """
    Finds all the offsets pointing to head elements that require updating after resizing an array,
    these are all the dynamic tuple members that come after the modified array in its parent tuple,
    and recursively each dynamic member that comes after a modified element.

    Returns None if not a supported scenario
    """
    result = list[_TupleOffsets]()
    indexes = list(reversed(indexes))
    while indexes:
        index = indexes.pop()
        if not (isinstance(encoding, encodings.TupleEncoding) and isinstance(index, int)):
            # nested array updates are not supported
            return None
        # track any other dynamic offsets after the indexed element
        dynamic_indexes = [el_idx for el_idx, el in enumerate(encoding.elements) if el.is_dynamic]
        update_relative_offsets = []
        for el_idx in dynamic_indexes:
            if el_idx > index:
                head_offset = bits_to_bytes(encoding.get_head_bit_offset(el_idx))
                update_relative_offsets.append(head_offset)
        element_encoding = encoding.elements[index]
        if not element_encoding.is_dynamic:
            # because this function is only looking at the index sequence to a dynamic array
            # every element in that sequence should also be dynamic
            # if this isn't true for any reason, return early
            return None
        if index == dynamic_indexes[0]:
            # first dynamic element - use tail offset (statically known)
            offset_delta = bits_to_bytes(encoding.get_head_bit_offset(None))
            offset_delta_is_element_offset = True
        else:
            # Calculate the offset that contains the offset to read from the box
            offset_delta = bits_to_bytes(encoding.get_head_bit_offset(index))
            offset_delta_is_element_offset = False
        result.append(
            _TupleOffsets(
                update_relative_offsets=update_relative_offsets,
                offset_delta=offset_delta,
                offset_delta_is_element_offset=offset_delta_is_element_offset,
            )
        )
        encoding = element_encoding
    return result


def _pop_index_from_array_in_place(
    factory: OpFactory,
    fixed_element_size: int,
    *,
    box_key: models.Value,
    array_offset: models.Value | int,
    bit_packed: bool,
) -> models.InvokeSubroutine:
    if bit_packed:
        return factory.invoke(
            PuyaLibIR.box_dynamic_array_pop_bit,
            [box_key, array_offset],
        )
    return factory.invoke(
        PuyaLibIR.box_dynamic_array_pop_fixed_size,
        [box_key, array_offset, fixed_element_size],
    )


def _extend_array_in_place(
    factory: OpFactory,
    fixed_element_size: int,
    *,
    box_key: models.Value,
    array_offset: models.Value | int,
    new_items_bytes: models.Value,
    new_items_count: models.Value,
    bit_packed: bool,
    read_step: int,
) -> models.InvokeSubroutine:
    if bit_packed:
        # bitpacked bools, so the new items are either also bit packed
        # or a sequence of individually encoded bools
        assert read_step in (1, 8), "expected packed or individually encoded bools"
        return factory.invoke(
            PuyaLibIR.box_dynamic_array_concat_bits,
            [box_key, array_offset, new_items_bytes, new_items_count, read_step],
        )
    return factory.invoke(
        PuyaLibIR.box_dynamic_array_concat_fixed,
        [box_key, array_offset, new_items_bytes, new_items_count, fixed_element_size],
    )


def _combine_box_read_and_extract_value(
    factory: OpFactory,
    box_key: models.Value,
    agg_read: models.ExtractValue,
) -> models.ValueProvider:
    fixed_offset = _get_fixed_byte_offset(
        factory,
        box_key=box_key,
        encoding=agg_read.base_type.encoding,
        indexes=agg_read.indexes,
        stop_at_valid_stack_value=True,
        check_bounds=agg_read.check_bounds,
    )
    encoding_at_offset = fixed_offset.encoding
    extract_ir_type = EncodedType(encoding_at_offset)
    box_extract = factory.box_extract(
        box_key,
        fixed_offset.offset,
        encoding_at_offset.checked_num_bytes,
        ir_type=extract_ir_type,
        error_message="index out of bounds",
    )
    remaining_indexes = fixed_offset.remaining_indexes
    if not remaining_indexes:
        return box_extract

    assert isinstance(
        encoding_at_offset, TupleEncoding | ArrayEncoding
    ), "expected aggregate encoding"
    new_agg_read = models.ExtractValue(
        base=box_extract,
        base_type=extract_ir_type,
        indexes=remaining_indexes,
        check_bounds=agg_read.check_bounds,
        ir_type=agg_read.ir_type,
        source_location=factory.source_location,
    )
    return new_agg_read


def _combine_box_read_and_dynamic_array_read(
    factory: OpFactory,
    box_key: models.Value,
    agg_read: models.ExtractValue,
) -> models.ValueProvider:
    array_offset = _get_fixed_byte_offset(
        factory,
        box_key=box_key,
        encoding=agg_read.base_type.encoding,
        indexes=agg_read.indexes,
        stop_at_valid_stack_value=False,
    )
    array_encoding = array_offset.encoding
    assert isinstance(array_encoding, ArrayEncoding), "expected array encoding"
    assert array_encoding.length_header, "expected dynamic array with length header"
    assert array_encoding.element.is_fixed, "expected fixed size elements"

    # Read array length header (2 bytes at array_offset)
    array_length = factory.box_extract_u16(box_key, array_offset.offset)

    # Calculate total bytes: 2 + array_length * element_size
    element_encoding = array_encoding.element
    if element_encoding.is_bit:
        # bools are bit packed, so round up to the nearest byte
        data_bytes = factory.div_floor(factory.add(array_length, 7), 8, "data_bytes")
    else:
        data_bytes = factory.mul(array_length, element_encoding.checked_num_bytes, "data_bytes")
    total_bytes = factory.add(data_bytes, 2, "total_bytes")

    # Extract the entire array
    return factory.box_extract(
        box_key,
        array_offset.offset,
        total_bytes,
        ir_type=agg_read.ir_type,
    )


@attrs.frozen
class _FixedOffset:
    offset: models.Value
    encoding: Encoding
    remaining_indexes: Sequence[int | models.Value]


def _get_fixed_byte_offset(
    factory: OpFactory,
    *,
    box_key: models.Value,
    encoding: Encoding,
    indexes: Sequence[int | models.Value],
    stop_at_valid_stack_value: bool,
    check_bounds: bool = True,
) -> _FixedOffset:
    box_offset = factory.constant(0)
    return _get_nested_fixed_byte_offset(
        factory,
        box_offset=box_offset,
        box_key=box_key,
        encoding=encoding,
        indexes=indexes,
        stop_at_valid_stack_value=stop_at_valid_stack_value,
        # box may extend past the array, so box_extract alone can't catch out of bounds indexes
        check_array_bounds=check_bounds,
        check_bit_bounds=check_bounds,
    )


def _get_nested_fixed_byte_offset(
    factory: OpFactory,
    *,
    box_offset: models.Value,
    box_key: models.Value,
    encoding: Encoding,
    indexes: Sequence[int | models.Value],
    stop_at_valid_stack_value: bool,
    check_array_bounds: bool,
    check_bit_bounds: bool,
) -> _FixedOffset:
    """
    For a given encoding and index sequence will determine what offset is needed to read
    the final element in the aggregate

    check_array_bounds: check array indexes are within bounds, otherwise rely on box_extract
                        failing if the offset is beyond the end of the box
    check_bit_bounds: check indexes of bit elements are within bounds, as the containing byte
                      may be within the box even when the index is beyond the end of the array
    """
    index, *remaining_indexes = indexes

    if isinstance(encoding, TupleEncoding) and isinstance(index, int):
        index_encoding = encoding.elements[index]
        # stop if element is a bit, as that can't be extracted directly
        if index_encoding.is_bit:
            index_bits_offset = encoding.get_head_bit_offset(index)
            return _get_fixed_byte_offset_from_bit_offset(factory, box_offset, index_bits_offset)
        element_offset = _get_tuple_element_byte_offset(
            factory, box_offset=box_offset, box_key=box_key, encoding=encoding, index=index
        )
        # if not already checking array bounds, only need to start if there is trailing data
        check_array_bounds = check_array_bounds or _has_trailing_data(encoding, index)
    elif isinstance(encoding, ArrayEncoding):
        index_encoding = encoding.element
        if check_array_bounds or (check_bit_bounds and index_encoding.is_bit):
            _assert_index_is_in_array_bounds(factory, encoding, box_key, box_offset, index)
        if encoding.length_header:
            box_offset = factory.add(box_offset, 2)
        # stop if element is a bit, as that can't be extracted directly
        if index_encoding.is_bit:
            return _get_fixed_byte_offset_from_bit_offset(factory, box_offset, index)
        element_offset = _get_array_element_byte_offset(
            factory, box_offset=box_offset, box_key=box_key, encoding=encoding, index=index
        )
        # always need to check array bounds after the first array read
        check_array_bounds = True
    else:
        raise InternalError("invalid aggregate encoding and index")

    offset = factory.add(box_offset, element_offset, "offset")
    if (not remaining_indexes) or (
        # exit loop if the resulting value can fit on stack
        # generally more optimizations are possible the sooner a value is read
        stop_at_valid_stack_value
        and index_encoding.is_fixed
        and index_encoding.checked_num_bytes <= MAX_BYTES_LENGTH
    ):
        return _FixedOffset(
            offset=offset, encoding=index_encoding, remaining_indexes=remaining_indexes
        )
    else:
        return _get_nested_fixed_byte_offset(
            factory,
            box_offset=offset,
            box_key=box_key,
            encoding=index_encoding,
            indexes=remaining_indexes,
            stop_at_valid_stack_value=stop_at_valid_stack_value,
            check_array_bounds=check_array_bounds,
            check_bit_bounds=check_bit_bounds,
        )


def _has_trailing_data(encoding: TupleEncoding, index: int) -> bool:
    # if we aren't reading the last item of a tuple
    # then any following array read will need a bounds check
    if encoding.is_fixed:
        # for fixed encodings only the last element has no trailing data
        return index < (len(encoding.elements) - 1)
    # dynamic encodings have a tail portion
    # an element would only have no trailing data if it was the last part of the tail
    # and was made up of fixed size elements,
    # therefore, if index_element is the last dynamic element and is a dynamic array
    # with a fixed sized element, then it has no trailing data
    index_encoding = encoding.elements[index]
    if not (isinstance(index_encoding, ArrayEncoding) and index_encoding.size is None):
        return True
    if index_encoding.element.is_dynamic:
        return True
    return any(element.is_dynamic for element in encoding.elements[index + 1 :])


def _get_tuple_element_byte_offset(
    factory: OpFactory,
    *,
    box_offset: models.Value,
    box_key: models.Value,
    encoding: TupleEncoding,
    index: int,
) -> int | models.Value:
    index_head_offset = bits_to_bytes(encoding.get_head_bit_offset(index))
    if encoding.elements[index].is_fixed:
        return index_head_offset
    elif all(element.is_fixed for element in encoding.elements[:index]):
        # first dynamic index is always at the start of the tail
        tail_bit_offset = encoding.get_head_bit_offset(None)
        return bits_to_bytes(tail_bit_offset)
    else:
        element_offset_offset = factory.add(box_offset, index_head_offset)
        return factory.box_extract_u16(box_key, element_offset_offset)


def _get_array_element_byte_offset(
    factory: OpFactory,
    *,
    box_offset: models.Value,
    box_key: models.Value,
    encoding: ArrayEncoding,
    index: int | models.Value,
) -> models.Value:
    fixed_element_size = encoding.element.num_bytes
    if fixed_element_size is not None:
        return factory.mul(index, fixed_element_size, "element_offset")
    else:
        index_offset = factory.mul(2, index)
        # the offset into head from the start of this element that contains the data offset
        box_absolute_offset_offset = factory.add(box_offset, index_offset)
        return factory.box_extract_u16(box_key, box_absolute_offset_offset)


def _get_fixed_byte_offset_from_bit_offset(
    factory: OpFactory, box_offset: models.Value, element_bit_offset: models.Value | int
) -> _FixedOffset:
    # to read a bit from a box some shenanigans are required
    # 1.) determine which byte the bit resides in
    # 2.) extract that byte
    # 3.) then use get_bit/set_bit to read from the byte

    element_byte_offset = factory.div_floor(element_bit_offset, 8, "element_byte_offset")
    byte_containing_bit_offset = factory.add(
        box_offset, element_byte_offset, "byte_containing_bit_offset"
    )
    bit_index = factory.mod(element_bit_offset, 8, "element_bit_offset")

    return _FixedOffset(
        # offset now points to the byte containing the desired bit
        offset=byte_containing_bit_offset,
        # pretend the byte is just a fixed array of bit packed bools
        encoding=ArrayEncoding.fixed(element=BoolEncoding(), size=8),
        # provide the calculated bit_index as the only remaining index
        remaining_indexes=[bit_index],
    )


def _assert_index_is_in_array_bounds(
    factory: OpFactory,
    encoding: ArrayEncoding,
    box_key: models.Value,
    box_offset: models.Value,
    index: models.Value | int,
) -> None:
    if encoding.length_header:
        size: models.Value | int = factory.box_extract_u16(box_key, box_offset)
    else:
        assert encoding.size is not None, "expected fixed size array"
        size = encoding.size
    index_ok = factory.lt(index, size, "index_ok")
    factory.assert_value(index_ok, error_message="index out of bounds")


def _is_dynamic_array_fixed_element(
    encoding: encodings.Encoding,
) -> typing.TypeGuard[encodings.ArrayEncoding]:
    if not isinstance(encoding, encodings.ArrayEncoding):
        return False
    return encoding.length_header and encoding.element.is_fixed


# ops that can't modify any box
_BOX_PRESERVING_OPS: typing.Final = frozenset(
    (
        *SIDE_EFFECT_FREE_AVM_OPS,
        # reads of another app's boxes
        # TODO: should we include these into SIDE_EFFECT_FREE_AVM_OPS?
        AVMOp.app_box_extract,
        AVMOp.app_box_get,
        AVMOp.app_box_len,
        # writes to non-box state
        AVMOp.app_global_del,
        AVMOp.app_global_put,
        AVMOp.app_local_del,
        AVMOp.app_local_put,
        AVMOp.itxn_begin,
        AVMOp.itxn_field,
        AVMOp.itxn_next,
        AVMOp.log,
        AVMOp.store,
        AVMOp.stores,
    )
)


def analyse_subroutines_for_box_modification(
    context: IROptimizationContext, program: models.Program
) -> None:
    context.box_modifying_subroutines.clear()
    call_graph = CallGraph(program)
    # subroutines whose own ops may modify a box, ignoring their calls
    direct = {
        sub.id
        for sub in program.all_subroutines
        if not all(_cannot_modify_boxes(op, set()) for block in sub.body for op in block.ops)
    }
    context.box_modifying_subroutines.update(
        sub.id
        for sub in program.all_subroutines
        if sub.id in direct or any(call_graph.has_path(sub.id, sub_id) for sub_id in direct)
    )


def _cannot_modify_boxes(op: models.Op, box_modifying_subroutines: Set[str]) -> bool:
    source = op.source if isinstance(op, models.Assignment) else op
    match source:
        case models.Intrinsic(op=avm_op):
            return avm_op in _BOX_PRESERVING_OPS
        case models.InvokeSubroutine(target=target):
            return target.id not in box_modifying_subroutines
        case (
            models.Value()
            | models.Assert()
            | models.ArrayConcat()
            | models.ArrayLength()
            | models.ArrayPop()
            | models.BoxRead()
            | models.BytesEncode()
            | models.DecodeBytes()
            | models.ExtractValue()
            | models.InnerTransactionField()
            | models.NewSlot()
            | models.ReadSlot()
            | models.ReplaceValue()
            | models.ValueTuple()
            | models.WriteSlot()
        ):
            return True
        case _:
            # notably BoxWrite, box modifying ops and inner transaction submission
            return False


def _reachable(
    start: Iterable[models.BasicBlock],
    next_blocks: Callable[[models.BasicBlock], Iterable[models.BasicBlock]],
    stop: models.BasicBlock,
) -> set[models.BasicBlock]:
    """Returns all blocks reachable from start via next_blocks, without passing through stop"""
    result = set[models.BasicBlock]()
    queue = [block for block in start if block is not stop]
    while queue:
        block = queue.pop()
        if block not in result:
            result.add(block)
            queue.extend(b for b in next_blocks(block) if b is not stop)
    return result

### Fixed

- `Bytes` slices with a negative start failing instead of returning empty bytes when end < start.
- Tuple slices with an end >= length failing to compile, e.g. `t[0:3]` on a 3-tuple.

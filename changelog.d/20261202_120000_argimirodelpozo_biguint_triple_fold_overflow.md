### Fixed

- Fixed an optimizer bug in intrinsic simplification. When folding a chain of `BigUInt` additions or multiplications with two constant operands, e.g. `x + C1 + C2`, the pass does `x + (C1 + C2)`. When `(C1 + C2) >= 2^512`, the folded operation would always fail at runtime (the compiler only emitted a warning), whereas the unoptimized code would run fine (provided `x + C1` didn't exceed the max biguint at runtime).
The pass now aborts folding when it runs into a constant bigger than the limit, so the original user chosen operation order is preserved.

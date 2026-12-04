### Fixed

- A peephole bug that eliminated the swap when you had something like `swap; store N; store N;`.Similar bug existed with `swap; itxn_field A; itxn_field B` where `A` and `B` were aliases of the same field (e.g. `Type`/`TypeEnum`).

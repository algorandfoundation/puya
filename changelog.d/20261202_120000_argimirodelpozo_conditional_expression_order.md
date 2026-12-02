### Fixed

- Fixed conditional expressions returning a stale value when the condition has side effects affecting a variable used as a branch, e.g. `a if (a := f()) else b`.

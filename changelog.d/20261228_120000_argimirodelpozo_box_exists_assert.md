### Fixed

- An optimizer bug where an assertion on the `exists` result of a box read (e.g. from `Box.maybe()`) could be removed if the box was created or deleted before the assertion, which could also cause a later read of the deleted box to skip its existence check.

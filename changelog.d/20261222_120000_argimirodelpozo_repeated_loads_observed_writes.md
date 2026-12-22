### Fixed

- An optimizer bug where a state write could be removed even though it was read "externally" before being overwritten (by an inner app call, or via an app-box or external global/local state opcode using the current app ID).

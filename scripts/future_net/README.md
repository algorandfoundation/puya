# Future-consensus network

A private dev mode network running the `fnet6` consensus protocol, which enables AVM v14 ahead of its release, built with the Edwards math of [go-algorand PR 6707](https://github.com/algorand/go-algorand/pull/6707) and a `P384` group for the `ec_` opcodes. It is used by the tests marked `avm14`, those needing `P384` are also marked `avm14_ec`.

**Only run this as a private network.** This `algod` changes AVM v14 semantics under the existing `fnet6` protocol, so it must not join a shared fnet6 network: nodes would fork on programs using EC group 6.

## Start

```sh
scripts/future_net/start.sh [<go-algorand-dir>] <data-dir>
# e.g.
scripts/future_net/start.sh "${XDG_CACHE_HOME:-$HOME/.cache}/puya/future-net"
```

If `<go-algorand-dir>` is omitted, https://github.com/tasosbit/go-algorand (branch `fnet6-ec-p384`) is cloned into `${XDG_CACHE_HOME:-$HOME/.cache}/puya/go-algorand-fnet6`. The branch is `fnet6` with go-algorand PR 6707 and a `P384` group for the `ec_` opcodes. Either way the checkout must be at the commit pinned as `COMMIT` in [start.sh](start.sh).

**Note:** the `fnet6-ec-p384` branch is not published yet, so the commit can not be cloned or fetched from the remote. Until it is, pass a local go-algorand checkout at the pinned commit as `<go-algorand-dir>`, or have it checked out in the default dir.

`algod`, `goal` and `kmd` are built into `<data-dir>/bin`, so installed versions of these are not affected. This requires Go (the toolchain version required by go-algorand is downloaded automatically), `make`, a C compiler, `autoconf`, `automake`, `libtool`, `curl` and `python3`.

The network is created in `<data-dir>/net`, with algod listening on `127.0.0.1:4101`. Running the script again restarts an existing network. A node that is already running is left as is, so after the pinned commit changes, stop the network first.

## Test

The script writes `<data-dir>/puya-future.env`, which exports the following variables. Tests marked `avm14` are skipped if they are not set, or if the network is unreachable or not running `fnet6`. Tests marked `avm14_ec` are also skipped if the network lacks the `P384` `ec_` opcodes.

| Variable | Description |
| --- | --- |
| `PUYA_FUTURE_ALGOD_SERVER` | algod URL, defaults to `http://localhost:4101` |
| `PUYA_FUTURE_ALGOD_TOKEN` | algod API token |
| `PUYA_FUTURE_DISPENSER_MNEMONIC` | mnemonic of the genesis wallet account, used to fund test accounts |

```sh
source "${XDG_CACHE_HOME:-$HOME/.cache}/puya/future-net/puya-future.env"
uv run pytest -m avm14
```

## Stop

```sh
<data-dir>/bin/goal network stop -r <data-dir>/net
```

Delete `<data-dir>/net` to start again from a new genesis.

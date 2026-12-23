# Future-consensus network

A private dev mode network running the `fnet6` consensus protocol, which enables AVM v14 ahead of its release. It is used by the tests marked `avm14`.

## Start

```sh
scripts/future_net/start.sh [<go-algorand-dir>] <data-dir>
# e.g.
scripts/future_net/start.sh "${XDG_CACHE_HOME:-$HOME/.cache}/puya/future-net"
```

If `<go-algorand-dir>` is omitted, https://github.com/tasosbit/go-algorand (branch `fnet`) is cloned into `${XDG_CACHE_HOME:-$HOME/.cache}/puya/go-algorand-fnet6`. Either way it must be at commit `655737385839aaccf25cca38d2563e27e96ed584`.

`algod`, `goal` and `kmd` are built into `<data-dir>/bin`, so installed versions of these are not affected. This requires Go (the toolchain version required by go-algorand is downloaded automatically), `make`, a C compiler, `autoconf`, `automake`, `libtool`, `curl` and `python3`.

The network is created in `<data-dir>/net`, with algod listening on `127.0.0.1:4101`. Running the script again restarts an existing network.

## Test

The script writes `<data-dir>/puya-future.env`, which exports the following variables. Tests marked `avm14` are skipped if they are not set, or if the network is unreachable or not running `fnet6`.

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

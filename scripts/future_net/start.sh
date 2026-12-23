#!/usr/bin/env bash
# Starts a private dev mode network running the fnet6 consensus protocol (AVM v14), see README.md
#
# usage: start.sh [<go-algorand-dir>] <data-dir>
set -euo pipefail

readonly REPO="https://github.com/tasosbit/go-algorand"
readonly BRANCH="fnet6-ec-p384"
readonly COMMIT="db08434a15c920dca48971854f194d7502ea1552"
readonly ALGOD_SERVER="http://localhost:4101"
# shown when the commit may have to come from the remote, remove once the branch is pushed
readonly UNPUSHED="the $BRANCH branch has not been pushed to $REPO yet, pass a local go-algorand dir containing commit $COMMIT as the first argument"

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "usage: $0 [<go-algorand-dir>] <data-dir>" >&2
    exit 2
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $# -eq 2 ]]; then
    src="$(cd "$1" && pwd)"
else
    src="${XDG_CACHE_HOME:-$HOME/.cache}/puya/go-algorand-fnet6"
    if [[ ! -d "$src/.git" ]]; then
        if ! { git clone --branch "$BRANCH" "$REPO" "$src" && git -C "$src" checkout --detach "$COMMIT"; }; then
            echo "error: could not get commit $COMMIT: $UNPUSHED" >&2
            exit 1
        fi
    fi
fi

head="$(git -C "$src" rev-parse HEAD)"
if [[ "$head" != "$COMMIT" ]]; then
    echo "error: $src is at $head, expected $COMMIT. Run:" >&2
    echo "  cd $src && git fetch $REPO $BRANCH && git checkout $COMMIT" >&2
    echo "note: if the fetch fails, $UNPUSHED" >&2
    exit 1
fi

mkdir -p "${!#}"
data="$(cd "${!#}" && pwd)"
bin="$data/bin"
net="$data/net"
node="$net/Node"
env_file="$data/puya-future.env"

# only build what is needed into the data dir, so no installed binaries are replaced
if [[ ! -x "$bin/algod" || ! -x "$bin/goal" || ! -x "$bin/kmd" || "$(cat "$bin/commit" 2>/dev/null)" != "$COMMIT" ]]; then
    make -C "$src" libsodium
    (
        cd "$src"
        GOBIN="$bin" go install -trimpath -tags "sqlite_unlock_notify sqlite_omit_load_extension" \
            ./cmd/algod ./cmd/goal ./cmd/kmd
    )
    echo "$COMMIT" >"$bin/commit"
fi

# kmd calls mlockall on start, after which it can crash mapping memory once over RLIMIT_MEMLOCK.
# With a limit of 0 mlockall fails instead, which kmd only logs.
ulimit -S -l 0

if [[ ! -d "$net" ]]; then
    "$bin/goal" network create -r "$net" -n future -t "$script_dir/network_template.json"
fi
# succeeds if the node is already running
"$bin/goal" network start -r "$net"

token="$(cat "$node/algod.token")"

for _ in $(seq 30); do
    status="$(curl -fsS -H "X-Algo-API-Token: $token" "$ALGOD_SERVER/v2/status" 2>/dev/null)" && break
    sleep 1
done
if [[ "${status:-}" != *'"last-version":"fnet6"'* ]]; then
    echo "error: algod at $ALGOD_SERVER is not running fnet6: ${status:-unreachable}" >&2
    exit 1
fi

address="$(python3 -I -c '
import json, sys

alloc = json.load(open(sys.argv[1]))["alloc"]
print(next(a["addr"] for a in alloc if a["comment"] == "Wallet1"))
' "$node/genesis.json")"
mnemonic="$("$bin/goal" account export -a "$address" -d "$node" | sed -n 's/^.*"\(.*\)".*$/\1/p')"
if [[ -z "$mnemonic" ]]; then
    echo "error: could not export the mnemonic of the dispenser account $address" >&2
    exit 1
fi

(
    umask 077
    cat >"$env_file" <<ENV
export PUYA_FUTURE_ALGOD_SERVER="$ALGOD_SERVER"
export PUYA_FUTURE_ALGOD_TOKEN="$token"
export PUYA_FUTURE_DISPENSER_MNEMONIC="$mnemonic"
ENV
)

echo
echo "algod URL:   $ALGOD_SERVER"
echo "algod token: $token"
echo "env file:    $env_file (source it before running the avm14 tests)"
echo "stop with:   $bin/goal network stop -r $net"

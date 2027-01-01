#!/bin/sh
# Run from any directory. Only --install permits npm to use the network.
set -eu
cd "$(dirname "$0")/.."
case "$#:$*" in
  0:) install=no ;;
  1:--install) install=yes ;;
  1:--offline) install=offline ;;
  *) echo 'Usage: sh tools/check-sdks.sh [--install|--offline]' >&2; exit 2 ;;
esac
unset NODE_PATH
if [ "$install" != no ]; then
  for adapter in a2a mcp stream interop; do
    dir="artifacts/$adapter"
    mkdir -p "$dir"
    cp "optional/$adapter/package.json" "optional/$adapter/package-lock.json" "$dir/"
    set -- --prefix "$dir" --cache "$PWD/$dir/cache" --ignore-scripts --no-fund --no-audit
    if [ "$install" = offline ]; then set -- "$@" --offline; fi
    npm ci "$@"
  done
fi
python3 -B -m optional.mcp.check
python3 -B -m optional.interop.check
node optional/stream/check.cjs
node optional/stream/catalog-check.cjs
node optional/stream/catalog-context.cjs
node optional/a2a/check.cjs > artifacts/a2a/replay.json
cmp results/a2a.json artifacts/a2a/replay.json
python3 -B -m optional.mcp.webhook > artifacts/mcp/webhook-a2a.jsonl
cmp results/webhook-a2a.jsonl artifacts/mcp/webhook-a2a.jsonl
echo 'SDK checks passed. A2A and linked MCP webhook reports match.'

#!/bin/sh
# Run read-only. Only unnamed Unix socket pairs communicate inside this namespace.
set -eu
cd "$(dirname "$0")/.."
case "${1:-}" in
  raw) set -- --ro-bind artifacts/OfferWatch-UnseenData.zip /lab/artifacts/OfferWatch-UnseenData.zip /usr/bin/python3 -B -S -m optional.catch_renew_wire --replay --raw ;;
  3.12) set -- --ro-bind "${WIRE_PY312:?Set WIRE_PY312 to the local CPython 3.12 install directory}" /runtime /runtime/bin/python3.12 -B -S -m optional.catch_renew_wire --replay ;;
  "") set -- /usr/bin/python3 -B -S -m optional.catch_renew_wire --replay ;;
  *) exit 2 ;;
esac
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --proc /proc --dev /dev --tmpfs /tmp --setenv HOME /tmp --setenv LANG C.UTF-8 \
  --ro-bind optional /lab/optional --ro-bind results/measured /lab/results/measured \
  --ro-bind research /lab/research --chdir /lab "$@"

#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
envpath=artifacts/catalog-sdk
pythonpath=$(readlink "$envpath/bin/python")
root=$(dirname "$(dirname "$pythonpath")")
app=catch_renew_crossing_host_live.py
if [ "${1:-}" = "--codec" ]; then
  app=catch_renew_crossing_host_codec_live.py
  shift
fi
exec bwrap --unshare-all --new-session --die-with-parent --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc /etc --dev /dev --proc /proc --tmpfs /tmp \
  --ro-bind "$(realpath "$root")" "$root" \
  --ro-bind "$envpath" /venv --ro-bind optional /lab/optional \
  --ro-bind artifacts/OfferWatch-CartChecks.pyz /lab/artifacts/OfferWatch-CartChecks.pyz \
  --ro-bind research/catch-renew-crossing-host-plan.ko.md /lab/research/catch-renew-crossing-host-plan.ko.md \
  --ro-bind research/catch-renew-crossing-host-codec-plan.ko.md /lab/research/catch-renew-crossing-host-codec-plan.ko.md \
  --ro-bind results/measured/catch-renew-crossing-host.json /lab/results/measured/catch-renew-crossing-host.json \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --chdir /lab /venv/bin/python -I -B "/lab/optional/$app" "$@"

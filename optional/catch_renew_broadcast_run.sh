#!/bin/sh
# Empty OpenClaw home inside a disposable, offline namespace.
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts/renew-broadcast
out=$(mktemp -d "$PWD/artifacts/renew-broadcast/run-XXXXXXXX")
echo "$out"
oc=$(dirname "$(readlink -f "$(command -v openclaw)")")
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools --ro-bind examples /lab/examples \
  --ro-bind artifacts/woo /lab/artifacts/woo --ro-bind artifacts/native-tools /lab/artifacts/native-tools \
  --ro-bind "$oc/node_modules/playwright-core" /pw --ro-bind "$oc/node_modules/acorn" /node_modules/acorn --ro-bind "$(command -v node)" /runtime/node \
  --ro-bind "$HOME/.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64" /shell \
  --bind "$out" /out --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix \
  --tmpfs /usr/share/glvnd/egl_vendor.d \
  --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json \
  --setenv HOME /tmp --setenv PATH /runtime:/usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -m optional.catch_renew_broadcast_live "$@"

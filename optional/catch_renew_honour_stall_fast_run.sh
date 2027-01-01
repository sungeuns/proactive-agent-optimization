#!/bin/sh
# No host display or external interfaces. Use the full Chromium build inside Xvfb.
set -eu
cd "$(dirname "$0")/.."
chrome=${CHROME_DIR:-"$HOME/.cache/ms-playwright/chromium-1243/chrome-linux64"}
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind artifacts/native-tools /lab/artifacts/native-tools \
  --ro-bind "$(command -v node)" /runtime/node --ro-bind "$chrome" /chrome \
  --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix \
  --tmpfs /usr/share/glvnd/egl_vendor.d \
  --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -m optional.catch_renew_honour_stall_fast_live "$@"

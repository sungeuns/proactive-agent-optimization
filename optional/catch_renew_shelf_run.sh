#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts/renew-shelf
out=$(mktemp -d "$PWD/artifacts/renew-shelf/rerun-XXXXXXXX")
echo "$out"
bwrap --unshare-all --die-with-parent --new-session --clearenv --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc --ro-bind optional /lab/optional --ro-bind tools /lab/tools --ro-bind examples /lab/examples --ro-bind artifacts/woo /lab/artifacts/woo --ro-bind artifacts/native-tools /lab/artifacts/native-tools --bind "$out" /out --ro-bind "$HOME/.cache/ms-playwright/chromium-1243/chrome-linux64" /chrome --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix --tmpfs /usr/share/glvnd/egl_vendor.d --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -m optional.catch_renew_shelf_live repeat

#!/bin/sh
# Disposable, synthetic Dunst desktops only. JSON is the sole stdout result.
set -eu
cd "$(dirname "$0")/.."
mode=optional.catch_renew_finishline_device_live
if test "$#" = 1 && test "$1" = "--parallel"
then
  mode=optional.catch_renew_finishline_device_parallel_live
fi
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind artifacts/native-tools /lab/artifacts/native-tools \
  --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix \
  --tmpfs /usr/share/glvnd/egl_vendor.d \
  --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -m "$mode" "$@"

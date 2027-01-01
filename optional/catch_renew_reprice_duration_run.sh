#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
 --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
 --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
 --ro-bind optional /lab/optional --ro-bind artifacts/OfferWatch-CartChecks.pyz /lab/cart.pyz --ro-bind tools /lab/tools --ro-bind artifacts/woo /lab/artifacts/woo \
 --ro-bind artifacts/native-tools /lab/artifacts/native-tools \
 --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix --setenv HOME /tmp \
 --tmpfs /usr/share/glvnd/egl_vendor.d --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json \
 --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab \
 --chdir /lab /usr/bin/python3 -B -m optional.catch_renew_reprice_duration_live "$@"

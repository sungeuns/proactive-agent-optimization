#!/bin/sh
# All sessions, store data, installations and displays live in the disposable namespace.
set -eu
cd "$(dirname "$0")/.."
study=optional.catch_renew_rejoin_live
if [ "${1-}" = margin ]; then
  study=optional.catch_renew_margin_live
  shift
elif [ "${1-}" = correct ]; then
  study=optional.catch_renew_correct_live
  shift
elif [ "${1-}" = fold ]; then
  study=optional.catch_renew_fold_live
  shift
elif [ "${1-}" = proof ]; then
  study=optional.catch_renew_proof_live
  shift
elif [ "${1-}" = probe ]; then
  study=optional.catch_renew_proof_probe_live
  shift
fi
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --ro-bind tools /lab/tools \
  --ro-bind docs/downloads/offerwatch_clear.py /lab/docs/downloads/offerwatch_clear.py \
  --ro-bind docs/downloads/offerwatch_proof.py /lab/docs/downloads/offerwatch_proof.py \
  --ro-bind optional /lab/optional --ro-bind artifacts/native-tools /lab/artifacts/native-tools \
  --dev /dev --proc /proc --tmpfs /tmp --dir /tmp/.X11-unix \
  --tmpfs /usr/share/glvnd/egl_vendor.d \
  --ro-bind /usr/share/glvnd/egl_vendor.d/50_mesa.json /usr/share/glvnd/egl_vendor.d/50_mesa.json \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -m "$study" "$@"

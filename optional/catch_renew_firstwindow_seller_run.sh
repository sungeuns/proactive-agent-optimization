#!/bin/sh
# No network, persistent installation or pre-existing database inside this namespace.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind woocommerce/offerwatch-firstwindow /lab/woocommerce/offerwatch-firstwindow \
  --ro-bind research/catch-renew-firstwindow-seller-plan.ko.md /lab/research/catch-renew-firstwindow-seller-plan.ko.md \
  --ro-bind research/catch-renew-firstwindow-seller-edge-plan.ko.md /lab/research/catch-renew-firstwindow-seller-edge-plan.ko.md \
  --ro-bind tools /lab/tools --ro-bind optional /lab/optional --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_firstwindow_seller_trial

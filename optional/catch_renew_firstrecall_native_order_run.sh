#!/bin/sh
# No outgoing network, installed shop or durable DB.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind research/catch-renew-firstrecall-native-plan.ko.md /lab/research/catch-renew-firstrecall-native-plan.ko.md \
  --ro-bind research/catch-renew-firstrecall-native-order-plan.ko.md /lab/research/catch-renew-firstrecall-native-order-plan.ko.md \
  --ro-bind research/catch-renew-firstgrant-native-plan.ko.md /lab/research/catch-renew-firstgrant-native-plan.ko.md \
  --ro-bind optional /lab/optional --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_firstrecall_native_order_live

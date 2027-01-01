#!/bin/sh
# Requires the offline WooCommerce fixture and pinned WP-CLI. No host store or network.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools \
  --ro-bind docs/downloads /lab/docs/downloads --ro-bind woocommerce /lab/woocommerce \
  --tmpfs /lab/artifacts --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --ro-bind artifacts/woo/wp-cli.phar /lab/artifacts/woo/wp-cli.phar \
  --dev /dev --proc /proc --tmpfs /tmp --setenv HOME /tmp \
  --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab \
  --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_margin_probe --measure

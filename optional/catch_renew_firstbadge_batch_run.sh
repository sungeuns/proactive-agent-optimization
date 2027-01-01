#!/bin/sh
# Outputs counts and lengths only. The two conditions use separate disposable stores.
set -eu
cd "$(dirname "$0")/.."
case "$1" in
  catalog) module=optional.catch_renew_firstbadge_batch_live ;;
  subset) module=optional.catch_renew_firstbadge_batch_subset_live ;;
  *) exit 2 ;;
esac
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools \
  --ro-bind woocommerce/offerwatch-firstbadge /lab/woocommerce/offerwatch-firstbadge \
  --ro-bind artifacts/woo /lab/artifacts/woo --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m "$module"

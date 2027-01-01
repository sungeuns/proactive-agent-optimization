#!/bin/sh
# No existing store, host network, or outbound notifications.
set -eu
cd "$(dirname "$0")/.."
case "$1" in
  probe) module=optional.catch_renew_firstlist_follow_live ;;
  *) exit 2 ;;
esac
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools \
  --ro-bind woocommerce/offerwatch-firstlist /lab/woocommerce/offerwatch-firstlist \
  --ro-bind woocommerce/offerwatch-firstknock /lab/woocommerce/offerwatch-firstknock \
  --ro-bind examples/firstlist.json /lab/examples/firstlist.json \
  --ro-bind research/catch-renew-firstlist-follow.ko.md /lab/research/catch-renew-firstlist-follow.ko.md \
  --ro-bind artifacts/woo /lab/artifacts/woo --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m "$module"

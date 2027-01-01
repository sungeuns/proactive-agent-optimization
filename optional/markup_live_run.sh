#!/bin/sh
# Keep the store and synthetic sessions in a private mount. stdin/stdout only.
set -eu
cd "$(dirname "$0")/.."
module=optional.markup_live_woo
if [ "${1:-}" = --queue ]; then
  [ "$#" -eq 1 ] || exit 2
  shift
  module=optional.markup_queue_woo
fi
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --ro-bind tools /lab/tools --ro-bind optional /lab/optional \
  --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m "$module" "$@"

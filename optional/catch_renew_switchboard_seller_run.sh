#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind research/catch-renew-switchboard-seller-plan.ko.md /lab/research/catch-renew-switchboard-seller-plan.ko.md \
  --ro-bind optional /lab/optional --ro-bind tools/offerwatch_renew_bulletin_woo.php /lab/tools/offerwatch_renew_bulletin_woo.php \
  --ro-bind tools/offerwatch_renew_switchboard_woo.php /lab/tools/offerwatch_renew_switchboard_woo.php \
  --ro-bind artifacts/woo/runtime /lab/artifacts/woo/runtime \
  --ro-bind artifacts/woo/wordpress.zip /lab/artifacts/woo/wordpress.zip \
  --ro-bind artifacts/woo/woocommerce.zip /lab/artifacts/woo/woocommerce.zip \
  --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_switchboard_seller_live "$@"

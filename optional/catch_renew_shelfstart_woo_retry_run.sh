#!/bin/sh
# No external network, live database, credentials, or persistent merchant account.
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts/renew-shelfstart-woo-retry
out=$(mktemp -d "$PWD/artifacts/renew-shelfstart-woo-retry/run-XXXXXXXX")
echo "$out"
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind artifacts/woo /lab/artifacts/woo \
  --bind "$out" /out --dev /dev --proc /proc --tmpfs /tmp --setenv HOME /tmp \
  --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab \
  --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_shelfstart_woo_retry_live

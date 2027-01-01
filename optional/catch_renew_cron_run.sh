#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
case "${1:-all}" in all|delayed|batch|same|extend|cancel|return|refresh) ;; *) exit 2;; esac
umask 077
mkdir -p artifacts/renew-cron
dest=$(mktemp artifacts/renew-cron/frames-XXXXXXXX)
printf '%s\n' "$dest"
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools --ro-bind artifacts/woo /lab/artifacts/woo \
  --dev /dev --proc /proc --tmpfs /tmp --setenv HOME /tmp \
  --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab \
  --chdir /lab /usr/bin/python3 -B -m optional.catch_renew_cron_live "${1:-all}" > "$dest"

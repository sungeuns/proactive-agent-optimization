#!/bin/sh
# Emit raw measurements to stdout. The isolated process cannot write to this project.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
 --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
 --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
 --ro-bind optional /lab/optional --ro-bind tools /lab/tools --ro-bind artifacts/woo /lab/artifacts/woo \
 --dev /dev --proc /proc --tmpfs /tmp --setenv HOME /tmp \
 --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
 --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_rateshift_hooks --inside

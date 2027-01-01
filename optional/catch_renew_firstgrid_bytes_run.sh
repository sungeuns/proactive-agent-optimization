#!/bin/sh
# No network, persistent installation or pre-existing database inside this namespace.
set -eu
cd "$(dirname "$0")/.."
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind tools /lab/tools --ro-bind optional /lab/optional \
  --ro-bind results/measured/catch-renew-firstgrid.json /lab/results/measured/catch-renew-firstgrid.json \
  --ro-bind research/catch-renew-firstgrid-bytes-plan.ko.md /lab/research/catch-renew-firstgrid-bytes-plan.ko.md \
  --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m optional.catch_renew_firstgrid_bytes_live

#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts/renew-honour
out=$(mktemp -d "$PWD/artifacts/renew-honour/run-XXXXXXXX")
echo "$out"
mods=${NODE_PATH:?Set NODE_PATH to the directory containing playwright and playwright-core}
chrome=${CHROME_DIR:-"$HOME/.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64"}
module=optional.catch_renew_honour_live
if [ "${1:-}" = "--single" ]; then shift; module=optional.catch_renew_honour_single_live; fi
if [ "${1:-}" = "--retry" ]; then shift; module=optional.catch_renew_honour_retry_live; fi
if [ "${1:-}" = "--notice" ]; then shift; module=optional.catch_renew_honour_notice_live; fi

exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
  --ro-bind optional /lab/optional --ro-bind tools /lab/tools --ro-bind artifacts/woo /lab/artifacts/woo \
  --ro-bind artifacts/OfferWatch-CartChecks.pyz /lab/artifacts/OfferWatch-CartChecks.pyz \
  --ro-bind "$(command -v node)" /runtime/node --ro-bind "$chrome" /chrome \
  --ro-bind "$mods/playwright" /mods/playwright --ro-bind "$mods/playwright-core" /mods/playwright-core \
  --bind "$out" /out --dev /dev --proc /proc --tmpfs /tmp \
  --setenv NODE_PATH /mods --setenv HOME /tmp --setenv PATH /runtime:/usr/bin:/bin --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH /lab --chdir /lab /usr/bin/python3 -B -S -m "$module" "$@"

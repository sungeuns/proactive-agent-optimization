#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts/renew-shelf
out=$(mktemp -d "$PWD/artifacts/renew-shelf/package-XXXXXXXX")
echo "$out"
bwrap --unshare-all --die-with-parent --new-session --clearenv --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc --ro-bind "$(python3 -c 'import sys;print(sys.prefix)')" /python --ro-bind . /lab --bind "$out" /out --ro-bind "$(which node)" /node --ro-bind "$(dirname "$(readlink -f "$(which openclaw)")")/node_modules/playwright-core" /pw --ro-bind "$(dirname "$(readlink -f "$(which openclaw)")")/node_modules/acorn" /node_modules/acorn --ro-bind "$HOME/.cache/ms-playwright/chromium-1243/chrome-linux64" /chrome --dev /dev --proc /proc --tmpfs /tmp --setenv HOME /tmp --setenv PATH /python/bin:/usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /lab --chdir /tmp /node /lab/tests/renew-shelf-extension.cjs

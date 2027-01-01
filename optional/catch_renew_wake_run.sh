#!/bin/sh
# Local experimental dependencies are described in research/catch-renew-wake.ko.md.
set -eu
cd "$(dirname "$0")/.."
python3 -B -S -m optional.catch_renew_wake >/dev/null
test -f artifacts/woo/wordpress.zip && test -f artifacts/woo/woocommerce.zip || exit 1
mkdir -p artifacts/renew-wake
out=$(mktemp -d "$PWD/artifacts/renew-wake/repeat-XXXXXXXX")
printf '%s\n' "$out"
run_wake_trial() {
    bwrap \
    --unshare-all \
    --die-with-parent \
    --new-session \
    --clearenv \
    --ro-bind /usr /usr \
    --symlink usr/bin /bin \
    --symlink usr/sbin /sbin \
    --symlink usr/lib /lib \
    --symlink usr/lib64 /lib64 \
    --ro-bind /etc /etc \
    --ro-bind "$(python3 -c 'import sys;print(sys.prefix)')" /python \
    --ro-bind . /lab \
    --bind "$out" /lab/artifacts/renew-wake \
    --ro-bind "$(command -v node)" /node \
    --ro-bind "$(dirname "$(readlink -f "$(command -v openclaw)")")/node_modules/playwright-core" /pw \
    --ro-bind "$(dirname "$(readlink -f "$(command -v openclaw)")")/node_modules/acorn" /node_modules/acorn \
    --ro-bind "$HOME/.cache/ms-playwright/chromium-1243/chrome-linux64" /chrome \
    --dev /dev \
    --proc /proc \
    --tmpfs /tmp \
    --setenv HOME /tmp \
    --setenv PATH /python/bin:/usr/bin:/bin \
    --setenv LANG C.UTF-8 \
    --setenv PYTHONPATH /lab \
    --chdir /tmp /python/bin/python3.14 -B -S -m "$@"
}
run_wake_trial optional.catch_renew_wake_live repeat
run_wake_trial optional.catch_renew_relabel
python3 -B -S - "$out" <<'PY'
from optional import catch_renew_wake as lab
import json
import sys
from pathlib import Path
prior = lab.verify()
for mode,filename in (('wake','repeat'),('relabel','relabel')):
    doc=json.loads((Path(sys.argv[1])/(filename+'.json')).read_bytes())
    actual=lab.validate(doc,mode=='relabel')
    print(mode, json.dumps(actual), "same counts", prior[mode]["by_arm"]==actual["by_arm"])
PY

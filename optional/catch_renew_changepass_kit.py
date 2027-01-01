"""Assemble public change reports and a device-side comparison."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-ChangePass.zip"
PAGE = "docs/renew-changepass.ko.html"


def engine():
    return {
        "사용법.ko.md": source("pilot/renew-changepass.ko.md"),
        "Agent.ko.md": source("pilot/renew-changepass-agent.ko.md"),
        "Queue.ko.md": source("pilot/renew-queueonce-agent.ko.md"),
        "Wake.ko.md": source("pilot/renew-duewatch-agent.ko.md"),
        "share.py": source("tools/offerwatch_renew_onecheck.py"),
        "dispatch.py": source("tools/offerwatch_renew_queueonce.py"),
        "change.py": source("tools/offerwatch_renew_changepass.py"),
        "patch.py": source("tools/offerwatch_renew_changepass_patch.py"),
        "publisher.php": source("tools/offerwatch_renew_changepass.php"),
        "select.php": source("tools/offerwatch_renew_changepass_select.php"),
        "feed.php": source("tools/offerwatch_renew_changepass_feed.php"),
        "changepass.cjs": source("tools/offerwatch_renew_changepass_openclaw.cjs"),
        "offer.py": source("tools/offerwatch_renew_onecheck_offer.py"),
        "price.py": source("tools/offerwatch_renew_clock.py"),
        "queueonce.cjs": source("tools/offerwatch_renew_queueonce_openclaw.cjs"),
        "WooCommerce.ko.md": source("pilot/renew-rechecktime-woo.ko.md"),
        "review.py": source("tools/offerwatch_renew_rechecktime.py"),
        "agent.py": source("tools/offerwatch_renew_rechecktime_agent.py"),
        "woo.php": source("tools/offerwatch_renew_rechecktime_woo.php"),
        "wait.py": source("tools/offerwatch_renew_duewatch.py"),
        "lease.py": source("tools/offerwatch_renew_duewatch_lease.py"),
        "openclaw.cjs": source("tools/offerwatch_renew_duewatch_openclaw.cjs"),
        "stock.csv": source("examples/renew-rechecktime/example.csv"),
        "example.csv": source("examples/renew-changepass/example.csv"),
        "demo.py": source("examples/renew-changepass/demo.py"),
    }


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]+)";',
        b'const kit =\n        "' + blob + b'";',
        html,
    )
    need(n == 1)
    if write and html != page:
        (ROOT / PAGE).write_bytes(page)
    need(source(PAGE) == page)
    return _zip({**files, "실습.html": page})


def main():
    write = sys.argv[1:] == ["--write"]
    raw = bundle(write)
    if write:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if not KIT.exists():
            with KIT.open("xb") as f:
                f.write(raw)
        else:
            need(KIT.read_bytes() == raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()

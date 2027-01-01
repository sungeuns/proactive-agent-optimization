"""Build an offline quantity, merchant and agent walkthrough."""

import base64
import re
import sys

from tools import offerwatch_renew_rechecktime as review

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-RecheckTime.zip"
PAGE = "docs/renew-rechecktime.ko.html"


def engine():
    sample = source("examples/renew-rechecktime/example.csv")
    result = review.evaluate(review.parse(sample), 8, 5, 1000, 5000, 600)
    need(
        result
        == {
            "first": 1200,
            "ready": 2600,
            "review": 3000,
            "finish": 3600,
            "timely": True,
        }
    )
    return {
        "사용법.ko.md": source("pilot/renew-rechecktime.ko.md"),
        "WooCommerce.ko.md": source("pilot/renew-rechecktime-woo.ko.md"),
        "Agent.ko.md": source("pilot/renew-rechecktime-agent.ko.md"),
        "review.py": source("tools/offerwatch_renew_rechecktime.py"),
        "woo.php": source("tools/offerwatch_renew_rechecktime_woo.php"),
        "agent.py": source("tools/offerwatch_renew_rechecktime_agent.py"),
        "demo.py": source("examples/renew-rechecktime/demo.py"),
        "example.csv": sample,
    }


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]+)";',
        b'const kit =\n          "' + blob + b'";',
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

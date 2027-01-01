"""Embed the immutable, public agent lab in the offline interactive exercise."""

import base64
import json
import re
import sys

from tools.offerwatch_renew_charge import EXAMPLE
from tools.offerwatch_renew_charge_notice import encode

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-ChargeWatch.zip"
PAGE = "docs/renew-charge.ko.html"


def notice_cli():
    # The experiment supplied typed WooCommerce records internally. In the
    # portable CLI the catalog is user input. Validate every item before use.
    raw = source("tools/offerwatch_renew_charge_notice.py")
    marker = b"        if fee is not None:"
    need(raw.count(marker) == 1)
    return raw.replace(
        marker,
        b"""        import runpy
        runpy.run_path(str(Path(__file__).resolve().with_name("watch.py")))["validate"](rows)
"""
        + marker,
    )


def engine():
    notice = {
        "sku": "OW-F",
        "zone": "04524",
        "quantity": 1,
        "at": 1800,
        "revision": 2,
        "fee": 1,
    }
    catalog = [
        {
            "shop": "demo",
            "zone": "04524",
            "at": 2000,
            "items": [
                {"sku": k, "available": True, "price": 99000}
                for k in ("OW-A", "OW-B", "OW-C", "OW-F")
            ],
        }
    ]
    return {
        "사용법.ko.md": source("pilot/renew-charge.ko.md"),
        "판매자.ko.md": source("pilot/renew-charge-tool.ko.md"),
        "watch.py": source("tools/offerwatch_renew_choice.py"),
        "settle.py": source("tools/offerwatch_renew_charge_settle.py"),
        "notice.py": notice_cli(),
        "charge.py": source("tools/offerwatch_renew_charge.py"),
        "demo.py": source("examples/renew-charge/demo.py"),
        "example.csv": EXAMPLE.encode(),
        "catalog.json": json.dumps(catalog, indent=2).encode(),
        "fee.json": encode(notice, "json"),
        "fee.html": encode(notice, "html"),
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

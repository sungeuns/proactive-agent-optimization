"""Embed the immutable, public agent lab in the offline interactive exercise."""

import base64
import json
import re
import sys

from . import catch_renew_clock as lab
from . import catch_renew_clock_speed as speed
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-ClockCheck.zip"
PAGE = "docs/renew-clock.ko.html"


def engine():
    c = lab.load("first")["cases"][0]["sale"]["catalog"]["OW-A"]
    a = speed.document("OW-A", c, False)
    b = speed.document("OW-A", c, True)
    orig = c["offer"]["validThrough"]
    # Change both machine and visible time only in the HTML. Offer stays intact.
    from datetime import datetime, timedelta

    later = (datetime.fromisoformat(orig) + timedelta(hours=1)).isoformat()
    wrong = b.replace(orig.encode(), later.encode(), 2)
    files = {
        "사용법.ko.md": source("pilot/renew-clock.ko.md"),
        "페이지.ko.md": source("pilot/renew-clock-page.ko.md"),
        "demo.html": a,
        "shown.html": b,
        "different.html": wrong,
        "price.html": c["html"].encode(),
        "offer.json": json.dumps(c["offer"], ensure_ascii=False, indent=2).encode(),
        "manifest.json": json.dumps(
            [
                {"sku": "OW-A", "file": name}
                for name in ("demo.html", "shown.html", "different.html")
            ],
            indent=2,
        ).encode(),
    }
    for k, suffix in speed.COMMANDS.items():
        files[k] = source(f"tools/offerwatch_renew_clock{suffix}.py")
    return files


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

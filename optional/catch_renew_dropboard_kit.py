"""Build the local daily board for one seller and one or more private readers."""

import re
import sys
from hashlib import sha256

from tools import offerwatch_renew_dropboard_replay as app

from . import catch_renew_dropboard_woo as merchant
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropBoard.zip"
ENTRY = b"""import sys
from tools.offerwatch_renew_dropboard_replay import db, main

try:
    sys.stdout.buffer.write(main(sys.argv[1:]))
except db.BAD:
    print("hold", file=sys.stderr)
    raise SystemExit(2)
"""


def cli():
    return _zip(
        {
            "__main__.py": ENTRY,
            "tools/__init__.py": b"",
            **{
                name: source(name)
                for name in (
                    "tools/offerwatch_renew_dropboard.py",
                    "tools/offerwatch_renew_dropboard_replay.py",
                )
            },
        }
    )


def files():
    lab = merchant.csv_bytes()
    watch = (
        "shop,sku,cap\n" + "".join(f"Lab,OW-{c},110000\n" for c in "ABCDEFGH")
    ).encode()
    page = source("docs/renew-dropboard.ko.html")
    example = re.search(b'<textarea id="csv"[^>]*>([^<]+)</textarea>', page)[1]
    hints = app.db.pack(example, app.db.APPROVE)
    app.db.need(hints)
    return {
        "DropBoard.pyz": cli(),
        "README.ko.md": source("pilot/renew-dropboard.ko.md").replace(
            b"../docs/renew-dropboard.ko.html", b"renew-dropboard.ko.html"
        ),
        "renew-dropboard.ko.html": page,
        "example.csv": example,
        "store.csv": lab,
        "watch.csv": watch,
        "expected.json": app.db.encode(app.replay(lab, watch, 3)) + b"\n",
    }


def bundle():
    return _zip(files())


def main():
    app.db.need(sys.argv[1:] in ([], ["--write"]))
    packet = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as f:
            f.write(packet)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            app.db.need(p.read_bytes() == packet)
    print(KIT.name, len(packet), sha256(packet).hexdigest())


if __name__ == "__main__":
    main()

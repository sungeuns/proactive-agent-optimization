"""Build the offline two-process opt-in experiment."""

import sys
from hashlib import sha256

from tools import offerwatch_renew_dropline as tool

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropLine.zip"


def files():
    return {
        "DropLine.py": source("tools/offerwatch_renew_dropline.py"),
        "Connect.py": source("tools/offerwatch_renew_dropline_connect.py"),
        "README.ko.md": source("pilot/renew-dropline.ko.md").replace(
            b"../docs/renew-dropline.ko.html", b"renew-dropline.ko.html"
        ),
        "expected.jsonl": b"".join(tool.encode(x) + b"\n" for x in tool.example()),
        "renew-dropline.ko.html": source("docs/renew-dropline.ko.html"),
    }


def bundle():
    return _zip(files())


def main():
    tool.need(sys.argv[1:] in ([], ["--write"]))
    packet = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as f:
            f.write(packet)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            tool.need(p.read_bytes() == packet)
    print(KIT.name, len(packet), sha256(packet).hexdigest())


if __name__ == "__main__":
    main()

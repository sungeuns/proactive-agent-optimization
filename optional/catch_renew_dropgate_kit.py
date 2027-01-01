"""Offline display replay and single-watch SQLite demo."""

import sys
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropGate.zip"


def files():
    return {
        "DropGate.cjs": source("tools/offerwatch_renew_dropgate_reader.cjs"),
        **{
            f"offerwatch_renew_dropgate{suffix}.js": source(
                f"tools/offerwatch_renew_dropgate{suffix}.js"
            )
            for suffix in ("", "_recovery")
        },
        "README.ko.md": source("pilot/renew-dropgate.ko.md").replace(
            b"../docs/renew-dropgate.ko.html", b"renew-dropgate.ko.html"
        ),
        "renew-dropgate.ko.html": source("docs/renew-dropgate.ko.html"),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as fp:
            fp.write(data)
    for p in (KIT, ROOT / KIT.name):
        if p.exists() and p.read_bytes() != data:
            raise ValueError("bundle mismatch")
    print(KIT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()

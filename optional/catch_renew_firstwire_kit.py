"""Build a local replay kit containing only a synthetic trace and aggregate measurements."""

import sys
from hashlib import sha256

from . import catch_renew_firstwire as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstWire.zip"


def files():
    study.frozen()
    return {
        "Wire.py": source("tools/offerwatch_renew_firstwire.py"),
        "replay.cpp": source("tools/offerwatch_renew_firstwire.cpp"),
        "firstwire.tsv": source("examples/firstwire.tsv"),
        "measured.json": source("results/catch-renew-firstwire.json"),
        "README.ko.md": source("pilot/renew-firstwire.ko.md").replace(
            b"../docs/renew-firstwire.ko.html", b"renew-firstwire.ko.html"
        ),
        "renew-firstwire.ko.html": source("docs/renew-firstwire.ko.html"),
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
    for path in (KIT, ROOT / KIT.name):
        if path.exists() and path.read_bytes() != data:
            raise ValueError("bundle mismatch")
    print(KIT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()

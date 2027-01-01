"""Bundle the offline price replay, local reader and timing example."""

import sys
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropLease.zip"


def files():
    return {
        "DropLease.cjs": source("tools/offerwatch_renew_droplease.cjs"),
        "Timing.py": source("tools/offerwatch_renew_droplease_timing.py"),
        "README.ko.md": source("pilot/renew-droplease.ko.md").replace(
            b"../docs/renew-droplease.ko.html", b"renew-droplease.ko.html"
        ),
        "renew-droplease.ko.html": source("docs/renew-droplease.ko.html"),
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

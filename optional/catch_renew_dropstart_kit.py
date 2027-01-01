"""Bundle a local, restartable preview reader, first alerts and cost replay."""

import sys
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_dropstart_risk import sample
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropStart.zip"


def files():
    return {
        "DropStart.cjs": source("tools/offerwatch_renew_dropstart_watch.cjs"),
        "offerwatch_renew_dropstart.cjs": source(
            "tools/offerwatch_renew_dropstart.cjs"
        ),
        "Risk.py": source("tools/offerwatch_renew_dropstart_risk.py"),
        "paired.csv": sample(),
        "README.ko.md": source("pilot/renew-dropstart.ko.md").replace(
            b"../docs/renew-dropstart.ko.html", b"renew-dropstart.ko.html"
        ),
        "renew-dropstart.ko.html": source("docs/renew-dropstart.ko.html"),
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

"""Build a deterministic, offline merchant and agent trial with synthetic data only."""

import sys
from hashlib import sha256

from . import catch_renew_firstpage as screen
from . import catch_renew_firstpage_flow as flow
from . import catch_renew_firstpage_native as native
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstPage.zip"


def files():
    screen.frozen()
    flow.frozen()
    native.frozen()
    return {
        "README.ko.md": source("pilot/renew-firstpage.ko.md")
        .replace(b"../docs/renew-firstpage.ko.html", b"renew-firstpage.ko.html")
        .replace(b"renew-firstpage-burst.ko.md", b"Burst.ko.md"),
        "Burst.ko.md": source("pilot/renew-firstpage-burst.ko.md"),
        "Burst.py": source("tools/offerwatch_renew_firstpage.py"),
        "firstpage.csv": source("examples/firstpage.csv"),
        "FirstPage.js": source("tools/offerwatch_renew_firstpage.js"),
        "renew-firstpage.ko.html": source("docs/renew-firstpage.ko.html"),
        "screen.json": source("results/catch-renew-firstpage.json"),
        "flow.json": source("results/catch-renew-firstpage-flow.json"),
        "native.json": source("results/catch-renew-firstpage-native.json"),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as f:
            f.write(data)
    for path in (KIT, ROOT / KIT.name):
        if path.exists() and path.read_bytes() != data:
            raise ValueError("bundle mismatch")
    print(KIT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()

"""Reproducible local reader, price-sharing lab and estimate-only calculator."""

import re
import sys
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DropWave.zip"


def files():
    cost = source("pilot/renew-dropwave-cost.ko.md")
    sample = re.search(rb"```csv\n([^`]+)```", cost)[1]
    return {
        "DropWave.cjs": source("tools/offerwatch_renew_dropwave_reader.cjs"),
        "Local.cjs": source("tools/offerwatch_renew_dropwave_local.cjs"),
        **{
            f"offerwatch_renew_dropwave{suffix}.cjs": source(
                f"tools/offerwatch_renew_dropwave{suffix}.cjs"
            )
            for suffix in ("", "_codec", "_stream")
        },
        "README.ko.md": source("pilot/renew-dropwave.ko.md")
        .replace(b"../docs/renew-dropwave.ko.html", b"renew-dropwave.ko.html")
        .replace(b"renew-dropwave-cost.ko.md", b"README.cost.ko.md"),
        "renew-dropwave.ko.html": source("docs/renew-dropwave.ko.html"),
        "Cost.py": source("tools/offerwatch_renew_dropwave_cost.py"),
        "README.cost.ko.md": cost,
        "requests.csv": sample,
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

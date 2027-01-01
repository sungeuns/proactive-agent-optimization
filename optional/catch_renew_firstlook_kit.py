"""Package offline decision tools with local, identifier-free examples."""

import json
import sys
from hashlib import sha256

from . import catch_renew_firstlook as base
from . import catch_renew_firstlook_cost as cost
from . import catch_renew_firstlook_demand as demand
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstLook.zip"


def files():
    return {
        "FirstLook.py": source("tools/offerwatch_renew_firstlook.py"),
        "Work.py": source("tools/offerwatch_renew_firstlook_work.py"),
        "work.json": (
            json.dumps(dict(cost.cases())["300Long"], indent=2) + "\n"
        ).encode(),
        "NextCheck.py": source("tools/offerwatch_renew_firstlook_next.py"),
        "README.ko.md": source("pilot/renew-firstlook.ko.md").replace(
            b"../docs/renew-firstlook.ko.html", b"renew-firstlook.ko.html"
        ),
        "renew-firstlook.ko.html": source("docs/renew-firstlook.ko.html"),
        "games.csv": base.csv(base.frozen()["calculator"]),
        "cosmetics.csv": base.csv(demand.frozen()["calculator"]),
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

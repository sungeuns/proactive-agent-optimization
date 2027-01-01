"""Rebuild the one-product offline demo with its own WordPress installer archive."""

import json
import sys
from hashlib import sha256

from . import catch_renew_firstbadge as shop
from . import catch_renew_firstbadge_sale as sale
from . import catch_renew_firstbadge_watch_live as agent
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstBadge.zip"
PIN = "2f7eb36e12e8920062f30dacc62002359d7d7081cba0e8b68be07755cb851a30"
need = agent.need


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def files():
    page = shop.check()
    receipts = sale.check()
    observed = source("results/measured/catch-renew-firstbadge-watch.json")
    need(sha256(observed).hexdigest() == PIN)
    checks = agent.validate(json.loads(observed))
    cases = source("examples/firstbadge.json")
    trial = source("examples/firstbadge-watch.json")
    need(agent.watch.evaluate(trial) == "check")
    plugin = "offerwatch-firstbadge/offerwatch-firstbadge.php"
    return {
        "README.ko.md": source("pilot/renew-firstbadge.ko.md").replace(
            b"../docs/renew-firstbadge.ko.html", b"renew-firstbadge.ko.html"
        ),
        "renew-firstbadge.ko.html": source("docs/renew-firstbadge.ko.html"),
        "Badge.py": source("tools/offerwatch_renew_firstbadge.py"),
        "Watch.py": source("tools/offerwatch_renew_firstbadge_watch.py"),
        "watch.json": trial,
        "cases.json": cases,
        "example.json": encode(json.loads(cases)[0]["data"]),
        "offerwatch-firstbadge.zip": _zip({plugin: source("woocommerce/" + plugin)}),
        "observed.json": encode(
            {
                "scope": "Local simulated products and local browser displays only",
                "pages": page["totals"],
                "versions": page["versions"],
                "sales": receipts,
                "watch": dict(
                    zip(("first", "changed", "stopped"), checks, strict=True)
                ),
                "externalMessages": 0,
                "orders": 0,
            }
        ),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as out:
            out.write(data)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            need(path.read_bytes() == data)
    print(KIT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()

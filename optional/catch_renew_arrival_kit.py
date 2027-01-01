"""Bundle the first-day watch, local MCP host, four inputs and offline walkthrough."""

import sys

from tools import offerwatch_renew_arrival as arrival

from .catch_renew_arrival_app import APP, package
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Arrival.zip"


def bundle():
    files = {
        APP.name: package(),
        "실습.html": source("docs/renew-arrival.ko.html"),
        "시작.ko.md": source("pilot/renew-arrival.ko.md"),
    }
    for name in ("try.py", "seller.csv", "observer.csv", "watch.csv", "cart.csv"):
        files[name] = source("examples/renew-arrival/" + name)
    key, cap, minimum = arrival.watch(files["watch.csv"])
    cart = arrival.cart(files["cart.csv"])
    need(cart[:3] == key and cart[3] == 9 and cart[-1] == 1)
    need(
        arrival.exercise(
            files["seller.csv"], files["observer.csv"], cap, minimum, cart[-2], True
        )
        == "candidate"
    )
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(paths and all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()

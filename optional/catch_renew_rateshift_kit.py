"""Assemble the exact tested, offline Korean demonstration and CSV examples."""

import json
import sys

from tools import offerwatch_renew_rateshift_pilot as pilot

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-RateShift.zip"


def bundle():
    files = {
        "실습.html": source("docs/renew-rateshift.ko.html"),
        "시작.ko.md": source("pilot/renew-rateshift.ko.md"),
        **{
            n: source("examples/renew-rateshift/" + n)
            for n in ["shop.csv", "watch.csv", "carts.csv"]
        },
        **{
            n: source("tools/" + n)
            for n in [
                "offerwatch_renew_rateshift.py",
                "offerwatch_renew_rateshift_pilot.py",
                "offerwatch_renew_rateshift_hooks.php",
            ]
        },
    }
    files["notice.json"] = (
        pilot.publish(
            files["shop.csv"],
            "demo",
            "63122",
            5,
            pilot.STAMP,
            pilot.STAMP + 60000,
            4000,
            100000,
            95000,
        )
        + b"\n"
    )
    need(len(json.loads(files["notice.json"])["rows"]) == 7)
    need(
        pilot.inspect(
            files["notice.json"],
            files["watch.csv"],
            pilot.STAMP + 50,
            files["carts.csv"],
        )
        == pilot.example()
    )
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    candidates = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(candidates and all(p.read_bytes() == raw for p in candidates))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()

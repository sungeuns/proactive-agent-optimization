"""Rebuild and check the daily and hourly practice cases."""

import sys

from tools import offerwatch_renew_usual_pilot as pilot

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_roster_kit import guarded

KIT = ROOT / "artifacts/OfferWatch-Usual.zip"


def bundle():
    files = {
        "OfferWatch-CartChecks.pyz": guarded(),
        "실습.html": source("docs/renew-usual.ko.html"),
        "시작.ko.md": source("pilot/renew-usual.ko.md"),
    }
    for name in ("week", "return", "terms", "watch", "receipts", "cart", "hours"):
        files[name + ".csv"] = source("examples/renew-usual/" + name + ".csv")
    for mod in (
        "usual",
        "usual_dates",
        "usual_pilot",
        "reprice",
        "reprice_pilot",
        "reprice_duration",
    ):
        n = "offerwatch_renew_" + mod + ".py"
        files[n] = source("tools/" + n)
    for fmt in ("html", "json"):
        packet = pilot.publish(files["week.csv"], files["terms.csv"], fmt)
        files["notice." + fmt] = packet
        for limit, hint in ((None, None), (4, 115)):
            need(
                pilot.check(
                    packet,
                    fmt,
                    files["watch.csv"],
                    files["receipts.csv"],
                    files["cart.csv"],
                    1800000001000,
                    limit=limit,
                    hint=hint,
                )["candidate"]
            )
    need(pilot.demo()["confirmed"] == 1)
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

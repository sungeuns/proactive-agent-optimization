"""Rebuild the offline evidence converter, dashboard and MCP exercise."""

import sys

from tools import offerwatch_renew_reprice_pilot as pilot

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_roster_kit import guarded

KIT = ROOT / "artifacts/OfferWatch-Reprice.zip"


def bundle():
    csv = source("examples/renew-reprice/observations.csv")
    files = {
        "실습.html": source("docs/renew-reprice.ko.html"),
        "시작.ko.md": source("pilot/renew-reprice.ko.md"),
        "observations.csv": csv,
        "watch.csv": source("examples/renew-reprice/watch.csv"),
        "cart.csv": source("examples/renew-reprice/cart.csv"),
        "OfferWatch-CartChecks.pyz": guarded(),
        **{
            name: source("tools/" + name)
            for name in (
                "offerwatch_renew_reprice.py",
                "offerwatch_renew_reprice_duration.py",
                "offerwatch_renew_reprice_pilot.py",
                "offerwatch_renew_reprice_events.php",
                "offerwatch_renew_rateshift_hooks.php",
            )
        },
    }
    for fmt in ("html", "json"):
        packet = pilot.convert("publish", csv, fmt)
        need(pilot.convert("convert", packet, fmt) == csv)
        need(
            pilot.check(
                packet, fmt, files["watch.csv"], files["cart.csv"], 1800000002000
            )
            == {"candidate": False, "reason": "small_change"}
        )
        files["notice." + fmt] = packet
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

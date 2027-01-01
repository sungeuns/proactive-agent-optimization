"""Bundle the multi-source watch, calendar audit, local MCP host and offline walkthrough."""

import sys

from tools import offerwatch_renew_stitch as stitch

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_stitch_app import APP, package

KIT = ROOT / "artifacts/OfferWatch-Stitch.zip"


def bundle():
    files = {
        APP.name: package(),
        "실습.html": source("docs/renew-stitch.ko.html"),
        "시작.ko.md": source("pilot/renew-stitch.ko.md"),
        "calendar.py": source("tools/offerwatch_renew_stitch_calendar.py"),
        "slots.py": source("tools/offerwatch_renew_stitch_slots.py"),
        "agreement.py": source("tools/offerwatch_renew_stitch_agreement.py"),
    }
    for name in (
        "try.py",
        "offer.json",
        "clock-A.csv",
        "clock-B.csv",
        "clock-C.csv",
        "seller.csv",
        "A.csv",
        "B.csv",
        "C.csv",
        "calendar.csv",
        "observations.csv",
        "watch.csv",
        "cart.csv",
    ):
        files[name] = source("examples/renew-stitch/" + name)
    key, cap, minimum = stitch.a.watch(files["watch.csv"])
    cart = stitch.a.cart(files["cart.csv"])
    need(cart[:3] == key and cart[3] == 9 and cart[-1] == 1)
    need(
        stitch.exercise(
            files["seller.csv"],
            [files[x + ".csv"] for x in "ABC"],
            cap,
            minimum,
            cart[-2],
            True,
            "vote",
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

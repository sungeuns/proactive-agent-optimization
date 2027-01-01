"""Reproducible price and shipping audit kit for sellers and persistent watches."""

import sys

from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_adjust as fees
from tools import offerwatch_renew_daybook_agent as agent
from tools import offerwatch_renew_daybook_woo as woo

from .catch_renew_daybook_app import APP, package
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Daybook.zip"


def bundle():
    files = {
        APP.name: package(),
        "실습.html": source("docs/renew-daybook.ko.html"),
        "시작.ko.md": source("pilot/renew-daybook.ko.md"),
        "prices.py": source("tools/offerwatch_renew_daybook.py"),
    }
    for module in ("woo", "adjust", "keep"):
        files[module + ".py"] = source(
            "tools/offerwatch_renew_daybook_" + module + ".py"
        )
    for name in (
        "try.py",
        "watch.csv",
        "cart.csv",
        "week.csv",
        "woo.csv",
        "extras.csv",
    ):
        files[name] = source("examples/renew-daybook/" + name)
    key, cap, minimum = agent.a.watch(files["watch.csv"])
    cart = agent.a.cart(files["cart.csv"])
    need(cart[:3] == key and cart[3] == 9 and cart[-1] == 1)
    day = "2026-12-23"
    daily, info = woo.convert(files["woo.csv"], key[0], key[2], day, 4000)
    adjusted = fees.adjust(daily, files["extras.csv"], day)
    need(info["converted"] == 20 and b"RP-12,63122,106000,1" in adjusted)
    checks = book.exercise(files["week.csv"], cap, minimum)
    need(checks[0] == [key[1], "candidate", "candidate"])
    need(sum(x[1] == "hold" and x[2] == "candidate" for x in checks) == 2)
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

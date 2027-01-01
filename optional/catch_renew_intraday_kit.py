"""Portable seller/agent experiment, examples and time-sensitive change checks."""

import sys

from tools import offerwatch_renew_intraday as spans
from tools import offerwatch_renew_intraday_feed as feed
from tools import offerwatch_renew_intraday_packet as packet
from tools import offerwatch_renew_intraday_signal as signals

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_intraday_app import APP, package

KIT = ROOT / "artifacts/OfferWatch-Intraday.zip"


def bundle():
    files = {
        APP.name: package(),
        "시작.ko.md": source("pilot/renew-intraday.ko.md"),
        "실습.html": source("docs/renew-intraday.ko.html"),
        "intervals.py": source("tools/offerwatch_renew_intraday.py"),
        "shift_watch.py": source("tools/shift_watch.py"),
        "signals.py": source("tools/offerwatch_renew_intraday_signal.py"),
    }
    for name in ("feed", "packet", "wait"):
        files[name + ".py"] = source("tools/offerwatch_renew_intraday_" + name + ".py")
    for name in (
        "try.py",
        "periods.csv",
        "intervals.csv",
        "hourly.csv",
        "watch.csv",
        "cart.csv",
        "week.csv",
    ):
        files[name] = source("examples/renew-intraday/" + name)
    row, periods = feed.parse(files["periods.csv"])
    need(spans.parse(files["intervals.csv"]) == spans.normalize(periods))
    body = packet.packet(row, periods, 1200)
    need(packet.decode(body)[0] == row)
    need(len(signals.parse(files["hourly.csv"])) == 10)
    for fmt in ("html", "json"):
        doc = feed.compile_offer(files["periods.csv"], "2026-12-30", 1200, fmt)
        need(feed.agent.decode(doc) == (row, spans.select(periods, 1200), 1200))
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

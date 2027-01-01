"""Rebuild a deterministic, offline price-window kit from verified shop records."""

import argparse
import hashlib

from tools.sale_times import require

from . import lantern_latch_pulse_gap_display_kit as display
from . import lantern_latch_pulse_gap_window_shop as shop

ROOT = display.ROOT
NAME = "OfferWatch-Window.zip"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-gap-window.ko.md"
ENGINE = ROOT / "tools/lantern_latch_pulse_gap_window.cjs"
REQUESTS = """item,rev,at_ms,total_krw,in_stock
BOOK,1,0,100000,1
BOOK,2,1000,95000,1
BOOK,3,4000,100000,1
BOOK,4,15000,93000,1
"""
TERMS = "item,rev,at_ms,sale_end_ms,firm_until_ms"
CASES = ("long", "short", "hold", "breach")


def examples():
    """Anchor terms to the same enrollment end as the three display CSVs."""
    doc = shop.read()
    result = {}
    for case in CASES:
        row = next(r for r in doc["cases"] if r["case"] == case)
        zero = max(item["end"] for item in row["init"].values())
        first = next(t for arm, t, _ in row["choices"] if arm == "B")
        terms = row["terms"][1]
        sale = terms["sale_end_ms"] - zero
        firm = terms["firm_until_ms"] - zero
        text = f"{TERMS}\nSKU0000,2,{first - zero},{sale},{firm}\n"
        result[case] = [*shop.inputs(doc, case), text]
    return result


def build():
    sources = {
        "START.ko.md": GUIDE.read_bytes(),
        "OfferWatch-Display.cjs": display.ENGINE.read_bytes(),
        "OfferWatch-Window.cjs": ENGINE.read_bytes(),
        "requests.csv": REQUESTS.encode("ascii"),
    }
    for case, group in examples().items():
        for name, text in zip(
            ("watch", "prices", "screen", "terms"), group, strict=True
        ):
            sources[f"{case}/{name}.csv"] = text.encode("ascii")
    return display.archive({"OfferWatch-Window/" + k: v for k, v in sources.items()})


def verify(raw):
    require(raw == build())
    for path in (FILE, ROOT / NAME):
        if path.exists():
            require(path.resolve() == path and path.read_bytes() == raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    data = build()
    if parser.parse_args().build:
        require(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(data)
    verify(data)
    print(NAME, len(data), hashlib.sha256(data).hexdigest())

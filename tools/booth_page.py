"""Build a self-contained Korean calculator from verified aggregate counters."""

import argparse
import json
from pathlib import Path

from optional import booth_transfer as study
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/booth.ko.html"


def build():
    page = (HERE / "booth_ui.html").read_text()
    for name, text in {
        "SAMPLE": json.dumps((HERE.parent / "examples/booth/cart.csv").read_text()),
        "ENGINE": (HERE / "booth_pairs.cjs").read_text(),
        "CSS": (HERE / "booth_ui.css").read_text(),
        "JS": (HERE / "booth_ui.js").read_text(),
        "DATA": json.dumps(
            study.load()["windows"], separators=(",", ":"), allow_nan=False
        ),
    }.items():
        marker = "{{" + name + "}}"
        require(page.count(marker) == 1 and "</" not in text.lower())
        page = page.replace(marker, text)
    return page.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = build()
    require(PAGE.resolve() == PAGE)
    if args.check:
        require(PAGE.read_bytes() == data, "Run python3 -B -m tools.booth_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()

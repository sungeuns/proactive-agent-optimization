"""Embed the offline seller quote simulator and month-level replay results."""

import argparse
import json
from pathlib import Path

from optional import sieve as lab
from optional import sieve_demand as replay
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/sieve.ko.html"


def measured():
    # Only public terms and held-out fee sums from synthetic guest carts.
    for name, shop in zip("AB", lab.load()["shops"], strict=True):
        ticks = []
        for case in shop["cases"]:
            full = case["seller"]["full"][2]
            ticks.append([[*row, sum(full[row[0]][:2])] for row in case["items"]])
        yield {
            "scope": name + ".63122",
            "caps": [[k, 10000 + i] for i, k in enumerate(lab.KEYS)],
            "ticks": ticks,
        }


def evidence():
    rows = replay.load()
    reference = replay.stow.load()
    history = {}
    for month in ("all", *rows["months"]):
        merged = month == "all"
        result = replay.totals(rows) if merged else rows["months"][month]
        base = replay.stow.totals(reference) if merged else reference["months"][month]
        history[month] = {
            "catalog": result["catalog"],
            "carts": {k: v["carts"] for k, v in result["five"].items()},
            "base": replay.costs(base, "five", 0),
            "poll": replay.poll(base),
            "known": replay.poll(base, known=True),
        }
    return {
        "history": history,
        "stores": list(measured()),
        "sample": (HERE.parent / "examples/sieve/public.json").read_text().strip(),
    }


def build():
    page = (HERE / "sieve_ui.html").read_text()
    for key, value in {
        "MODEL": (HERE / "sieve.cjs").read_text(),
        "JS": (HERE / "sieve_ui.js").read_text(),
        "CSS": (HERE / "sieve_ui.css").read_text(),
        "DATA": json.dumps(evidence(), separators=(",", ":"), allow_nan=False),
    }.items():
        tag = "{{" + key + "}}"
        require(
            page.count(tag) == 1
            and "</script" not in value.lower()
            and "</style" not in value.lower()
        )
        page = page.replace(tag, value)
    return page.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = build()
    require(PAGE.resolve() == PAGE)
    if args.check:
        require(PAGE.read_bytes() == data, "Run python3 -B -m tools.sieve_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()

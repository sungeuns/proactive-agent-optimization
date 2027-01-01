"""Replay longer identifiers over recorded paired guest rows in the isolated reader."""

import argparse
import json

from tools.woo_list import build

from .lean import REPORT as LEAN
from .prices import REPORT as PRICES
from .prices import sweep

REPORT = PRICES.with_name("woo-price-width.json")
WIDTHS = ((5, 0), (12, 0), (12, 10**9), (24, 10**9), (64, 10**9))


def paired(width, shift):
    raw = json.loads(LEAN.read_bytes())["stores"]["48"]["full"]["pages"][0]
    native = [
        r | {"id": r["id"] + shift, "sku": "OW-" + str(i).zfill(width - 3)}
        for i, r in enumerate(raw)
    ]
    return {
        "native": native,
        "prices": build([native], "lab-kr", 1907557260, 1907557290),
    }


def run():
    rows = []
    for width, shift in WIDTHS:
        reader = sweep(paired(width, shift))
        rows.append({"sku_width": width, "shift": shift, "reader": reader})
        print(
            width,
            shift,
            {
                l: {k: r["complete"] for k, r in t.items()}
                for l, t in reader["limits"].items()
            },
            flush=True,
        )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    rows = run()
    if args.save:
        REPORT.write_text(
            json.dumps(rows, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )

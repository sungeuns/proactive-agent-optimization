"""Render a standalone Korean lab using measured displays and archived aggregate cells."""

import argparse
import json
from pathlib import Path

from optional import rebound as lab
from optional import rebound_anchor as anchor
from optional import rebound_history as history
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/rebound.ko.html"


def evidence():
    outcomes = {}
    data = lab.load()["shops"]
    for shop, letter in zip(data, "AB", strict=True):
        for name, stop in shop["stops"].items():
            cases = shop["cases"]
            missing = {
                sku
                for sku in lab.KEYS
                if next(
                    (
                        i
                        for i, c in enumerate(cases, 1)
                        if c["seller"][2][sku][2] <= 10000
                    ),
                    None,
                )
                == stop
            }
            another = {
                sku
                for sku in missing
                if any(c["seller"][2][sku][2] <= 10000 for c in cases[stop:])
            }
            counts = {}
            for arm in lab.ROUTES:
                found = {
                    label.split(".")[1]
                    for c in cases[stop - 1 :]
                    for label, _, start, end, _ in c["screen"]["runs"]
                    if label.split(".")[0] == name + arm and end - start >= 500
                }
                counts[arm] = len(missing & found)
            require(counts["all"] == len(another) and counts["fast"] == len(missing))
            outcomes[letter + str(stop)] = {
                "lost": len(missing),
                "another": len(another),
                "counts": counts,
            }
    path = [c["seller"][2]["X31"][2] for c in data[0]["cases"]]
    arch = {}
    for mode in history.MODES:
        values = history.totals(history.load(), mode)
        arch[mode] = {
            "eligible": values["stats"]["hits"],
            "series": {k: values["depth"][k] for k in ["1", "2", "3", "68"]},
        }
    prior = anchor.load()
    charges = anchor.totals(prior, "often")
    cost = {
        "poll": charges["direct"],
        "items": sum(row["catalog"]["active"] for row in prior["months"].values()),
        "days": sum(row["catalog"]["active_days"] for row in prior["months"].values()),
        **{
            name: charges["policies"][name]["requests"]
            for name in ("two", "all_drop", "drop", "five")
        },
    }
    return {"shops": outcomes, "price": path, "archive": arch, "cost": cost}


def build():
    page = (HERE / "rebound_ui.html").read_text()
    for key, value in {
        "STYLE": (HERE / "rebound_ui.css").read_text(),
        "MODEL": (HERE / "rebound.cjs").read_text(),
        "WINDOW": (HERE / "rebound_window.cjs").read_text(),
        "DROP": (HERE / "rebound_drop.cjs").read_text(),
        "JS": (HERE / "rebound_ui.js").read_text(),
        "DATA": json.dumps(evidence(), separators=(",", ":")),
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
    result = build()
    require(PAGE.resolve() == PAGE)
    if args.check:
        require(
            result == PAGE.read_bytes(), "Rebuild with python3 -B -m tools.rebound_page"
        )
    else:
        PAGE.write_bytes(result)
    print(PAGE.name, len(result), "bytes")


if __name__ == "__main__":
    main()

"""Build a self-contained comparison from the two timed shipping experiments."""

import argparse
import json
from pathlib import Path

from optional import fare, fare_late
from tools.sale_times import require, unique

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/fare.ko.html"


def sources(module):
    require(fare.digest(module.OUT) == module.PIN)
    data = json.loads(module.OUT.read_bytes(), object_pairs_hook=unique)
    require(data["plan"] == fare.digest(module.PLAN))
    require([s["reverse"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0)
        yield shop["cases"]


def screen(rows, log, truth, duration):
    eligible = {
        s: f"{int(t):,}원"
        for s, p, t, f in truth
        if int(t) <= 101000 and int(p) <= 98000 and int(f) <= 6000
    }
    require(log["remaining"] == log["late"] == 0)
    checks = [s for call in rows["checks"] for s in call["items"]]
    require(len(checks) == len(set(checks)))
    cells = {s: -1 for s in checks}
    for s, value, a, b, n in log["runs"]:
        require(
            s in eligible
            and value == eligible[s]
            and cells[s] == -1
            and 0 <= a <= b < duration
            and n > 0
        )
        cells[s] = b - a
    return [cells.get(s, -2) for s in fare.ITEMS]


def project():
    stores = []
    for cases in sources(fare):
        require(set(cases) == set(fare.CASES))
        items = {}
        for key, c in cases.items():
            require(c["rules"] == list(fare.scene(key)))
            require(c["truth"] == fare.expected(c["rules"][-1]))
            paths = {
                p["id"]: screen(p, p["screen"], c["truth"], 2000) for p in c["results"]
            }
            items[key] = {
                "terms": [r["fee"] for r in c["rules"]],
                "free": c["rules"][-1]["threshold"],
                "paths": [paths[p] for p in fare.PATHS],
            }
        stores.append(items)
    timing = []
    for cases in sources(fare_late):
        rows = []
        for c in cases:
            path = c["record"]
            truth = fare.expected(fare.policy(c["final"]))
            cells = screen(path, c["screen"], truth, c["duration"])
            rows.append(
                [
                    c["final"],
                    c["duration"],
                    c["mode"],
                    c["check"][0] - c["start"],
                    c["check"][1] - c["start"],
                    path["sent"],
                    cells,
                ]
            )
        require(len(rows) == len(fare_late.CASES))
        timing.append(rows)
    return {
        "stores": stores,
        "timing": timing,
        "items": fare.ITEMS,
        "prices": fare.fold.tray.PRICES,
    }


def build():
    data = json.dumps(project(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return (
        (HERE / "fare.html")
        .read_text()
        .replace("{{DATA}}", data)
        .replace("{{JS}}", (HERE / "fare_ui.js").read_text())
        .encode()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = build()
    if args.check:
        require(OUT.read_bytes() == body)
    else:
        OUT.write_bytes(body)
    print("Shipping · 18 paired sales and 24 timing trials", len(body))


if __name__ == "__main__":
    main()

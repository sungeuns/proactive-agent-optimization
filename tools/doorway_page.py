"""Generate the offline Korean comparison from validated measurements and cohorts."""

import argparse
import json
from pathlib import Path

from optional import doorway as lab
from optional import doorway_burst as burst
from optional import doorway_demand as cosmetics
from optional import doorway_transfer as electronics
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/doorway.ko.html"


def budgets():
    raw = burst.load()
    timeline = {
        "all": raw["months"],
        "later": {k: v for k, v in raw["months"].items() if k != "2019-Nov"},
        **{month: {month: rows} for month, rows in raw["months"].items()},
    }
    data = {}
    for period, months in timeline.items():
        for band in ("all", "larger"):
            r = burst.totals({"months": months}, None if band == "all" else band)
            data[period + "/" + band] = {
                "n": r["base"]["first"],
                "buyers": r["base"]["buyers"],
                **{
                    name: [
                        r["modes"][name][k]
                        for k in ("exact", "eventual", "reads", "carts", "gain", "loss")
                    ]
                    for name in ("single", "one", "burst4", "burst8", "fresh8", "busy8")
                },
            }
    return data


def evidence():
    stores = []
    for shop in lab.load()["shops"]:
        rows = []
        for t in shop["trials"]:
            cells = {}
            for mode in lab.MODES:
                actions = []
                for step in t["rounds"]:
                    r = step["results"].get(mode)
                    actions.append(
                        [r["kind"], r.get("quote", {}).get("total")]
                        if r
                        else ["stop", None]
                    )
                frames = [r[2] for r in t["screen"]["runs"] if r[0] == mode]
                cells[mode] = [frames[0] if frames else None, actions]
            rows.append([t["kind"], t["index"], cells])
        stores.append(rows)
    history = electronics.load()
    transfers = {}
    for rate in [10, 100]:
        for campaign in electronics.CAMPAIGNS:
            base, methods = electronics.totals(history, rate, campaign)
            transfers[f"{rate}/{campaign}"] = {
                "n": base["eligible"],
                "hits": [
                    [methods[m]["first"], methods[m]["first"] + methods[m]["later"]]
                    for m in (
                        "page",
                        "one_bootstrap",
                        "one_descriptor",
                        "one_inline",
                        "one_native",
                    )
                ],
            }
    archive = cosmetics.load()
    groups = {}
    for key in ("all", *cosmetics.BANDS):
        r = cosmetics.totals(archive, None if key == "all" else key)
        groups[key] = {
            "n": r["base"]["first"],
            "pairs": r["base"]["pairs"],
            **{
                mode: [
                    [r[mode][k]["exact"], r[mode][k]["eventual"]]
                    for k in ("single", "learn", "document", "stable", "native")
                ]
                for mode in ("one", "two", "open", "two_open")
            },
        }
    return {
        "period": lab.PERIOD,
        "budgets": budgets(),
        "stores": stores,
        "electronics": transfers,
        "cosmetics": groups,
    }


def build():
    doc = (HERE / "doorway_ui.html").read_text()
    for k, v in {
        "DATA": json.dumps(evidence(), separators=(",", ":")),
        "CSS": (HERE / "doorway_ui.css").read_text(),
        "JS": (HERE / "doorway_ui.js").read_text(),
    }.items():
        token = "{{" + k + "}}"
        require(
            doc.count(token) == 1
            and "</script" not in v.lower()
            and "</style" not in v.lower()
        )
        doc = doc.replace(token, v)
    return doc.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = build()
    require(PAGE.resolve() == PAGE)
    if parser.parse_args().check:
        require(PAGE.read_bytes() == data, "Rebuild tools.doorway_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")

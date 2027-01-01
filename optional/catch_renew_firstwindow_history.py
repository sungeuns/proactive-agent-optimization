"""Compare exact, public and selectively queried history on two marketplace panels."""

import argparse
import json

from . import catch_renew_firstwindow_history_delay as delay
from . import catch_renew_firstwindow_history_once as once
from . import catch_renew_firstwindow_history_source as source
from . import catch_renew_firstwindow_history_wake as wake

need = source.need
ROOT = source.ROOT
RAW = ROOT / "results/measured/catch-renew-firstwindow-history.json"
OUT = ROOT / "results/catch-renew-firstwindow-history.json"
PIN = "fb7f5ed4b3ab7dfc2154c69a1f5293e5754ed62d0d3caa40d0cf1325bb81c66f"
GAPS = ("48", "168", "336")


def counts(record, names):
    need(set(record) == set(names))
    need(all(type(x) is int and x >= 0 for x in record.values()))


def score(r, gap, pct):
    counts(r, source.FIELDS)
    first, out, live = r["first"], r["out"], r["live"]
    inside = first - out
    duplicates = inside - live
    need(0 <= r["expired"] <= out and duplicates >= 0)
    need(r["wide"] == live + r["wrong"] and r["wrong"] <= duplicates)
    need(r["checked"] <= live == r["exact"] == r["hybrid"])
    if pct == "0":
        need(r["wrong"] == 0 and r["checked"] == live)
    need(r["raw"] <= r["changes"] <= r["A"] <= live)
    need(r["B"] <= live and r["C"] <= live)
    need(live - r["A"] <= r["asks"] <= inside - r["A"])
    need(first <= r["reads"] <= 2 * int(gap).bit_length() * first)
    need(r["asks"] <= r["askReads"] <= 2 * int(gap).bit_length() * r["asks"])
    need(r["reads"] - r["askReads"] >= first - r["asks"])
    need(r["changeRows"] <= 15 * inside)
    for key in "ABC":
        need(r[key] <= r["rows" + key] <= r["changeRows"])
    for key in ("Products", "Shops"):
        n = r[key.lower()]
        missed = r["miss" + key]
        need(int(live > 0) <= n <= live)
        need(int(live > r["A"]) <= missed <= min(n, live - r["A"]))

    def alert(hit, false=0):
        return {"hit": hit, "miss": live - hit, "false": false}

    return {
        "first": first,
        "inside": inside,
        "continuous": duplicates,
        "live": live,
        "expired": r["expired"],
        "outsideWithoutReturn": out - r["expired"],
        "products": r["products"],
        "sellers": r["shops"],
        "missedByAProducts": r["missProducts"],
        "missedByASellers": r["missShops"],
        "methods": {
            "currentSilent": alert(0),
            "currentRepeat": alert(live, duplicates),
            "recent16": alert(r["raw"]),
            "changes16": alert(r["changes"]),
            **{"peaks16" + k: alert(r[k]) for k in "ABC"},
            "dayWide": alert(live, r["wrong"]),
            "dayChecked": alert(r["checked"]),
            "after": alert(r["exact"]),
            "selective": alert(r["hybrid"]),
        },
        "historyPairsForInside": {
            "recent16": 15 * inside,
            "changes16": r["changeRows"],
            **{"peaks16" + k: r["rows" + k] for k in "ABC"},
            "after": inside,
            "allAfterExcludingCurrent": (int(gap) - 1) * inside,
        },
        "after": {"queries": first, "nodes": r["reads"]},
        "selective": {
            "queries": r["asks"],
            "nodes": r["askReads"],
            "unnecessary": r["asks"] - (live - r["A"]),
        },
    }


def summarize(data):
    need(data == source.metadata() | {"files": data["files"]})
    ref = source.hour.load()["files"]
    need(set(data["files"]) == {"1", "2"})
    output = {"input": PIN, "panels": {}}
    for key, entry in data["files"].items():
        need(set(entry) == {"source", "sizes", "cells"})
        need(entry["source"] == ref[key]["source"])
        need(set(entry["sizes"]) == set(entry["cells"]) == set(GAPS))
        panel = output["panels"][str(2013 + int(key))] = {}
        for gap in GAPS:
            sizes = entry["sizes"][gap]
            counts(sizes, source.SIZES)
            need(sizes["anchors"] == sum(sizes[k] for k in source.SIZES[1:]))
            table = entry["cells"][gap]
            need(set(table) == {"5", "1", "0"})
            rows = {k: score(v, gap, k) for k, v in table.items()}
            need(rows["5"]["first"] <= rows["1"]["first"] <= rows["0"]["first"])
            need(rows["0"]["first"] == sizes["complete"])
            if panel:
                prior = list(panel.values())[-1]
                need(prior["coverage"]["anchors"] >= sizes["anchors"])
                need(
                    all(prior["discount"][k]["first"] >= rows[k]["first"] for k in rows)
                )
            panel[gap] = {"coverage": sizes, "discount": rows}
    return output


def encode(report):
    return (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()


def check(rebuild=False):
    need(source.hour.digest(RAW) == PIN)
    data = json.loads(RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    need(source.hour.digest(wake.RAW) == wake.PIN)
    extra = json.loads(wake.RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    need(source.hour.digest(once.RAW) == once.PIN)
    stopped = json.loads(once.RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    report = summarize(data)
    need(OUT.read_bytes() == encode(report))
    followup = wake.summarize(extra, report)
    need(wake.OUT.read_bytes() == encode(followup))
    first = once.summarize(stopped, extra)
    need(once.OUT.read_bytes() == encode(first))
    need(source.hour.digest(delay.RAW) == delay.PIN)
    histogram = json.loads(delay.RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    if rebuild:
        need((data, extra, stopped, histogram) == delay.rebuild())
    durations = delay.summarize(histogram, report, first)
    need(delay.OUT.read_bytes() == encode(durations))
    return report | {"followup": followup, "firstOnly": first, "durations": durations}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true")
    output = check(parser.parse_args().rebuild)
    for year, panel in output["panels"].items():
        for gap, scores in panel.items():
            r = scores["discount"]["5"]
            print(
                year,
                gap + "h",
                "first",
                r["first"],
                "live",
                r["live"],
                "recent / peaks A / after",
                *(r["methods"][m]["hit"] for m in ("recent16", "peaks16A", "after")),
                "day-wide repeats",
                r["methods"]["dayWide"]["false"],
                "extra lookups",
                r["selective"]["queries"],
            )

        policies = output["followup"]["panels"][year]["wake"]["5"]["complete"]
        print(
            year,
            "168h hourly / local cart checks",
            policies["hourly"]["checks"],
            policies["local"]["checks"],
            "public drops",
            policies["local"]["sent"],
        )

        stopped = output["firstOnly"]["panels"][year]["5"]["complete"]
        print(
            year,
            "until first valid return",
            stopped["hourly"]["checks"],
            stopped["local"]["checks"],
            "public drops",
            stopped["local"]["sent"],
        )

        print(
            year,
            "success Q1 / median / Q3, hours",
            *output["durations"]["panels"][year]["hoursQ1MedianQ3"],
        )

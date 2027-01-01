"""Anonymised PriceCatcher sample, local HTTP replay only when explicitly requested."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from tools.sale_times import require, unique

from . import pricewindow_panel as panel

MONTH = "2026-11"
OUT = panel.OUT.with_name("since-range.json")
PIN = "26c963dfbae083551f4a267c35a2b0a147fc5fb311519d8bc0cf7c5ac4af5e37"
MODES = ("common", "html", "whole", "part", "ignored")
GAPS = (1, 3, 7)
FIELDS = ("body", "request", "response")


def summary(records):
    output = {}
    for g in GAPS:
        visits = [r for r in records if (r["day"] - 16) % g == 0]
        result = {
            "visits": len(visits),
            "first": sum(r["first"][str(g)] for r in visits),
            "manifest": sum(r["manifest"] for r in visits),
        }
        for mode in MODES:
            costs = [
                r["stats"][
                    "whole"
                    if mode in ("part", "ignored") and g > 1 and r["day"] > 16
                    else mode
                ]
                for r in visits
            ]
            row = {k: sum(c[k] for c in costs) for k in FIELDS}
            row["total"] = sum(row.values())
            result[mode] = row
        output[str(g)] = result
    return output


def capture():
    catalog, days, _ = panel.load(MONTH)
    selected = set(sorted({p for p, _ in catalog.values()})[:100])
    keys = [k for k, (p, _) in catalog.items() if p in selected]
    snapshots = [
        [
            [f"S{catalog[k][0]}-{catalog[k][1]}", f"{day[k] // 100}.{day[k] % 100:02d}"]
            for k in keys
            if k in day
        ]
        for day in days
    ]
    registered = {k: days[15][k] for k in keys if k in days[15]}
    output = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".cjs"))],
        input=json.dumps(snapshots).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=150,
    )
    records = json.loads(output.stdout, object_pairs_hook=unique)
    for gap in GAPS:
        seen = set()
        for r in records[::gap]:
            today = days[r["day"]]
            fresh = {
                k for k, p in registered.items() if k in today and today[k] < p
            } - seen
            require(len(fresh) == r["first"][str(gap)])
            seen.update(fresh)
    return {
        "source": panel.prior.PINS[MONTH],
        "month": MONTH,
        "stores": len(selected),
        "catalog": len(keys),
        "registered": len(registered),
        "days": records,
        "plans": summary(records),
    }


def verify(data):
    require(
        data["source"] == panel.prior.PINS[MONTH]
        and data["month"] == MONTH
        and data["stores"] == 100
    )
    require(0 < data["registered"] <= data["catalog"] <= 50000)
    require([x["day"] for x in data["days"]] == list(range(16, 30)))
    for r in data["days"]:
        require(
            0 <= r["front"] <= r["rows"] <= data["catalog"]
            and r["front"] + r["rest"] == r["rows"]
        )
        require(set(r["first"]) == {str(g) for g in GAPS if (r["day"] - 16) % g == 0})
        require(all(0 <= v <= r["rows"] for v in r["first"].values()))
        require(r["first"]["1"] <= r["front"] and r["manifest"] > 0)
        s = r["stats"]
        require(set(s) == set(MODES))
        for mode, entry in s.items():
            require(entry["status"] == (206 if mode == "part" else 200))
            require(all(type(entry[k]) is int and entry[k] > 0 for k in FIELDS))
        require(s["whole"]["body"] == s["ignored"]["body"] > s["part"]["body"])
        require(s["part"]["request"] == s["ignored"]["request"] > s["whole"]["request"])
        require(s["part"]["response"] > s["whole"]["response"])
    require(data["plans"] == summary(data["days"]))
    require(
        all(
            0 <= plan["first"] <= data["plans"]["1"]["first"] <= data["registered"]
            for plan in data["plans"].values()
        )
    )
    return data


def check():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw, object_pairs_hook=unique))


def main():
    args = argparse.ArgumentParser(description=__doc__)
    group = args.add_mutually_exclusive_group()
    for flag in ("write", "check", "replay"):
        group.add_argument("--" + flag, action="store_true")
    flags = args.parse_args()
    if flags.write:
        data = verify(capture())
        OUT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(hashlib.sha256(OUT.read_bytes()).hexdigest())
    else:
        data = check()
        if flags.replay:
            require(capture() == data)
    print(data["catalog"], data["registered"], data["plans"])


if __name__ == "__main__":
    main()

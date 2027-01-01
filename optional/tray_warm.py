"""Paired tray_read wall time and SQL in a warm WooCommerce CLI process."""

import argparse
import json
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools.sale_times import require

from . import tray_store as tray

HERE = Path(__file__).resolve()
OUT = tray.OUT.with_name("tray-warm.json")
PIN = "e32b3f48144338031b8e99f8b61f2559e7c4ac17e06238de37f953fcee755989"
WIDTHS = (1, 5, 25)


def hooks():
    # The source is a CLI command ending in ow_reply()/exit. Use its unchanged
    # helper definitions in the generated temporary bootstrap, before dispatch.
    source = HERE.with_name("tray_store.php").read_text()
    marker = "\ntry {\n    tray_check(in_array($role, ['tray', 'tray_stats']"
    require(source.startswith("<?php\n") and source.count(marker) == 1)
    body = source.removeprefix("<?php\n").split(marker)[0]
    body = body.replace("__DIR__", json.dumps(str(HERE.parent)))
    return (
        "if (in_array($role,['tray_warm','tray_warm_audit'],true)) {\n"
        + body
        + "\nrequire "
        + json.dumps(str(HERE.with_suffix(".php")))
        + "; exit(1);\n}\n"
    )


def capture():
    lab = tray.bounds_store.lab
    with patch.object(lab, "HOOK", hooks() + lab.HOOK), tray.store() as (ask, _, _):
        tray.set_sale(ask)
        data = {"versions": ask("versions"), "source": tray.PIN, "sessions": []}

        def audit():
            data["sessions"].append(ask("tray_warm_audit")["sessions"])

        audit()
        for order in ("forward", "reverse"):
            data[order] = ask("tray_warm", reverse=order == "reverse")
            audit()
            print(order, data[order]["uniqueGuests"], data["sessions"], flush=True)
        data["orders"] = ask("orders")["count"]
        return data


def check(data):
    raw = tray.OUT.read_bytes()
    require(data["source"] == sha256(raw).hexdigest() == tray.PIN)
    reference = json.loads(raw)
    tray.check(reference)
    require(data["versions"] == reference["versions"] and data["orders"] == 0)
    require(data["sessions"] == [0, 0, 0])
    measurements = []
    for order, case in (("forward", "all"), ("reverse", "reverseAll")):
        panel = data[order]
        before = panel["preload"]
        require(
            before["rows"] == reference["cases"][case]["rows"] and before["width"] == 25
        )
        require(panel["uniqueGuests"] == 475 and len(panel["trials"]) == 6)
        require(
            {tuple(x["width"] for x in batch) for batch in panel["trials"]}
            == set(permutations(WIDTHS))
        )
        for batch in [[before], *panel["trials"]]:
            for obs in batch:
                require(obs["calls"] * obs["width"] == 25)
                require(
                    all(
                        type(obs[k]) is int and obs[k] > 0
                        for k in ("calls", "width", "ns", "sql")
                    )
                )
        measurements.extend({r["width"]: r for r in batch} for batch in panel["trials"])
    summary = {}
    for width in WIDTHS:
        ratios = [x[1]["ns"] / x[width]["ns"] for x in measurements]
        sql = [x[width]["sql"] for x in measurements]
        summary[width] = {
            "medianMs": round(median(x[width]["ns"] for x in measurements) / 1e6, 3),
            "sql": [min(sql), max(sql)],
            "speedup": [round(fn(ratios), 3) for fn in (min, median, max)],
            "atLeast10x": sum(x >= 10 for x in ratios),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = capture()
        check(data)
        with OUT.open("x") as file:
            file.write(json.dumps(data, separators=(",", ":")) + "\n")
    raw = OUT.read_bytes()
    digest = sha256(raw).hexdigest()
    if not args.capture:
        require(digest == PIN)
    print(digest, check(json.loads(raw)))
    if args.repeat:
        print("repeat", check(capture()))


if __name__ == "__main__":
    main()

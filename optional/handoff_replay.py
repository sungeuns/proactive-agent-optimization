"""Same five measured delays for every arm. Synthetic prices and readiness."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from tools import handoff_demo as d

from . import packing_check

FILE = Path(__file__).resolve().parents[1] / "results/handoff-replay.json"
SCENES = {
    "stable": (d.FREE, d.FREE),
    "waive": (d.FIRST, d.FREE),
    "raise": (d.FREE, d.FIRST),
    "pair": (d.TWO, d.TWO),
    "block": (d.FREE, d.ALL),
    "open": (d.ALL, d.FREE),
    "above": (d.ALL, d.ALL),
    "stock": (d.FREE, d.OUT),
    "unit": (d.FREE, d.PRICE),
}
POSITIONS = {"early": -1, "start": 0, "list": 1, "address": 2, "add": 3, "final": 4}
MODES = ("html", "next", "label", "list", "cart")


class Trial(d.Shop):
    def __init__(self, mode, *args):
        super().__init__(*args)
        self.mode = mode

    def product(self, i):
        row = super().product(i)
        # The quoted fee and transition are omitted entirely on plain pages.
        if self.mode == "html":
            return {k: row[k] for k in ("id", "sku")} | {
                "price_html": row["price_html"].split("<data")[0]
            }
        if self.mode == "label":
            return {k: row[k] for k in ("id", "sku", "price_html")}
        row.pop("price_html")
        if self.mode != "list":
            row["extensions"].pop(d.p.FIELD)
        return row

    def body(self, blank=False):
        data = super().body(blank)
        if self.mode != "cart":
            data.pop("extensions", None)
        return data


def timings():
    data = json.loads(packing_check.lab.REPORT.read_text())
    packing_check.verify(data)
    rows = []
    onset = []
    for name, case in data["cases"].items():
        lane = case["lanes"]["cart"]
        tick = lane["tick"]["result"]
        if len(tick["traffic"]) != 5:
            continue
        waits = [r[1] - r[0] for r in tick["traffic"]]
        lag = None
        if tick["alerts"]:
            frame = lane["frames"]
            lag = (
                case["epoch"]
                + frame["ticks"][frame["states"][1][0]]
                - tick["alerts"][0]["checked"]
            )
            onset.append(lag)
        rows.append({"case": name, "waits": waits, "lag": lag})
    assert len(rows) == 10 and len(onset) == 9
    for r in rows:
        r["render"] = r["lag"] or int(median(onset))
    return rows


def eligible(state):
    if state in (d.OUT, d.PRICE):
        return None
    return next((10 + i for i, cost in enumerate(state) if not cost), None)


def once(trace, scene, stage, mode, ready=3000, change=2500, render=True):
    before, after = SCENES[scene]
    shop = Trial(mode, before, after, change, trace["waits"], 11)

    def permit():
        shop.now = max(shop.now, ready)

    def clock():
        return d.T + shop.now

    try:
        result = d.h.evaluate(
            shop,
            d.POLICY,
            d.T - 6000,
            POSITIONS[stage],
            permit,
            clock,
            lambda: None,
            mode,
            True,
        )
    except (ValueError, KeyError):
        result = {"state": "rejected"}
    lag = trace["render"] if render else 0
    elapsed = max(ready, shop.now) + lag
    answer = None
    status = result["state"]
    if status == "checked":
        if elapsed > 5000:
            status = "late"
        elif result["values"][-1] == 100000:
            answer = result["item"]
        else:
            raise AssertionError("Unexpected cart amount")
    # Ready is the common opportunity time for a fixed denominator. An observed
    # display is also checked against the state at its own, possibly later instant.
    wanted = eligible(after if change <= ready else before)
    actual = eligible(after if change <= elapsed else before)
    shown = answer is not None
    wrong = shown and answer != actual
    return {
        "calls": len(shop.traffic),
        "address": int(len(shop.traffic) >= 3),
        "opportunity": int(wanted is not None),
        "shown": int(shown),
        "right": int(shown and answer == actual == wanted),
        "wrong": int(wrong),
        "changed_correct": int(shown and answer == actual and answer != wanted),
        "silent": int(not shown and wanted is None),
        "late": int(status == "late"),
        "rejected": int(status == "rejected"),
        "ms": elapsed if shown else 0,
    }


def series(traces, stage, mode, **kwargs):
    result = {}
    total = Counter()
    for scene in SCENES:
        sums = Counter()
        for trace in traces:
            sums.update(once(trace, scene, stage, mode, **kwargs))
        result[scene] = dict(sums)
        total.update(sums)
    return {"total": dict(total), "by_scene": result}


def evaluate():
    batches = timings()
    main = {stage: {m: series(batches, stage, m) for m in MODES} for stage in POSITIONS}
    # Vary readiness and change times separately. Never optimize the position
    # after observing the winning product or future charge.
    sensitivity = {
        f"{at}-{when}": {
            stage: series(batches, stage, "cart", ready=at, change=when)["total"]
            for stage in POSITIONS
        }
        for at in (0, 1500, 3000, 4000, 4500)
        for when in (0, 750, 1750, 2500, 3250, 3900, 4300, 4750)
    }
    ideal = {s: series(batches, s, "cart", render=False)["total"] for s in POSITIONS}
    return {"traces": batches, "main": main, "zero_lag": ideal, "timing": sensitivity}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    report = evaluate()
    if cli.parse_args().write:
        FILE.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    elif report != json.loads(FILE.read_text()):
        raise SystemExit("Unexpected change")
    for stage, row in report["main"].items():
        print(
            stage,
            {
                m: [r["total"][k] for k in ("right", "wrong", "late", "calls")]
                for m, r in row.items()
            },
        )

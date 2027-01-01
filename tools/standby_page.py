"""Publish observed frame intervals and paired anonymous observations for the CLI."""

import argparse
import json
from pathlib import Path

from optional import standby, standby_lag, standby_near
from tools.sale_times import require

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/standby.ko.html"
EXAMPLE = ROOT / "examples/standby/lag.json"


def traces(case):
    items = case["sample"][2]["items"]
    flat, special, limit = case["sample"][2]["zones"]["63122"]
    totals = {
        sku: int(unit) + (0 if int(unit) >= limit else special if member else flat)
        for sku, unit, _, member in items
    }
    frames = {}
    require(not case["screen"]["late"] and not case["screen"]["remaining"])
    for sku, cash, a, b, _ in case["screen"]["runs"]:
        require(sku not in frames and 0 <= a <= b < case["duration"])
        total = totals[sku]
        require(
            cash == f"{total:,}원"
            and total <= 10000
            and case["carts"][sku][2][2] == total
        )
        frames[sku] = [a, b]
    require(sum(t <= 10000 for t in totals.values()) == 4)
    return {sku: (value <= 10000, frames.get(sku)) for sku, value in totals.items()}


def panel(data):
    rows = []
    for store in data["stores"]:
        for case in store["cases"]:
            if case.get("cancel"):
                continue
            rows.append(
                [
                    case["duration"],
                    case["leg"] if "near" in case else case.get("leg", -1) * 3,
                    case["dense"],
                    ("relay" if case["near"] else "device")
                    if "near" in case
                    else case["kind"],
                    case["standby"],
                    len(case["carts"]),
                    [times for ok, times in traces(case).values() if ok],
                ]
            )
    return rows


def paired(data):
    def view(frame):
        return (
            []
            if frame is None
            else [
                {
                    "first_ms": frame[0],
                    "last_ms": frame[1],
                    "amount_ok": True,
                    "stock_ok": True,
                    "withdrawn": False,
                }
            ]
        )

    def cost(c):
        return {"save_ms": None, "idle_ms": None, "checks": len(c["carts"])}

    batches = []
    for shop in data["stores"]:
        cases = shop["cases"]
        for i in range(0, len(cases), 3):
            block = cases[i : i + 3]
            require(len({(c["leg"], c["duration"]) for c in block}) == 1)
            old, new = sorted(
                (c for c in block if c["standby"] == "json"), key=lambda c: c["kind"]
            )
            require(old["kind"] == "pool" and new["kind"] == "same")
            baseline, candidate = traces(old), traces(new)
            require(baseline.keys() == candidate.keys())
            pairs = []
            for sku, (ok, frame) in baseline.items():
                other, after = candidate[sku]
                require(ok == other)
                pairs.append(
                    {"eligible": ok, "baseline": view(frame), "candidate": view(after)}
                )
            batches.append(
                {
                    "deadline_ms": old["duration"],
                    "baseline": cost(old),
                    "candidate": cost(new),
                    "pairs": pairs,
                }
            )
    return {"source": "lab", "batches": batches}


def build():
    more = standby_lag.load()
    records = panel(standby.load()) + panel(more) + panel(standby_near.load())
    html = (ROOT / "tools/standby_ui.html").read_text()
    for k, v in [
        ("CSS", (ROOT / "tools/standby_ui.css").read_text()),
        ("JS", (ROOT / "tools/standby_ui.js").read_text()),
        ("DATA", json.dumps(records, separators=(",", ":"))),
    ]:
        token = "{{" + k + "}}"
        require(
            html.count(token) == 1
            and "</script" not in v.lower()
            and "</style" not in v.lower()
        )
        html = html.replace(token, v)
    return {
        OUT: html.encode(),
        EXAMPLE: (json.dumps(paired(more), separators=(",", ":")) + "\n").encode(),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    for path, blob in build().items():
        require(path.resolve() == path)
        if args.check:
            require(path.read_bytes() == blob, "Rebuild the offline screen panel")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        print(path.name, len(blob))


if __name__ == "__main__":
    main()

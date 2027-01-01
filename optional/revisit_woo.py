"""Genuine repeated native exports and isolated one-item Store API carts."""

import argparse
import csv
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from tools.sale_times import require

from . import lead_woo as native

PHASES = (
    "before",
    "sale",
    "shipping",
    "fee",
    "before_again",
    "sale_again",
    "shipping_again",
)
IDS = tuple(str(i) for i in range(10, 15))
ROLE = "if ($role==='revisit_woo') {require __DIR__.'/../revisit_woo.php';exit(1);}\n"
REPORT = native.REPORT.with_name("revisit-woo.json")


@contextmanager
def fixture():
    """Call f(phase) in PHASES order, then optionally 'close'. 'cart:10' always reads afresh."""
    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        native.shop() as (ask, ids, _),
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        require(list(ids.values())[:5] == list(range(10, 15)))
        stage = -1
        stages = PHASES + ("close",)
        last_at = 0
        cost = 4000

        def cart(key):
            if key not in IDS:
                return None
            row = ask("lead_woo", op="cart", id=int(key))
            if row["status"] != "added":
                return None
            require(
                row["id"] == int(key)
                and row["currency"] == "KRW"
                and row["decimals"] == row["tax"] == 0
            )
            require(row["total"] == row["unit"] + row["shipping"] + row["fee"])
            return {k: row[k] for k in ("sku", "unit", "shipping", "fee", "total")}

        def advance(phase):
            nonlocal stage, last_at, cost
            if phase.startswith("cart:"):
                return cart(phase[5:])
            if stage < 0 or stages[stage] != phase:
                require(stage + 1 < len(stages) and stages[stage + 1] == phase)
                if phase in ("sale", "before_again", "sale_again", "close"):
                    require(
                        ask("revisit_woo", op=phase)["active"]
                        == (phase not in ("before_again", "close"))
                    )
                    cost = 4000
                elif phase in ("shipping", "shipping_again"):
                    cost = ask("terms", cost=2500, threshold=100000)["fee"]
                elif phase == "fee":
                    require(ask("lead_woo", op="fee-on")["fee"] == 2200)
                stage += 1
            time.sleep(max(0, last_at + 1.01 - time.time()))
            export = ask("lead_woo", op="export", small=True)
            require(export["at"] > last_at)
            last_at = export["at"]
            snapshots = dict(zip(IDS, pool.map(cart, IDS), strict=True))
            require(all(snapshots.values()))
            return {
                "csv": export["csv"],
                "at": last_at,
                "cost": cost,
                "items": snapshots,
            }

        yield advance
        require(ask("orders")["count"] == 0)


LIMIT = 100000


def measure():
    phases = {}
    with fixture() as f:
        for phase in PHASES:
            begin = native.now()
            snap = f(phase)
            snapshot_end = native.now()
            repeated = {}
            for key in IDS:
                start = native.now()
                row = f("cart:" + key)
                repeated[key] = {"start": start, "end": native.now(), "row": row}
            phases[phase] = {
                "start": begin,
                "ready": snapshot_end,
                "copy": snap,
                "checks": repeated,
            }
            print(phase, [r["total"] for r in snap["items"].values()], flush=True)
        require(f("cart:15") is None)
        close = f("close")
        follow = {key: f("cart:" + key) for key in IDS}
    return {"phases": phases, "orders": 0, "close": close, "after_close": follow}


def catalog(phase, snapshot):
    """Reconstruct the dated public item fields from the actual five-row export."""
    rate = snapshot["cost"]
    export = csv.DictReader(
        io.StringIO(snapshot["csv"].removeprefix("\ufeff")), strict=True
    )
    require(tuple(export.fieldnames) == native.SELECTED)
    result = {}
    for r in export:
        key = r["ID"]
        require(key in IDS and key not in result)
        require(r["SKU"] == f"LEAD-{chr(55 + int(key))}")
        require(
            r["Published"] == "1" and r["Type"] == "simple" and r["In stock?"] == "1"
        )
        start = native.epoch(r["Date sale price starts"])
        end = native.epoch(r["Date sale price ends"])
        price = int(r["Regular price"])
        sale = phase not in ("before", "before_again") and key != "13"
        require(bool(r["Sale price"]) == sale)
        if sale:
            require(start <= snapshot["at"] < end)
            price = int(r["Sale price"])
        else:
            require(start is None and end is None)
        shipping = 0 if price >= LIMIT else rate
        result[key] = {
            "sku": r["SKU"],
            "unit": price,
            "shipping": shipping,
            "fee": 0,
            "total": price + shipping,
        }
    require(tuple(result) == IDS)
    return result


MODES = (
    "stale",
    "stale_check",
    "stale_exact",
    "current_exact",
    "direct_once",
    "direct",
)


def replay(data, mode, *, limited=False):
    """The snapshot carts label transitions. Timed second carts supply rechecks."""
    phases = data["phases"]
    armed = {
        k: v["total"] > LIMIT for k, v in phases["before"]["copy"]["items"].items()
    }
    prior = catalog("before", phases["before"]["copy"])
    issued = set()
    truth = set()
    expired = set()
    alerts = {}
    lookups = []
    for i, name in enumerate(PHASES[1:], 1):
        step = phases[name]
        changed = {} if name == "fee" else catalog(name, step["copy"])
        for key in IDS:
            token = f"{name}/{key}"
            # Only a direct, continuing user watch can use the direct arms.
            if limited and key == "10" and i >= 5:
                continue
            was = phases[PHASES[i - 1]]["copy"]["items"][key]
            actual = step["copy"]["items"][key]
            if was["total"] > LIMIT >= actual["total"]:
                truth.add(token)
            row = (prior if mode.startswith("stale") else changed).get(key)
            direct = mode.startswith("direct")
            if limited and (i, key) == (2, "13"):
                row = None
                changed.pop(key, None)
            if not direct and not (mode == "fallback_exact" and row is None):
                if row is None:
                    continue
                if row["total"] > LIMIT:
                    armed[key] = True
                    continue
                if not armed[key]:
                    continue
            if mode != "stale":
                lookup = step["checks"][key]
                lookups.append((token, lookup["end"] - lookup["start"]))
                live = lookup["row"]
                if live["total"] > LIMIT:
                    armed[key] = True
                    continue
                if mode.endswith("exact") and row is not None and row != live:
                    continue
                row = live
            if armed[key] and not (mode == "direct_once" and key in issued):
                issued.add(key)
                alerts[token] = row["total"]
                if row != actual:
                    expired.add(token)
            armed[key] = False
        if changed:
            prior = changed
    correct = truth.intersection(alerts) - expired
    return {
        "target": sorted(truth),
        "exact": sorted(correct),
        "missed": sorted(truth - correct),
        "extra_or_stale": sorted(set(alerts) - correct),
        "alerts": alerts,
        "lookups": [k for k, _ in lookups],
        "sum_ms": sum(ms for _, ms in lookups),
    }


def grade(data):
    import statistics

    phases = data["phases"]
    require(tuple(phases) == PHASES and data["orders"] == 0)
    initial = phases["before"]["copy"]
    require(data["close"]["items"] == data["after_close"] == initial["items"])
    require(data["close"]["cost"] == 4000 and data["close"]["csv"] == initial["csv"])
    require(data["close"]["at"] > phases["shipping_again"]["copy"]["at"])
    durations = []
    last = 0
    for i, (name, row) in enumerate(phases.items()):
        s = row["copy"]
        require(last <= row["start"] <= row["ready"])
        require(row["start"] // 1000 <= s["at"] <= row["ready"] // 1000)
        require(s["cost"] == (2500 if i in (2, 3, 6) else 4000))
        require(tuple(s["items"]) == tuple(row["checks"]) == IDS)
        issued = catalog(name, s)
        last = row["ready"]
        for key, entry in row["checks"].items():
            fee = 2200 if name == "fee" else 0
            expected = issued[key] | {"fee": fee, "total": issued[key]["total"] + fee}
            require(s["items"][key] == entry["row"] == expected)
            require(last <= entry["start"] <= entry["end"])
            durations.append(entry["end"] - entry["start"])
            last = entry["end"]
    for name in ("before", "sale", "shipping"):
        a, b = phases[name]["copy"], phases[name + "_again"]["copy"]
        require(a["items"] == b["items"] and a["at"] < b["at"])
        require((a["csv"] == b["csv"]) == (name == "before"))
    require(len({phases[k]["copy"]["csv"] for k in ("sale", "shipping", "fee")}) == 1)
    clean = {mode: replay(data, mode) for mode in MODES}
    delayed = {}
    for label in clean["direct"]["target"]:
        phase, key = label.split("/")
        index = PHASES.index(phase)
        if index == len(PHASES) - 1:
            continue
        a = phases[phase]["copy"]["items"][key]
        b = phases[PHASES[index + 1]]["checks"][key]["row"]
        delayed[label] = [a["total"], b["total"]]
    return {
        "median_check_ms": statistics.median(durations),
        "clean": clean,
        "delayed": delayed,
        "limited": {
            mode: replay(data, mode, limited=True)
            for mode in ("current_exact", "fallback_exact", "direct")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    data = measure() if fresh else json.loads(REPORT.read_bytes())
    score = grade(data)
    print(json.dumps(score, ensure_ascii=False))
    if fresh:
        REPORT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

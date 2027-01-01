"""Reconcile isolated Chromium registration receipts with the four WooCommerce reads."""

import hashlib
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured"
NAMES = ["current", "current_ld", "witness", "witness_ld", "start"]
PIN = "c741d37ad7ec6d296840f8346d9f347b85339721dd4964b3a3a7dc463527fa74"


def check(ok):
    if not ok:
        raise ValueError("Inconsistent browser/store trial")


def exact(a, b):
    check(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def products(b, i, relabel):
    since = b["enroll"]["since"]
    label = b["stamp"]
    check(
        type(since) is int and 0 < since < label and b["enroll"]["status"] == "stopped"
    )
    end = b["current"][0][4]
    all_rows = list(
        zip(*(b[k] for k in ("previous", "observed", "current", "normal")), strict=True)
    )
    check(len(all_rows) == 8)
    truth = []
    changed = []
    charges = {}
    for j, (prev, obs, now, last) in enumerate(all_rows):
        name = f"WX-{101 + j}"
        unit = 95000 - 100 * j
        charges[name] = unit + 4000
        check(0 < prev[3] < since < label < end < prev[4])
        exact(prev, [name, unit, True, prev[3], prev[4]])
        if (j - 2 * i) % 8 < 5:
            exact(obs, [name, 120000, False, 0, 0])
            truth.append(name)
        else:
            exact(obs, prev)
        exact(now, [name, unit, True, now[3], end])
        if relabel or name in truth:
            check(label < now[3] < b["runs"][0]["sent"])
            changed.append(name)
        else:
            exact(now[3], prev[3])
        exact(last, [name, 120000, False, now[3], end])
    return charges, truth, changed, end


def receipts(row, previous):
    exact([row["windows"], row["left"]], [0, 0])
    sent, start, done, observed = [row[k] for k in ("sent", "begin", "done", "checked")]
    check(all(type(n) is int for n in [sent, start, done, observed]))
    check(previous <= sent <= start <= done <= observed - 80)
    return observed


def on_time(row, end):
    checked = row["checked"]
    return (
        bool(row["checks"])
        and checked < end
        and all(r[2] > checked for r in row["checks"])
    )


def validate(doc, relabel=False):
    exact([doc["before"], doc["after"], len(doc["runs"])], [0, 0, 4])
    check(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["wordpress"] == "7.2"
    )
    check(doc["engine"] == "153.0.8010.12")
    totals = {
        f"{name}_{n}": {"hit": 0, "outside": 0, "all": 0, "on_time": 0, "checks": 0}
        for name in NAMES
        for n in (1, 5)
    }
    times = {1: [], 5: []}
    margin = []
    last = 0
    for i, b in enumerate(doc["runs"]):
        check(last < b["enroll"]["since"])
        charges, target, changed, end = products(b, i, relabel)
        order = [(n + 3 * i) % 10 for n in range(10)]
        exact([r["id"] for r in b["runs"]], order + [5, 10, 11])
        last = b["stamp"]
        for row in b["runs"][:10]:
            last = receipts(row, last)
            index = row["id"]
            f, odd = divmod(index, 2)
            cap = 5 if odd else 1
            eligible = list(charges) if f < 2 else target if f < 4 else changed
            chosen = sorted(eligible, key=charges.get)[:cap]
            exact(row["offered"], [f])
            exact(row["chosen"], chosen)
            exact(row["calls"], [[r, 200] for r in chosen])
            exact([row["rejected"], row["outcome"], row["first"]], [0, "requested", 1])
            for (s, p, t), key in zip(row["checks"], chosen, strict=True):
                exact([s, p], [key, charges[key]])
                check(
                    type(t) is int
                    and row["done"] < t <= min(end, row["done"] + 10000)
                    and t >= min(end, row["begin"] + 10000)
                )
            body = " · ".join(f"{sku} {charges[sku]}원" for sku in chosen)
            exact(
                row["active"], [[f"배송 포함 단품 {cap}개", body, f"test-{i}-{index}"]]
            )
            a = totals[f"{NAMES[f]}_{cap}"]
            a["checks"] += len(chosen)
            times[cap].append(last - row["sent"])
            margin.append(end - last)
            if on_time(row, end):
                a["on_time"] += 1
                a["hit"] += len(set(chosen) & set(target))
                a["outside"] += len(set(chosen) - set(target))
                a["all"] += int(set(chosen) == set(target))
        check(len(b["late"]) == 1)
        for n, row in enumerate(b["runs"][10:] + b["late"]):
            last = receipts(row, last)
            check((row["sent"] >= end) == (n == 3))
            exact(row["id"], [5, 10, 11, 11][n])
            exact(row["outcome"], ["repeat", "off", "none", "none"][n])
            exact(row["offered"], [2] if n >= 2 else [])
            key = min(target, key=charges.get)
            exact(row["chosen"], [key] if n == 2 else [])
            exact(row["calls"], [[key, 200]] if n == 2 else [])
            exact(row["rejected"], int(n == 2))
            exact([row["checks"], row["active"]], [[], []])
    guests = sum(a["checks"] for a in totals.values()) + 4
    exact([doc["guests"], doc["requests"]], [guests, 3 * guests])
    return {
        "by_arm": totals,
        "min_margin_ms": min(margin),
        "elapsed_ms": {str(n): [min(v), median(v), max(v)] for n, v in times.items()},
        "controls": 16,
        "orders": 0,
    }


def verify():
    pins = (DATA / "catch-renew-wake-files.json").read_bytes()
    check(hashlib.sha256(pins).hexdigest() == PIN)
    for f, d in json.loads(pins).items():
        check(hashlib.sha256((ROOT / f).read_bytes()).hexdigest() == d)
    return {
        name: validate(
            json.loads((DATA / f"catch-renew-{name}.json").read_bytes()),
            name == "relabel",
        )
        for name in ("wake", "relabel")
    }


if __name__ == "__main__":
    print(json.dumps(verify()))

"""Recheck observed API edits, FIFO timing and fresh anonymous cart outcomes offline."""

import json
from collections import Counter
from statistics import median

from optional.woo import notice as lab
from tools.sale_times import require

BASE = [97500, 2500, 0, 100000]
MILLION = 1_000_000


def same(left, right):
    require(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True))


def stamp(t, lower=0):
    require(type(t) is int and t >= lower)
    return t


def read(gate=False):
    path = lab.GATE_OUTPUT if gate else lab.OUTPUT
    raw = path.read_bytes()
    data = json.loads(raw)
    require(json.dumps(data, separators=(",", ":")).encode() + b"\n" == raw)
    return data


def pattern(op, hold):
    def option(key):
        return [prefix + ":" + key for prefix in ("filter", "before", "sql", "after")]

    pack = option("pack")
    price = option("price")[1:]
    events = {
        "pack": pack,
        "blocked": pack[:1],
        "rollback": pack + ["rollback"],
        "roundtrip": pack * 2,
        "silent": ["sql:pack"],
        "file": [],
        "flat": option("flat"),
        "title": option("flat"),
        "price": ["filter:item11", *price, "finish:item11"],
        "other": ["filter:item13", "sql:price", "finish:item13"],
        "description": ["filter:item11", "finish:item11"],
        "bad": [],
        "denied": [],
        "meta": price,
        "minimum": option("free"),
    }[op]
    if hold is not None:
        events.insert(2, {-1: "timeout", -2: "wrong"}.get(hold, "ack"))
    return events


def verify(report, gate=False):
    required = {"versions", "initial", "orders", "rows"}
    if gate:
        required.add("delays")
    require(set(report) == required)
    same(
        report["versions"],
        {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "database": "11.8.6",
            "timezone": "Asia/Seoul",
            "db_schema": "11.4.1",
        },
    )
    same(report["initial"], BASE)
    same(report["orders"], 0)
    schedule = lab.CYCLE * 6
    if gate:
        same(report["delays"], [v for v in (1, 10, 50, 250, -1, -2) for _ in range(6)])
    else:
        schedule = lab.STEPS + schedule
    unit, flat, fee, minimum = 97500, 2500, 0, 100000
    end = received = 0
    for index, (row, (op, value)) in enumerate(
        zip(report["rows"], schedule, strict=True)
    ):
        require(
            set(row)
            == {
                "op",
                "value",
                "status",
                "cart",
                "events",
                "start",
                "begin",
                "done",
                "returned",
            }
        )
        same([row["op"], row["value"]], [op, value])
        hold = report["delays"][index] if gate else None
        labels = pattern(op, hold)
        status = (
            1
            if op in ("pack", "silent", "file", "meta", "rollback", "roundtrip")
            else 200
        )
        if not gate:
            if index == 0:
                status = 0
                labels.pop()
            if index == 8:
                labels = ["filter:flat"]
            if index == 10:
                labels = ["filter:item11", "finish:item11"]
            status = {"blocked": 0, "bad": 400, "denied": 401}.get(op, status)
        same(row["status"], status)
        if op in ("pack", "silent"):
            fee = value
        elif op == "file":
            fee = 2200 * value
        elif op == "flat":
            flat = value
        elif op == "minimum":
            minimum = value
        elif op in ("price", "meta"):
            unit = value
        freight = 0 if unit >= minimum else flat
        same(row["cart"], [unit, freight, fee, unit + freight + fee])
        left = stamp(row["begin"], stamp(row["start"], end) + 1)
        for (label, at, sent, arrival), name in zip(row["events"], labels, strict=True):
            same(label, name)
            left = stamp(at, left)
            if label.startswith("sql:") or label in (
                "rollback",
                "timeout",
                "ack",
                "wrong",
            ):
                require(sent is None and arrival is None)
            else:
                left = stamp(sent, left)
                received = stamp(arrival, max(at, received))
        end = stamp(row["returned"], stamp(row["done"], left) + 1)
        require(received <= end)
        if gate:
            (_, _, wrote, got) = row["events"][1]
            event = row["events"][2][1]
            if hold == -1:
                require(event - wrote >= 319 * MILLION)
            else:
                require(event >= got + max(0, hold) * MILLION)
    return report["rows"]


def detection(data):
    rows = verify(data)
    prior = BASE
    counts = {}
    changed = 0
    for row in rows:
        affected = prior != row["cart"]
        prior = row["cart"]
        changed += affected
        tags = [e[0] for e in row["events"] if not e[0].endswith(":item13")]
        for method, key in (
            ("product", "filter:item11"),
            ("proposal", "filter:"),
            ("pre", "before:"),
            ("post", "after:"),
            ("any", ("filter:", "before:")),
        ):
            hits = sum(a.startswith(key) for a in tags)
            counts.setdefault(method, Counter()).update(
                calls=hits,
                hit=int(affected and hits > 0),
                missed=int(affected and not hits),
                extra=int(not affected and hits > 0),
            )
    return {"changed": changed, "unchanged": len(rows) - changed, "signals": counts}


def profile(values):
    return [round(x / 1000, 3) for x in (min(values), median(values), max(values))]


def timing(data):
    rows = verify(data)[len(lab.STEPS) :]
    stats = {}
    for op in ("pack", "flat", "price"):
        samples = [r for r in rows if r["op"] == op]

        def gap(row, key, target):
            e = {
                n.split(":")[0]: (at, at_reader)
                for n, at, _, at_reader in row["events"]
            }
            return (row["done"] if target == "done" else e[target][0]) - e[key][1]

        result = {}
        for source in ("filter", "before"):
            prior = [gap(row, source, "sql") for row in samples]
            later = [gap(row, source, "after") for row in samples]
            result[source] = {
                "to_sql_us": profile(prior),
                "to_after_us": profile(later),
                "bounds": {
                    str(ms): [
                        sum(x > ms * MILLION for x in prior),
                        sum(x > ms * MILLION for x in later),
                    ]
                    for ms in (0, 1, 10, 50, 250)
                },
            }
        result["post_to_return_us"] = profile(
            [gap(row, "after", "done") for row in samples]
        )
        result["seller_us"] = profile([row["done"] - row["begin"] for row in samples])
        stats[op] = result
    return stats


def thresholds(data, cap=100000):
    """Consecutive *observed* transitions. A hook alone cannot see the next observation."""
    rows = verify(data)
    previous = BASE
    labels = Counter()
    hits = Counter()
    signals = []
    for row in rows:
        now = row["cart"]
        label = (
            "above"
            if previous[-1] <= cap < now[-1]
            else "back"
            if previous[-1] > cap >= now[-1]
            else "other_change"
            if previous != now
            else "same"
        )
        labels[label] += 1
        previous = now
        signals.extend(e for e in row["events"] if e[3] is not None)
        if any(e[0].startswith("before:") for e in row["events"]):
            hits[label] += 1
    return {
        "threshold": cap,
        "actual": labels,
        "before": hits,
        "signals": len(signals),
        "write_us": profile([e[2] - e[1] for e in signals]),
        "received_us": profile([e[3] - e[1] for e in signals]),
    }


def delayed(data):
    rows = verify(data, True)
    out = {}
    for delay in lab.DELAYS:
        cases = [row for row, d in zip(rows, data["delays"], strict=True) if d == delay]
        out[delay] = {
            "wait_us": profile([r["events"][2][1] - r["events"][1][2] for r in cases]),
            "saved": sum(r["status"] in (1, 200) for r in cases),
            "matched": sum(r["events"][2][0] == "ack" for r in cases),
            "to_sql_us": profile(
                [r["events"][3][1] - r["events"][2][1] for r in cases]
            ),
        }
    return out


if __name__ == "__main__":
    data = read()
    print(
        json.dumps(
            {
                "detection": detection(data),
                "threshold": thresholds(data),
                "timing": timing(data),
                "ack": delayed(read(True)),
            },
            indent=2,
        )
    )

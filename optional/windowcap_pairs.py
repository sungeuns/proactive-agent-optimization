"""Reconstruct cart decisions from the two sealed HTTP captures. No JS or pixels."""

import csv
import hashlib
import itertools
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / "results"
OUT = ROOT / "windowcap-pairs.json"
PINS = {
    "windowcap": "3c34aa28af54566db82a5879d319e2d9a79cac95cbf5ea741adb36c990f85a4c",
    "windowcap-guard": "3580bd28f1c0f43cca7e0bb2c6a71d9750f6c1e32c4cd35463e37fef0628f146",
}
ARMS = ("html", "json", "html_end", "json_end", "csv_end")
ORDERS = ["".join(p) for p in itertools.permutations("ABCD")]
ORIGIN = int(datetime(2026, 12, 27, tzinfo=UTC).timestamp())
FIELDS = ["id", "price", "sale_price", "availability", "sale_price_effective_date"]
POSTED = {
    "exact": "2488",
    "equal": "8888",
    "swapped": "8824",
    "cart": "2488",
    "oneEarly": "2428",
    "oneLate": "8488",
    "lowerTotal": "2488",
}


def check(condition, label):
    if not condition:
        raise ValueError(label)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "duplicate key")
    return obj


def load(name):
    raw = (ROOT / "measured" / f"{name}.json").read_bytes()
    check(hashlib.sha256(raw).hexdigest() == PINS[name], "capture digest")
    return json.loads(raw, object_pairs_hook=unique)


def dates(scene):
    return dict(
        zip("ABCD", map(int, "8888" if scene == "equal" else "2488"), strict=True)
    )


def listings(arm, body, scene, at):
    """Parse each of the three fixed wire representations independently."""
    timed = arm.endswith("_end")
    fields = FIELDS if timed else FIELDS[:-1]
    if arm.startswith("json"):
        rows = json.loads(body, object_pairs_hook=unique)
        check(all(list(row) == fields for row in rows), "json fields")
        rows = [list(row.values()) for row in rows]
    else:
        if arm == "csv_end":
            rows = list(csv.reader(body.splitlines(), strict=True))
        else:
            # The sealed tables use the XML-compatible subset of HTML.
            table = ET.fromstring(body)
            check(table.tag == "table" and all(r.tag == "tr" for r in table), "table")
            rows = [[cell.text or "" for cell in row] for row in table]
        check(rows.pop(0) == fields, "column headings")
    active = {}
    for sku, row, stop in zip("ABCD", rows, POSTED[scene], strict=True):
        sale = at < 1000 * dates(scene)[sku]
        check(
            row[:4] == [sku, "112000 KRW", "97500 KRW" if sale else "", "in_stock"],
            "offer",
        )
        check(len(row) == len(fields), "field count")
        if timed:
            begin, end = [
                datetime.fromisoformat(s).timestamp() - ORIGIN
                for s in row[4].split("/")
            ]
            check(begin == 0 and end == int(stop), "posted dates")
        if row[2]:
            active[sku] = int(end) if timed else None
    return active


def timing(row, low, high, keys):
    times = [row[k] for k in keys]
    check(all(type(t) is int for t in times), "clock type")
    check(
        low <= min(times) and max(times) <= high and times == sorted(times),
        "time order",
    )
    return times


def exchange(record, low, high):
    start, at, stop = timing(record, low, high, ("start", "at", "received"))
    return at, stop - start, len(record["body"].encode())


def inspect_cart(scene, sku, body, late):
    q = json.loads(body, object_pairs_hook=unique)
    check(
        set(q)
        == {
            "id",
            "quantity",
            "currency",
            "price",
            "shipping",
            "total",
            "available",
            "end",
        },
        "keys",
    )
    check(
        all(
            type(q[k]) is int for k in ("quantity", "price", "shipping", "total", "end")
        ),
        "amounts",
    )
    check(
        q["id"] == sku and q["currency"] == "KRW" and q["quantity"] == 1,
        "cart identity",
    )
    fee = {("cart", "A"): 2501, ("lowerTotal", "D"): 2499}.get((scene, sku), 2500)
    check(
        q["price"] == 97500 and q["shipping"] == fee and q["total"] == 97500 + fee,
        "quote",
    )
    check(q["available"] is ((scene, sku) != ("cart", "C")), "stock")
    end = q["end"] - ORIGIN
    check(end == dates(scene)[sku] and late < 1000 * end, "late cart")
    return q["total"] if q["available"] and q["total"] <= 100000 else None, end


def select(queue, active, slot, disabled):
    # All times are even seconds. Look only at offers closing at the next boundary.
    candidates = [s for s in queue if s in active]
    if not disabled:
        for s in candidates:
            if active[s] == 2 * (slot + 1):
                return s
    return candidates[0] if candidates else None


def paired(a, b):
    def count(trace):
        return sum(char.isupper() for char in trace)

    differences = [
        count(x) - count(y) for x, y in zip(a["traces"], b["traces"], strict=True)
    ]
    return {
        "better": sum(i > 0 for i in differences),
        "equal": differences.count(0),
        "worse": sum(i < 0 for i in differences),
        "eligible_delta": sum(differences),
        "carts_delta": a["carts"] - b["carts"],
        "body_bytes_delta": a["body_bytes"] - b["body_bytes"],
        "offer_bytes_delta": a["offer_bytes"] - b["offer_bytes"],
        "cart_bytes_delta": a["cart_bytes"] - b["cart_bytes"],
    }


def study(version, scene, log):
    check(len(log["ticks"]) == 4, "slots")
    timing(log["closed"], 8000, 10**9, ("start", "finish"))
    clocks = []
    for slot, t in enumerate(log["ticks"]):
        check(len(t["offers"]) == 5 and len(t["requests"]) == 120, "request count")
        start = 2000 * slot
        high = start + 1999
        early, first = timing(t["early"], start, high, ("start", "finish"))
        _, late = timing(t["late"], first + 500, high, ("start", "finish"))
        timing(t["clear"], late, high, ("start", "finish"))
        ready = max(r["received"] for r in t["offers"])
        clocks.append((start, early, ready, late))

    results = {}
    for col, arm in enumerate(ARMS):
        adaptive = version == 2 and arm in ("html_end", "json_end")
        queues = list(map(list, ORDERS))
        disabled = [False] * 24
        traces = [""] * 24
        bodies = cart_bytes = 0
        totals = Counter()
        delays, public = [], []
        for slot, t in enumerate(log["ticks"]):
            start, early, ready, late = clocks[slot]
            header = t["offers"][col]
            at, rtt, size = exchange(header, start, early)
            active = listings(arm, header["body"], scene, at)
            bodies += size
            public.append(rtt)
            for i, queue in enumerate(queues):
                sku = select(queue, active, slot, disabled[i])
                receipt = t["requests"][i * 5 + col]
                check((sku is None) == (receipt is None), "missing or extra request")
                if sku is None:
                    traces[i] += "."
                    continue
                _, latency, length = exchange(receipt, ready, early)
                delays.append(latency)
                cart_bytes += length
                total, stop = inspect_cart(scene, sku, receipt["body"], late)
                queue.remove(sku)
                if total is None:
                    queue.append(sku)
                    traces[i] += sku.lower()
                else:
                    traces[i] += sku
                    totals[str(total)] += 1
                    if adaptive and active[sku] != stop:
                        disabled[i] = True
        results[arm] = {
            "traces": traces,
            "eligible": sum(totals.values()),
            "totals": dict(totals),
            "by_sku": {s: sum(t.count(s) for t in traces) for s in "ABCD"},
            "carts": len(delays),
            "disabled": sum(disabled),
            "offers": len(public),
            "offer_bytes": bodies,
            "cart_bytes": cart_bytes,
            "body_bytes": bodies + cart_bytes,
            "offer_ms_range": [min(public), max(public)],
            "cart_ms_range": [min(delays), max(delays)],
        }
    for left, right in [("html", "json"), ("html_end", "json_end")]:
        check(results[left]["traces"] == results[right]["traces"], "format discrepancy")
    if version == 1:
        check(
            results["csv_end"]["traces"] == results["html_end"]["traces"],
            "format discrepancy",
        )
    reference = "html" if version == 1 else "csv_end"
    return {
        "arms": results,
        "html_end_vs_" + reference: paired(results["html_end"], results[reference]),
    }


def report():
    result = {"sha256": PINS, "orders": ORDERS}
    for version, name in enumerate(PINS, 1):
        data = load(name)
        check(type(data["version"]) is int and data["version"] == version, "version")
        check(
            list(data["scenes"]) == list(POSTED)[: 4 if version == 1 else 7], "scenes"
        )
        result[name] = {s: study(version, s, r) for s, r in data["scenes"].items()}
    for scene, base in result["windowcap"].items():
        for arm in ("html", "json", "csv_end"):
            check(
                base["arms"][arm]["traces"]
                == result["windowcap-guard"][scene]["arms"][arm]["traces"],
                "unchanged arm",
            )
    return result


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--record"]), "arguments")
    data = report()
    encoded = json.dumps(data, indent=2) + "\n"
    if len(sys.argv) > 1:
        OUT.write_text(encoded)
    else:
        check(OUT.read_text() == encoded, "report mismatch")
    for name in PINS:
        for scene, stats in data[name].items():
            print(name, scene, list(stats.values())[1])

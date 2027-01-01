"""Combine measured local HTTP setup with a bounded day-level traffic model."""

import argparse
import hashlib
import json

from tools.sale_times import require, unique

from . import refill_history as hist

OUT = hist.OUT.with_name("refill-cost.json")
PLAN = hist.PLAN.with_name("refill-cost-plan.ko.md")
WIRE = OUT.parent / "measured/refill-wire.json"
PLAN_PIN = "c0aaf1b7ff3d32da5a17062e478798e40b9fa75c60eb89dfb24ef7c70a16a33b"
WIRE_PIN = "4fc082bc23259f1f42d3d32f11cfeae8e2553a7ef97f111e86081907b40778fa"
PIN = "3598411c2af89cc3ce6600276cb8a985fbb48394c7bba3c256692184e8cb413a"
BEATS = (0, 1, 4, 20)
ARMS = ("all", "refill", "repeat")
MODES = ("shared", "separate")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path, pin):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin)
    return json.loads(raw, object_pairs_hook=unique)


def size(x):
    return len(json.dumps(x, separators=(",", ":")).encode())


def chunk(n):
    return len(format(n, "x")) + 4


def measured(data):
    """Use the GET and initial response through open, excluding server stops."""
    costs = {}
    for x in data["cases"]:
        n = x["links"]
        require(n > 0 and x["get"] % n == x["start"] % n == 0)
        key = "repeat" if x["arm"] == "repeat" else "refill"
        setup = [x["get"] // n, x["start"] // n]
        require(costs.setdefault(key, setup) == setup)
        require(x["sse"] == sum(v + 8 for v in x["payload"]))
        require(x["framing"] == sum(chunk(v + 8) for v in x["payload"]))
        require(x["total"] == x["get"] + x["response"])
        require(x["response"] == x["start"] + x["sse"] + x["framing"] + x["finish"])
    require(set(costs) == {"refill", "repeat"})
    return costs


def envelope():
    start = 1800000000000
    meta = ["meter-1", ["shop", "KR", "KRW", "winter"], 0, 16, start, start + 1000, 2]
    compact = size([16, []])
    extra = size([*meta, []]) - compact
    lo = size([*meta, [["0", "1", "1"]]])
    hi = size([*meta, [[str(i), "9" * 11, "9" * 11] for i in range(5)]])
    ref = size(["next-1", 16, start, start + 1000, "x" * 43, [0]])
    require(chunk(lo + 8) == chunk(hi + 8) == 6)
    keep = len(b": keepalive\n\n")
    return {
        "meta": extra,
        "quotes": 6,
        "data": 8,
        "chunk": chunk(lo + 8),
        "minimum": min(lo, ref) + 8 + chunk(lo + 8),
        "keep": keep + chunk(keep),
    }


def intervals(groups, successes, online):
    """Only between adjacent connected observations, after the day's exits."""
    active = groups * 5
    low = high = single = 0
    for i, count in enumerate(successes):
        active -= count
        require(0 <= active <= 5 * groups)
        if (online >> i) & 3 == 3:
            low += (active + 4) // 5
            high += min(groups, active)
            single += active
    return {"shared": [low, high], "separate": [single, single]}


def payload(envelope, row, packed):
    _, _, messages, rows, body = row
    fixed = sum(envelope[k] for k in ("meta", "data", "chunk"))
    upper = body + fixed * messages + envelope["quotes"] * rows
    lower = messages * envelope["minimum"] if packed else upper
    require(lower <= upper)
    return [lower, upper]


def estimate(item, schedule, risk, config, unit):
    record = item["cases"][schedule][risk]
    methods = record["methods"]
    online = hist.SCHEDULES[schedule]
    spans = intervals(item["groups"], methods["all"]["days"], online)
    h = sum(config["refill"])
    delta = sum(config["repeat"]) - h
    result = {}
    for mode in MODES:
        packets = {}
        delivery = {}
        for k in ARMS:
            arm = methods[k]
            require(
                arm["days"] == methods["all"]["days"]
                and arm["first"] == record["possible"]
            )
            o = arm[mode][0]
            setup = o * (h + (delta if k == "repeat" else 0))
            # A one-observation connection has no previous file to reference.
            pair = payload(
                unit, arm[mode], k == "repeat" and bool(online & (online << 1))
            )
            packets[k] = pair
            delivery[k] = [
                [
                    setup + b + count * unit["keep"] * span
                    for b, span in zip(pair, spans[mode], strict=True)
                ]
                for count in BEATS
            ]
        reopen = methods["refill"][mode]
        repeated = methods["repeat"][mode]
        require(reopen[0] - repeated[0] == reopen[1])
        # Common connection price H on /offers and H+delta on /twice.
        diff = [
            b - packets["refill"][0] + delta * repeated[0] for b in packets["repeat"]
        ]
        gap = [d - reopen[1] * h for d in diff]
        result[mode] = {
            "intervals": spans[mode],
            "traffic": delivery,
            "extraOpens": reopen[1],
            "simpleDifference": repeated[4] - reopen[4],
            "thresholdNumerators": diff,
            "repeatMinusRefill": gap,
        }
    return result


def build():
    require(digest(PLAN) == PLAN_PIN)
    old = hist.verify(read(hist.OUT, hist.PIN))
    sample = read(WIRE, WIRE_PIN)
    setup = measured(sample)
    unit = envelope()
    cases = {
        s: {r: estimate(old["total"], s, r, setup, unit) for r in hist.RISKS}
        for s in hist.SCHEDULES
    }
    months = {
        month: estimate(d, "always", "item10", setup, unit)["shared"]
        for month, d in old["months"].items()
    }
    return {
        "plan": PLAN_PIN,
        "history": hist.PIN,
        "wire": WIRE_PIN,
        "runtime": sample["runtime"],
        "setup": setup,
        "packet": unit,
        "heartbeats": list(BEATS),
        "cases": cases,
        "monthlyShared": months,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    data = build()
    if args.record:
        with OUT.open("xb") as stream:
            stream.write(hist.base.encode(data))
    require(read(OUT, digest(OUT) if args.record else PIN) == data)
    print("Refill cost", digest(OUT), data["setup"])


if __name__ == "__main__":
    main()

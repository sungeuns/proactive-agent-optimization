"""Independent, offline phase bounds for delayed LotSync recoveries. No live calls."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "results/measured"
OUT = DATA / "catch-renew-lotsync-cadence.json"
PINS = {
    "summary": "82167b0102aeabf8219e7d0d0b30c1c265748358c3bcd6b80f974703099aa7a2",
    "first": "704800138706959c3e43029b0297538c7c85cb20831bdd7c781f5bfe87e4d5f6",
    "repeat": "1f5c065f4a4c509ce54125f6e637821b5b035f65d7466d94b5a61f00d8b63e4e",
}
PERIODS = (280, 300, 400, 450, 500, 600, 800, 1000, 2000, 4000, 5000, 10000)
TARGET = 500000
MODES = ("first", "repeat")


def check(ok):
    if not ok:
        raise AssertionError("Cadence validation failed")


def load(label):
    suffix = ".json" if label == "summary" else f"-{label}.json.gz"
    raw = (DATA / f"catch-renew-lotsync{suffix}").read_bytes()
    check(sha256(raw).hexdigest() == PINS[label])
    return json.loads(raw if label == "summary" else gzip.decompress(raw))


def display(lane, start, stop):
    """Return the first exact sample end and longest complete run in microseconds."""
    onset = first = last = None
    longest = 0
    for lo, hi, state in lane:
        if lo < start or hi >= stop or state != "exact":
            first = last = None
            continue
        if onset is None:
            onset = hi
        if last is None or hi - last > 100000:
            first = hi
        longest = max(longest, lo - first)
        last = lo
    return onset, longest


def observations():
    cases = {(x["mode"], x["case"]): x for x in load("summary")["cases"]}
    out = []
    for mode in MODES:
        doc = load(mode)
        check(doc["mode"] == mode and len(doc["rows"]) == 288)
        frames = doc["trial"]["stream"]["capture"]["frames"]
        for j in range(0, 288, 6):
            rows = doc["rows"][j : j + 6]
            name = rows[0]["step"][0]
            kind, source, pair = name.split("-")
            if pair != "01":
                continue
            check(source in ("hold", "pool", "rule"))
            check(all(r["step"][0] == name for r in rows))
            case = cases[mode, name]
            store = [r["store"] for r in rows]
            carts = [s["carts"][0] for s in store]
            check(all(c["qty"] == [2, 1] for c in carts))
            check(
                [c["cart"] for c in carts]
                == [295000, None, 292000, 292000, 295000, 295000]
            )
            start = store[2]["after"]
            stop = store[4]["before"]
            check((stop - start) // 1000 == case["durationMs"])
            sync = store[2]["sync"]
            check(sync["changed"] and sync["push"] == (kind == "normal"))
            check(store[3]["sync"]["repair"] == (kind != "offline"))
            anchor = store[3]["before"]
            observed = []
            for idx in (2, 3):
                onset, duration = display(
                    (frame[idx] for frame in frames if start <= frame[idx][0] < stop),
                    start,
                    stop,
                )
                check(duration // 1000 == case["lanes"][idx]["validMs"])
                observed.append((onset, duration))
            (push, push_duration), (seen, duration) = observed
            check((push is not None) == (kind == "normal"))
            check((seen is not None) == (kind != "offline"))
            lag = None
            if kind in ("repair", "late"):
                lag = seen - anchor
                check(start < anchor < store[3]["after"] <= seen < stop)
                check(duration <= stop - seen)
            out.append(
                {
                    "mode": mode,
                    "case": name,
                    "schedule": kind,
                    "lowPriceUs": store[1]["after"],
                    "transitionUs": start,
                    "windowUs": stop - start,
                    "queryOffsetUs": anchor - start if lag is not None else None,
                    "nominalOffsetMs": {"repair": 280, "late": 800}.get(kind),
                    "readToExactUs": lag,
                    "syncValidUs": duration,
                    "pushValidUs": push_duration,
                }
            )
    check(len(out) == 24 and len({(x["case"], x["mode"]) for x in out}) == 24)
    return out


def room(window, delay):
    # A final complete sample must finish strictly before the closing write.
    # Assume no interruption and no sampling loss after onset.
    return max(0, window - delay - TARGET - 1)


def sweep(pairs, period):
    """A shared phase per installation. Positive integer waits are 1..period."""
    check(type(period) is int and period > 0)
    changes = Counter({0: 0, period: 0})
    for start, slack in pairs:
        check(type(slack) is int and slack >= 0)
        length = min(slack, period)
        first = (start + 1) % period
        end = first + length
        changes[first] += 1
        if end <= period:
            changes[end] -= 1
        else:
            changes[period] -= 1
            changes[0] += 1
            changes[end - period] -= 1
    histogram = Counter()
    count = last = 0
    for at, delta in sorted(changes.items()):
        if at > last:
            histogram[count] += at - last
        last = at
        count += delta
    check(count == 0 and sum(histogram.values()) == period)
    area = sum(k * v for k, v in histogram.items())
    check(area == sum(min(period, slack) for _, slack in pairs))
    return min(histogram), max(histogram), area


def series(samples, delay_us):
    """None reuses each measured recovery delay. Other values are scenarios."""
    windows = defaultdict(list)
    for item in samples:
        delay = item["readToExactUs"] if delay_us is None else delay_us
        windows[item["mode"]].append(
            (item["transitionUs"], room(item["windowUs"], delay))
        )
    check(all(len(windows[k]) == 6 for k in MODES))
    slack = [value for rows in windows.values() for _, value in rows]
    result = {}
    for ms in PERIODS:
        period = ms * 1000
        stats = [sweep(windows[k], period) for k in MODES]
        area = sum(s[2] for s in stats)
        # Alternate anchor: a timer is armed exactly when the preceding price
        # decrease is written. This is a fixture sensitivity check only.
        anchored = reads = 0
        for row in samples:
            elapsed = row["transitionUs"] - row["lowPriceUs"]
            check(elapsed > 0)
            lag = row["readToExactUs"] if delay_us is None else delay_us
            wait = period - (elapsed % period)
            anchored += wait <= room(row["windowUs"], lag)
            reads += (elapsed + row["windowUs"] - 1) // period
        result[str(ms)] = {
            "readsPerMinute": round(60000 / ms, 3),
            "uniformCeilingPct": round(100 * area / (period * len(slack)), 3),
            "anyPhaseCases": sum(x >= period for x in slack),
            "sharedPhaseMin": sum(s[0] for s in stats),
            "sharedPhaseMax": sum(s[1] for s in stats),
            "anchoredAtPriceDrop": anchored,
            "readsDuringTwelveDiscounts": reads,
        }
    # Full coverage vs at most 10% under a much slower uniform phase.
    # Beyond max(slack), the ceiling equals mean(slack) / period.
    threshold = (10 * sum(slack) + len(slack) - 1) // len(slack)
    if min(slack) > 0:
        check(threshold >= max(slack))
    return {
        "maxPeriodForAllPhasesUs": min(slack),
        "minSlowPeriodForTenfoldCeilingUs": threshold if min(slack) > 0 else None,
        "periodMs": result,
    }


def run():
    rows = observations()
    real = {}
    for kind in ("normal", "repair", "late", "offline"):
        batch = [r for r in rows if r["schedule"] == kind]
        check(len(batch) == 6)
        times = [r["syncValidUs"] for r in batch]
        real[kind] = {
            "cases": len(batch),
            "syncTimely": sum(t >= TARGET for t in times),
            "pushTimely": sum(r["pushValidUs"] >= TARGET for r in batch),
            "rangeSyncUs": [min(times), max(times)],
        }
    active = [x for x in rows if x["readToExactUs"] is not None]
    return {
        "inputs": PINS,
        "codeSha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "observed": real,
        "observed01": rows,
        "counterfactual": {
            "connectedMissedCases": len(active),
            "targetUs": TARGET,
            "disconnectedCeiling": 0,
            "delayMs": {
                label: series(active, delay)
                for label, delay in (
                    ("recorded", None),
                    ("0", 0),
                    ("250", 250000),
                    ("270", 270000),
                    ("350", 350000),
                    ("500", 500000),
                    ("750", 750000),
                )
            },
        },
    }


def encode(data):
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--emit"]):
        raise SystemExit("Expected no arguments or --emit")
    data = encode(run())
    if sys.argv[1:]:
        sys.stdout.write(data)
    else:
        check(OUT.read_bytes() == data.encode())
        print("LotSync cadence verified against two recordings and summary.")

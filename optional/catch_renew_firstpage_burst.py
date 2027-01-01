"""FirstPage: paired replay of finite, sequential change pages on the FirstWire timeline."""

import argparse
import json
import tempfile
from bisect import bisect_right
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstwire_trace as trace

END = trace.END - trace.T
PLAN = trace.d.ROOT / "research/catch-renew-firstpage-burst-plan.ko.md"
ADAPTIVE = trace.d.ROOT / "research/catch-renew-firstpage-burst-adaptive.ko.md"
ADAPTIVE_PIN = "af358aaf883bc2bb305d4f2f2a89f7500bf852bd9fe069c65ca90265c09f5264"
OUT = trace.d.ROOT / "results/catch-renew-firstpage-burst.json"
PLAN_PIN = "fc0221b92d4e3d317393e7abb345db7ebd1a8e48a60b5ab76dc76c15f444a7a7"
PIN = "52cbe6ffd8e37b7a3ead28c260a1cec100d24dea8ffb58f490648f652125f48b"
STEPS = (60, 150, 300)
LAGS = (1, 5, 30)
SIZES = (20, 100)
MODES = ("one", "two", "drain", "defer", "retry", "budget")
need = trace.need


def read(path):
    source = trace.frozen()
    groups = {}
    digest = sha256()
    with path.open("rb") as f:
        for line in f:
            digest.update(line)
            if b"\tD\t" in line or b"\tW\t" in line:
                t, kind, item, x, y = line.split()
                key = (int(t), item)
                if kind == b"D":
                    need(key not in groups)
                    groups[key] = []
                else:
                    need(key in groups)
                    groups[key].append((int(x), int(y)))
    need(digest.hexdigest() == source["sha256"])
    need(len(groups) == source["kinds"]["D"])
    need(sum(map(len, groups.values())) == source["kinds"]["W"])
    times = [t for t, _ in groups]
    need(times == sorted(times) and 0 <= times[0] <= times[-1] < END)
    return times, list(groups.values())


def bins(times, step):
    # Observed at t, eligible for a frozen snapshot at t+1.
    return Counter((t // step + 1) * step for t in times)


def replay(times, step, lag, size, mode, end=END, failure=None):
    """Only timestamps are visible to the scheduler. A failed read leaves the cursor intact."""
    need(step > 0 and 0 < lag <= step and size > 0 and mode in MODES)
    need((mode in ("defer", "retry")) == (failure is not None))
    ages = []
    cap = {"one": 1, "two": 2, "budget": step // lag}.get(mode, len(times) + 1)
    calls = busy_until = high = queued = skipped = extra = idle = 0
    failed = None
    for tick in range(step, end + 1, step):
        if tick < busy_until:
            skipped += 1
            continue
        calls += 1
        busy_until = tick + lag
        if len(ages) == len(times) or times[len(ages)] >= tick:
            idle += 1
            continue
        stop = bisect_right(times, tick - 1)
        high = max(high, stop - len(ages))
        if failure is not None and failed is None and tick >= failure:
            failed = (tick - failure) // step
            if mode == "defer":
                queued += 1
                continue
            calls += 1
            busy_until += lag
        for page in range(cap):
            if page:
                calls += 1
                extra += 1
                busy_until += lag
            for t in times[len(ages) : min(stop, len(ages) + size)]:
                ages.append(busy_until + lag - t)
            if len(ages) == stop:
                break
        queued += len(ages) < stop
    need((failed is None) == (failure is None))
    # A horizon ending before the next read censors unserved opportunities.
    unserved = len(times) - len(ages)
    ages.extend(end - t for t in times[len(ages) :])
    ordered = sorted(ages[: len(times) - unserved])
    return ages, {
        "calls": calls,
        "failureShiftTicks": failed,
        "extraPages": extra,
        "idle": idle,
        "skips": skipped,
        "peakPending": high,
        "partialTicks": queued,
        "unserved": unserved,
        "p99": ordered[(99 * len(ordered) - 1) // 100] if ordered else None,
        "max": ordered[-1] if ordered else None,
    }


def hits(groups, ages):
    """Within each D the shorter-delay hit set contains the longer-delay hit set."""
    short, long = [], []
    for rows, delay in zip(groups, ages, strict=True):
        s = l = 0
        for a, b in rows:
            s += delay < a
            l += delay < b
        short.append(s)
        long.append(l)
    return short, long


def paired(trial, base):
    pairs = []
    for candidate, control in zip(trial, base, strict=True):
        gain = loss = 0
        for a, b in zip(candidate, control, strict=True):
            if a > b:
                gain += a - b
            else:
                loss += b - a
        pairs.append([gain, loss])
    return pairs


def ties(times, ages):
    result = ages.copy()
    i = 0
    while i < len(times):
        j = bisect_right(times, times[i], i)
        result[i:j] = reversed(ages[i:j])
        i = j
    return result


def derive(path):
    times, groups = read(path)
    counts = {}
    direct = {}
    scenarios = {}
    for step in STEPS:
        sizes = bins(times, step)
        peak = max(sizes, key=sizes.get)
        counts[str(step)] = {
            "nonempty": len(sizes),
            "peak": sizes[peak],
            "above": [sum(n > x for n in sizes.values()) for x in SIZES],
        }
        for lag in LAGS:
            control = hits(groups, [(-t) % 300 + lag for t in times])
            direct[str(lag)] = list(map(sum, control))
            unlimited = hits(groups, [step - t % step + lag * 2 for t in times])
            for size in SIZES:
                references = {}
                for mode in MODES:
                    at = peak if mode in ("defer", "retry") else None
                    ages, data = replay(times, step, lag, size, mode, failure=at)
                    candidate = hits(groups, ages)
                    reversed_hits = hits(groups, ties(times, ages))
                    if mode in ("one", "drain"):
                        references[mode] = candidate
                    if at is not None or mode == "budget":
                        data["vsDrain"] = paired(candidate, references["drain"])
                    if mode in ("budget", "drain"):
                        data["vsOne"] = paired(candidate, references["one"])
                    data.update(
                        hits=list(map(sum, candidate)),
                        vsDirect=paired(candidate, control),
                        vsUnlimited=paired(candidate, unlimited),
                        reversedVsInput=paired(reversed_hits, candidate),
                    )
                    scenarios[f"{step}/{lag}/{size}/{mode}"] = data
    return verify(
        {
            "source": trace.PIN,
            "plan": PLAN_PIN,
            "adaptive": ADAPTIVE_PIN,
            "windows": counts,
            "direct": direct,
            "runs": scenarios,
        }
    )


def validate_pair(pair, candidate, base, n):
    for (plus, minus), a, b in zip(pair, candidate, base, strict=True):
        need(0 <= plus <= min(a, n - b) and 0 <= minus <= min(b, n - a))
        need(plus - minus == a - b)


def verify(report):
    source = trace.frozen()
    n = source["kinds"]["W"]
    need(report["source"] == trace.PIN)
    need(sha256(PLAN.read_bytes()).hexdigest() == report["plan"] == PLAN_PIN)
    need(
        sha256(ADAPTIVE.read_bytes()).hexdigest() == report["adaptive"] == ADAPTIVE_PIN
    )
    runs = report["runs"]
    need(len(runs) == len(STEPS) * len(LAGS) * len(SIZES) * len(MODES))
    for step in STEPS:
        windows = report["windows"][str(step)]
        need(
            0
            <= windows["above"][1]
            <= windows["above"][0]
            <= windows["nonempty"]
            <= END // step
        )
        for lag in LAGS:
            direct = report["direct"][str(lag)]
            ideal = None
            for size in SIZES:
                key = f"{step}/{lag}/{size}/"
                for mode in MODES:
                    r = runs[key + mode]
                    retry = int(mode == "retry")
                    need(
                        r["calls"] == END // step - r["skips"] + r["extraPages"] + retry
                    )
                    need(r["peakPending"] >= windows["peak"])
                    need(r["unserved"] == 0 and 2 * lag < r["p99"] <= r["max"])
                    need(0 <= r["idle"] + r["partialTicks"] <= END // step - r["skips"])
                    if mode == "one":
                        need(r["extraPages"] == 0)
                    if mode in ("drain", "retry"):
                        need(r["partialTicks"] == 0)
                    if mode == "budget":
                        need(r["skips"] == 0)
                    if mode in ("budget", "drain"):
                        validate_pair(
                            r["vsOne"], r["hits"], runs[key + "one"]["hits"], n
                        )
                    need(
                        (r["failureShiftTicks"] is not None)
                        == (mode in ("defer", "retry"))
                    )
                    if mode in ("defer", "retry", "budget"):
                        validate_pair(
                            r["vsDrain"], r["hits"], runs[key + "drain"]["hits"], n
                        )
                    h = r["hits"]
                    need(0 <= h[0] <= h[1] <= n)
                    rev = [
                        v + gain - loss
                        for v, (gain, loss) in zip(h, r["reversedVsInput"], strict=True)
                    ]
                    need(0 <= rev[0] <= rev[1] <= n)
                    validate_pair(r["reversedVsInput"], rev, h, n)
                    validate_pair(r["vsDirect"], h, direct, n)
                    baseline = [
                        v + loss - gain
                        for v, (gain, loss) in zip(h, r["vsUnlimited"], strict=True)
                    ]
                    need(ideal is None or ideal == baseline)
                    ideal = baseline
                    validate_pair(r["vsUnlimited"], h, ideal, n)
                    need(all(gain == 0 for gain, _ in r["vsUnlimited"]))
    return report


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def capture(folder):
    """Regenerate the verified intermediate timeline in a private temporary folder."""
    with tempfile.TemporaryDirectory(prefix="firstpage-") as tmp:
        path = Path(tmp) / "trace.tsv"
        reasons = trace.capture(folder, path)
        need(trace.scan(path) | {"reasons": reasons} == trace.frozen())
        return derive(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    parser.add_argument("--trace", type=Path, metavar="LOCAL_TSV")
    args = parser.parse_args()
    data = frozen()
    if args.raw:
        need(data == capture(args.raw))
    if args.trace:
        need(data == derive(args.trace))
    print("step/lag/size/mode calls p99 max short long")
    for key, row in data["runs"].items():
        print(key, row["calls"], row["p99"], row["max"], *row["hits"])


if __name__ == "__main__":
    main()

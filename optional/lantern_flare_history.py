"""Replay first-view price watches until the next action or timeout. Aggregate only."""

import argparse
import gzip
import json
import random
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path

from . import lantern_pledge_history as history

REPORT = history.REPORT.with_name("lantern-flare-history.json")
PLAN = history.PLAN.with_name("lantern-flare-history-plan.ko.md")
PIN = "0e309f0646ecaf9e3b8fbb12aae0f105e9125cdabc4af3238dd0beff73891fec"
DAY = 86400
# Scheduled interval, delivery latency, enable loss.
ARMS = {
    "poll300": (300, 0, False),
    "poll900": (900, 0, False),
    "poll3600": (3600, 0, False),
    "poll14400": (14400, 0, False),
    "hint5": (0, 5, False),
    "hint60": (0, 60, False),
    "loss": (0, 5, True),
    "repair3600": (3600, 5, True),
    "repair21600": (21600, 5, True),
    "copies": (0, 5, True),
    "shared": (0, 5, True),
}
INTERVALS = sorted({n for n, _, _ in ARMS.values() if n})
COVERAGE = (
    "rows",
    "first",
    "right",
    "tied",
    "unknown",
    "watches",
    "return",
    "other",
    "change",
    "opportunity",
    "before_return",
    "short",
    "reversed_short",
    "reversed",
    "seen_again",
)
METRICS = (
    "scheduled",
    "extra",
    "sends",
    "lost",
    "first",
    "later",
    "before_return",
    "under60",
    "under900",
    "short",
    "reversed_short",
    "reversed",
    "seen_again",
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent first-view study")


def blank():
    return {
        "coverage": Counter(dict.fromkeys(COVERAGE, 0)),
        **{k: Counter(dict.fromkeys(METRICS, 0)) for k in ARMS},
    }


def opportunity(changes, limit, stop):
    first = None
    for t, price, _ in changes:
        if 0 < price <= limit:
            if first is None:
                first = t
        elif first is not None:
            return first, t
    return (first, stop) if first is not None else None


def evaluate(changes, start, stop, limit, interval, lag, loss):
    """The next poll in a valid range, or the next delivered hint that checks out."""
    hit = stop
    if interval:
        # A range boundary at a poll second takes effect before the probe.
        for j, (stamp, price, _) in enumerate(changes):
            if 0 < price <= limit:
                probe = start + ((stamp - start + interval - 1) // interval) * interval
                end = changes[j + 1][0] if j + 1 < len(changes) else stop
                if probe < end:
                    hit = probe
                    break
    sent = lost = extra = 0
    if lag:
        pos = 0
        for stamp, price, drop in changes:
            if stamp > hit:
                break
            sent += 1
            if loss and drop:
                lost += 1
                continue
            when = stamp + lag
            if when >= hit or not 0 < price <= limit:
                continue
            if not interval or (when - start) % interval != 0:
                extra += 1
            while pos + 1 < len(changes) and changes[pos + 1][0] <= when:
                pos += 1
            if 0 < changes[pos][1] <= limit:
                hit = when
    polls = (min(hit, stop - 1) - start) // interval if interval else 0
    return hit, polls, extra, sent, lost


def resend(changes, retries, stop, limit, joint):
    """Copies arrive out of sequence, with no prior knowledge of loss."""
    attempts = []
    for (t, price, lost), second in zip(changes, retries, strict=True):
        losses = (lost, lost, lost) if joint else (lost, *second)
        for off, drop in zip((0, 30, 60), losses, strict=True):
            attempts.append((t + off, -t, price, drop))
    sent = missed = checks = pos = 0
    newest = None
    hit = stop
    for due, neg, price, drop in sorted(attempts):
        if due >= stop or due > hit:
            break
        sent += 1
        if drop:
            missed += 1
            continue
        when = due + 5
        if when >= hit or (newest is not None and neg >= newest):
            continue
        newest = neg
        if not 0 < price <= limit:
            continue
        checks += 1
        while pos + 1 < len(changes) and changes[pos + 1][0] <= when:
            pos += 1
        if 0 < changes[pos][1] <= limit:
            hit = when
    return hit, 0, checks, sent, missed


def watch(data, changes, start, stop, price, times, retries):
    c = data["coverage"]
    c["change"] += 1
    limit = 95 * price // 100
    target = opportunity(changes, limit, stop)
    if target:
        begin, end = target
        c["opportunity"] += 1
        subset = {
            "before_return": stop < start + DAY,
            "seen_again": bisect_right(times, begin + 59)
            < bisect_right(times, end - 1),
            "short": end - begin < 300,
            "reversed": end != stop,
            "reversed_short": end != stop and end - begin < 300,
        }
        for key, flag in subset.items():
            c[key] += flag
    for arm, config in ARMS.items():
        rec = data[arm]
        if arm in ("copies", "shared"):
            hit, polls, extra, sent, lost = resend(
                changes, retries, stop, limit, arm == "shared"
            )
        else:
            hit, polls, extra, sent, lost = evaluate(
                changes, start, stop, limit, *config
            )
        rec["scheduled"] += polls
        rec["extra"] += extra
        rec["sends"] += sent
        rec["lost"] += lost
        if hit == stop:
            continue
        require(target is not None and hit >= begin)
        if hit >= end:
            rec["later"] += 1
            continue
        rec["first"] += 1
        rec["under60"] += hit - begin < 60
        rec["under900"] += hit - begin < 900
        for key, flag in subset.items():
            rec[key] += flag


def product(rows, last, data, seed):
    """Use per-item event order. No account enters twice, even after an exclusion."""
    rows.sort()
    users = {}
    timeline = {}
    ticks = []
    prices = []
    rng = random.Random(seed)
    for t, group in groupby(rows, key=lambda e: e[0]):
        samples = []
        for _, kind, user, price in group:
            u = users.get(user)
            if kind == 0:
                samples.append(price)
                if u is None:
                    users[user] = [t, bool(price), t + DAY, False]
                    continue
            if u is None:
                continue
            if u[0] == t:
                if kind:
                    u[3] = True
                elif price:
                    u[1] = True
            elif t < u[2]:
                u[2] = t
        if samples:
            timeline[t] = value = history.one(samples)
            if not prices or value != prices[-1][1]:
                drop = bool(prices) and rng.random() < 0.10
                prices.append((t, value, drop))
                ticks.append(t)
    again = random.Random("resend/" + str(seed))
    retries = [(again.random() < 0.10, again.random() < 0.10) for _ in ticks]
    times = sorted(timeline)
    cover = data["coverage"]
    cover["first"] += len(users)
    idle = Counter()
    for start, known, stop, tied in users.values():
        if start + DAY > last:
            cover["right"] += 1
        elif tied:
            cover["tied"] += 1
        elif not known or not timeline[start]:
            cover["unknown"] += 1
        else:
            cover["watches"] += 1
            cover["return"] += stop < start + DAY
            j = bisect_right(times, start)
            cover["other"] += j < len(times) and times[j] < stop
            left = bisect_right(ticks, start)
            if left == len(ticks) or ticks[left] >= stop:
                idle[stop - start - 1] += 1
                continue
            right = bisect_right(ticks, stop - 1, lo=left)
            watch(
                data,
                prices[left:right],
                start,
                stop,
                timeline[start],
                times,
                retries[left:right],
            )
    if idle:
        amounts = {n: sum((s // n) * k for s, k in idle.items()) for n in INTERVALS}
        for arm, (n, _, _) in ARMS.items():
            if n:
                data[arm]["scheduled"] += amounts[n]


def replay(job):
    root, key = job
    rel, pin, start, _ = history.old.src.SOURCES[key]
    path = root / Path(rel).name
    require(history.digest(path) == pin)
    initial = date.fromisoformat(start)
    offsets = {
        (initial + timedelta(days=i)).isoformat().encode(): DAY * i
        for i in range(-1, 200)
    }
    by_product = defaultdict(list)
    data = blank()
    last = 0
    with gzip.open(path, "rb") as stream:
        require(next(stream).rstrip() == history.old.src.p.HEADER.encode())
        for raw in stream:
            data["coverage"]["rows"] += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in history.TYPES:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            sec = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            row = (
                sec,
                history.TYPES[event],
                int(user),
                history.parse_price(amount) if event == b"view" else 0,
            )
            by_product[int(sku)].append(row)
            last = max(last, sec)
    for sku, rows in by_product.items():
        product(rows, last, data, f"flare-v1/{key}/{sku}")
    return key, data


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, key) for key in history.old.src.SOURCES]))
    return {"parts": parts, "plan": history.digest(PLAN), "source": history.PIN}


def raw(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def combine(doc, exclude=()):
    result = blank()
    for key, part in doc["parts"].items():
        if key not in exclude:
            for name, row in part.items():
                result[name].update(row)
    return result


def cost(data, arm):
    initial = data["coverage"]["watches"]
    row = data[arm]
    reads = row["scheduled"] + row["extra"]
    setup = 2 * initial if ARMS[arm][1] else 0
    return initial + reads + setup + row["sends"]


def verify_part(data, count):
    template = blank()
    require(type(data) is dict and set(data) == set(template))
    for arm, row in data.items():
        require(type(row) in (dict, Counter) and set(row) == set(template[arm]))
        require(all(type(n) is int and n >= 0 for n in row.values()))
    c = data["coverage"]
    require(c["rows"] == count and c["rows"] >= c["first"])
    require(c["first"] == c["right"] + c["tied"] + c["unknown"] + c["watches"])
    require(c["watches"] >= c["other"] >= c["change"] >= c["opportunity"])
    require(c["watches"] >= c["return"] >= c["before_return"])
    require(c["opportunity"] - c["before_return"] <= c["watches"] - c["return"])
    require(c["reversed_short"] <= c["short"] <= c["opportunity"])
    require(c["reversed_short"] <= c["reversed"] <= c["opportunity"])
    require(c["seen_again"] <= c["opportunity"])
    for arm, (n, lag, loss) in ARMS.items():
        row = data[arm]
        require(row["under60"] <= row["under900"] <= row["first"])
        require(row["first"] + row["later"] <= c["opportunity"])
        require(row["first"] + row["later"] <= row["scheduled"] + row["extra"])
        for key in (
            "before_return",
            "short",
            "reversed_short",
            "reversed",
            "seen_again",
        ):
            require(row[key] <= min(row["first"], c[key]))
            require(row["first"] - row[key] <= c["opportunity"] - c[key])
        require(row["reversed_short"] <= min(row["short"], row["reversed"]))
        require(
            row["scheduled"] <= ((DAY - 1) // n) * c["watches"]
            if n
            else row["scheduled"] == 0
        )
        require(
            row["lost"] <= row["sends"] and row["extra"] <= row["sends"] - row["lost"]
        )
        if not lag:
            require(row["sends"] == 0)
        if not loss:
            require(row["lost"] == 0)
    for better, worse in (
        ("poll300", "poll900"),
        ("poll900", "poll3600"),
        ("poll3600", "poll14400"),
        ("hint5", "loss"),
        ("repair3600", "repair21600"),
        ("repair21600", "loss"),
        ("repair3600", "poll3600"),
    ):
        for name in (
            "first",
            "under60",
            "under900",
            "short",
            "reversed",
            "reversed_short",
            "before_return",
        ):
            require(data[better][name] >= data[worse][name])
        require(
            data[better]["first"] + data[better]["later"]
            >= data[worse]["first"] + data[worse]["later"]
        )
    for key in set(METRICS) - {"sends", "lost"}:
        require(data["shared"][key] == data["loss"][key])
    require(data["hint60"]["under60"] == 0)
    require(data["hint5"]["first"] == data["hint5"]["under60"])
    require(data["hint60"]["first"] == data["hint60"]["under900"])
    require(data["poll900"]["first"] == data["poll900"]["under900"])
    require(data["poll300"]["first"] == data["poll300"]["under900"])


def verify(doc):
    source = history.load()
    require(type(doc) is dict and set(doc) == {"parts", "source", "plan"})
    require(doc["plan"] == history.digest(PLAN) and doc["source"] == history.PIN)
    require(type(doc["parts"]) is dict and set(doc["parts"]) == set(source["parts"]))
    for name, part in doc["parts"].items():
        verify_part(part, source["parts"][name]["rows"])


def load():
    require(history.digest(REPORT) == PIN)
    doc = json.loads(REPORT.read_bytes())
    verify(doc)
    require(raw(doc) == REPORT.read_bytes())
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    doc = load()
    if args.archives is not None:
        replayed = collect(args.archives, args.workers)
        verify(replayed)
        require(raw(replayed) == raw(doc))
        print("All six local archives match the pinned aggregates.")
    for skip in ((), ("nov",)):
        data = combine(doc, skip)
        print("Excluding", skip, dict(data["coverage"]))
        for name in ARMS:
            print(name, dict(data[name]), cost(data, name))


if __name__ == "__main__":
    main()

"""UTC shared tick pressure test for the cosmetics first-crossing replay."""

import argparse
import json
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import accumulate
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstlook_demand as d

need = d.need
OUT = d.ROOT / "results/catch-renew-firstlook-cache.json"
PLAN = d.ROOT / "research/catch-renew-firstlook-cache-plan.ko.md"
PLAN_PIN = "6d8f23ae43e08d9f3e6d13acd8fe38a05e7235182dba3bbe75e4c1cd4e439f6d"
EXTRA = d.ROOT / "research/catch-renew-firstlook-cache-extension.ko.md"
EXTRA_PIN = "6ce010f8acc1c737c506b2d4ca862a1073abe0af95d8a4e079044988a9b91573"
PIN = "b81df11fbcbd545066dd4c6aef413ef9c52c40e647e6c801d38356bef15dea75"
PERIODS = (300, 3600, 21600, d.DAY)
original = d.tally


def ticks(start, end, period):
    """Count UTC multiples in [start, end), with a possible tick at start."""
    return (end - 1) // period - (start - 1) // period


class Active(dict):
    def __setitem__(self, who, now):
        if not self:
            self.start = now
        super().__setitem__(who, now)


class Shared(d.Work):
    def __init__(self):
        super().__init__()
        self.active = defaultdict(Active)
        self.cost = defaultdict(Counter)
        self.last = {}
        self.drops = set()
        self.hits = Counter()
        self.diff = [0] * (d.END // 300 + 1)

    def finish(self, item, who, now):
        interests = self.active[item]
        if now > d.WEEK and len(interests) == 1 and who in interests:
            start = max(d.WEEK, interests.start)
            need(start >= self.last.get(item, d.WEEK))
            counts = self.cost[item]
            counts["runs"] += start != self.last.get(item)
            counts["seconds"] += now - start
            for p in PERIODS:
                counts[str(p)] += ticks(start, now, p)
            self.diff[(start + 299) // 300] += 1
            self.diff[(now + 299) // 300] -= 1
            self.last[item] = now
        super().finish(item, who, now)

    def drop(self, item, now):
        self.drops.add(item)
        super().drop(item, now)

    def offer(self, item, t, start, span):
        # The upstream replay computes both visibility intervals on the next call.
        self.last_offer = (t, start, span)

    def count(self, row, age, short, long, reason):
        t, start, span = self.last_offer
        need(span == short and age == t - start)
        self.last_offer = None
        original(row, age, short, long, reason)
        for p in PERIODS:
            utc = -t % p
            local = -age % p
            for label, size in (("Short", short), ("Long", long)):
                key = f"{p}{label}"
                self.hits[key] += utc < size
                self.hits[key + "Gain"] += utc < size <= local
                self.hits[key + "Loss"] += local < size <= utc

    def summary(self):
        all_skus = Counter()
        no_drop = Counter()
        for item, cost in self.cost.items():
            all_skus.update(cost)
            all_skus["products"] += 1
            if item not in self.drops:
                no_drop.update(cost)
                no_drop["products"] += 1
        need(sum(self.diff) == 0)
        snapshot = list(accumulate(self.diff))
        need(min(snapshot) >= 0)
        batch = {}
        for p in PERIODS:
            counts = snapshot[:: p // 300]
            need(sum(counts) == all_skus[str(p)])
            batch[str(p)] = {
                "ten": sum((x + 9) // 10 for x in counts),
                "hundred": sum((x + 99) // 100 for x in counts),
                "unlimited": sum(x > 0 for x in counts),
            }
        return {
            "extra": EXTRA_PIN,
            "batch": batch,
            "source": d.PIN,
            "plan": PLAN_PIN,
            "all": all_skus,
            "noDrop": no_drop,
            "hits": self.hits,
        }


def capture(folder):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    base = d.frozen()
    counts = {}
    broker = Shared()
    with patch.object(d, "tally", broker.count):
        audit, groups = d.replay(
            d.source.timeline(folder, "cosmetics", counts), work=broker
        )
    need(groups == base["groups"] and counts == base["rows"] and audit == base["audit"])
    need(broker.usage == base["work"])
    return broker.summary()


def control(data):
    work = d.frozen()["work"]
    return {
        "direct": 2 * (work["watches"] + work["notices"]),
        "shared": 2 * (data["all"]["runs"] + work["broadcasts"]),
    }


def verify(data):
    need(data["source"] == d.PIN and data["plan"] == PLAN_PIN)
    if PLAN.is_file():
        need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    base = d.frozen()
    total = base["work"]
    g = base["groups"]["all"]
    expected = {str(p) for p in PERIODS} | {"products", "runs", "seconds"}
    for row in (data["all"], data["noDrop"]):
        need(set(row) == expected)
        d.source.nonnegative(row)
        need(
            0 < row["products"] <= row["runs"] <= min(row["seconds"], total["watches"])
        )
        need(row["seconds"] <= row["products"] * (d.END - d.WEEK))
        values = [row[str(p)] for p in PERIODS]
        need(values == sorted(values, reverse=True))
        for p in PERIODS:
            need(abs(row[str(p)] * p - row["seconds"]) < row["runs"] * p)
    need(all(data["all"][k] >= data["noDrop"][k] for k in expected))
    need(data["extra"] == EXTRA_PIN)
    if EXTRA.is_file():
        need(sha256(EXTRA.read_bytes()).hexdigest() == EXTRA_PIN)
    need(set(data["batch"]) == set(map(str, PERIODS)))
    for key, row in data["batch"].items():
        need(set(row) == {"ten", "hundred", "unlimited"})
        d.source.nonnegative(row)
        demand = data["all"][key]
        need(0 < row["unlimited"] <= row["hundred"] <= row["ten"] <= demand)
        need(row["unlimited"] <= (d.END - d.WEEK) // int(key))
        for label, k in (("ten", 10), ("hundred", 100)):
            need(demand <= row[label] * k <= demand + (k - 1) * row["unlimited"])
    c = control(data)
    need(0 < c["shared"] <= c["direct"])
    scores = d.source.nonnegative(data["hits"])
    need(len(scores) == len(PERIODS) * 6)
    for label in ("Short", "Long"):
        previous = g["opportunities"]
        for p in PERIODS:
            key = f"{p}{label}"
            gain = scores[key + "Gain"]
            loss = scores[key + "Loss"]
            hits = scores[key]
            need(gain <= hits <= previous)
            need(hits + loss <= g["opportunities"])
            need(hits == g["poll" + key] + gain - loss)
            need(scores[f"{p}Short"] <= scores[f"{p}Long"])
            previous = hits
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    args = parser.parse_args()
    data = frozen()
    if args.raw:
        need(capture(args.raw) == data)
    print(control(data))
    print("period_seconds reads no_drop short_hits long_hits")
    for p in map(str, PERIODS):
        print(
            p,
            data["all"][p],
            data["noDrop"][p],
            data["hits"][p + "Short"],
            data["hits"][p + "Long"],
        )


if __name__ == "__main__":
    main()

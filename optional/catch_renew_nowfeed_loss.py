"""Offline loss replay on the 129-save trial. Only public hints can be lost."""

import json
import random
import sys
from collections import Counter
from itertools import combinations
from math import comb

from . import catch_renew_nowfeed_drop as source

OUT = source.DATA.parents[1] / "catch-renew-nowfeed-loss.json"
CAP = 280000
SEED = 34251
TRIALS = 512


def need(ok):
    if not ok:
        raise ValueError("NowFeed loss replay mismatch")


def entered(old, current):
    if current["rev"] <= old["rev"] or current["amount"] > CAP:
        return False
    return old["amount"] > CAP or any(
        revision > old["rev"] and total > CAP for revision, total in current["peaks"]
    )


class Replay:
    def __init__(self):
        data = source.frozen()
        rows = data["trial"]
        self.events = []
        self.drops = []
        self.exits = {}
        self.prices = []
        head = None
        for t, row in enumerate(rows):
            amount = json.loads(row["source"])["quote"]["basket_minor"]
            need(row["t"] == t and row["ack"] < data["base"] + 1200 * t + 1000)
            if t < 130:
                need(json.loads(row["verify"])["quote"]["basket_minor"] == amount)
            previous = 289000 if not t else self.prices[-1]
            self.prices.append(amount)
            note = row["note"]
            head = row["published"] or head
            need(head["amount"] == amount and bool(note) == (amount < previous))
            if note:
                need(note["previous"] == previous and note["amount"] == amount)
                self.drops.append(t)
            self.events.append((head, note, amount))
            if amount <= CAP < previous:
                start = t
            if previous <= CAP < amount:
                self.exits[start] = t
        need(len(rows) == 131 and len(self.exits) == 30 and len(self.drops) == 51)
        self.original = source.score(data)["stats"]

    def check_pairs(self):
        # Prove the test history suffices for *any* choice of last and current
        # confirmation on this recording. Full prices are used here only as an oracle.
        pairs = 0
        for a, b in combinations(range(130), 2):
            truth = self.prices[b] <= CAP < max(self.prices[a:b])
            need(entered(self.events[a][0], self.events[b][0]) == truth)
            pairs += 1
        return pairs

    def replay(self, loss, phase):
        old = self.events[0][0]
        reads = []
        shown = []
        for t, (frame, note, price) in enumerate(self.events[1:130], 1):
            # A failed delivery is indistinguishable to this buyer from no drop.
            arrived = None if t in loss else note
            due = t % 3 == phase or (
                arrived and arrived["amount"] <= CAP < arrived["previous"]
            )
            if not due:
                continue
            reads.append(t)
            need(frame["amount"] == price)
            if entered(old, frame):
                shown.append(t)
            old = frame
        # Only after all decisions, compare with complete truth and count duplicates.
        first = {
            a: next((j for j in reads if a <= j < b), None)
            for a, b in self.exits.items()
        }
        need(shown == [j for j in first.values() if j is not None])
        return shown, reads

    def simulate(self, loss, phase):
        shown, reads = self.replay(loss, phase)
        return len(shown), len(reads)

    def uniform(self, phase, k=10):
        # A lost entry is unrecoverable when its whole interval has no poll.
        # A second class has a later poll. The remainder has zero marginal cost.
        poll = {t for t in range(1, 130) if t % 3 == phase}
        missed = sum(poll.isdisjoint(range(a, b)) for a, b in self.exits.items())
        delayed = len(self.exits.keys() - poll) - missed
        rest = len(self.drops) - missed - delayed
        hist = Counter()
        for h in range(min(k, missed) + 1):
            for d in range(min(k - h, delayed) + 1):
                weight = comb(missed, h) * comb(delayed, d) * comb(rest, k - h - d)
                if weight:
                    hist[len(self.exits) - h, len(poll) + missed + delayed - h - d] += (
                        weight
                    )
        need(sum(hist.values()) == comb(len(self.drops), k))
        return hist


def profile(hist):
    count = sum(hist.values())

    def distribution(i):
        marginal = Counter()
        for key, weight in hist.items():
            marginal[key[i]] += weight
        pairs = sorted(marginal.items())

        def quantile(pct):
            total = 0
            for value, mass in pairs:
                total += mass
                if 100 * total >= pct * count:
                    return value
            raise ValueError("empty population")

        return {
            "mean": round(sum(x * n for x, n in pairs) / count, 4),
            "range": [pairs[0][0], pairs[-1][0]],
            "p05_p50_p95": [quantile(p) for p in (5, 50, 95)],
        }

    return {
        "count": count,
        "hits": distribution(0),
        "reads": distribution(1),
        "joint": [[h, c, n] for (h, c), n in sorted(hist.items())],
    }


def calculate():
    lab = Replay()
    drops = lab.drops
    rng = random.Random(SEED)
    samples = [set(rng.sample(drops, 10)) for _ in range(TRIALS)]
    blocks = [set(drops[i : i + 10]) for i in range(len(drops) - 9)]
    out = {}
    for phase in [None, 0, 1, 2]:
        key = "hint" if phase is None else f"plus{phase}"
        exact = lab.uniform(phase)
        sample = Counter(lab.simulate(loss, phase) for loss in samples)
        bursts = Counter(lab.simulate(loss, phase) for loss in blocks)
        need(set(sample) | set(bursts) <= set(exact))
        out[key] = {
            "uniform10": profile(exact),
            "sample10": profile(sample),
            "block10": profile(bursts),
            "clean": list(lab.simulate(set(), phase)),
            "every5": list(lab.simulate(set(drops[4::5]), phase)),
            "no_hints": list(lab.simulate(set(drops), phase)),
        }
        controls = (
            [("private", set()), ("loss", set(drops[4::5]))]
            if phase is None
            else [(f"poll{phase}", set(drops))]
        )
        if phase == 0:
            controls.append(("backup", set(drops[4::5])))
        for name, loss in controls:
            original = lab.original[name]
            need(lab.replay(loss, phase) == (original["seen"], original["checks"]))
    return {
        "source": source.PIN,
        "seed": SEED,
        "saved": 129,
        "hints": len(drops),
        "entries": len(lab.exits),
        "pairs": lab.check_pairs(),
        "false_or_duplicate": 0,
        "policies": out,
    }


def frozen():
    data = calculate()
    need(data == json.loads(OUT.read_bytes()))
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"]:
        result = calculate()
        with OUT.open("x") as f:
            json.dump(result, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    elif not sys.argv[1:]:
        result = frozen()
    else:
        sys.exit("expected no arguments")
    for name, row in result["policies"].items():
        print(
            name,
            row["uniform10"]["hits"],
            row["uniform10"]["reads"],
            row["block10"]["hits"],
            row["no_hints"],
        )

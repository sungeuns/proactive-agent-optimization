"""Can a shared cadence preserve the exact people helped by earlier checks?"""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from itertools import accumulate, groupby
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from . import lantern_circle_history as c

f = c.f
PLAN = c.PLAN.with_name("lantern-bridge-history-plan.ko.md")
OUT = c.OUT.with_name("lantern-bridge-history.json")
PIN = "e1a9aa11d7bfa6461a478f570427c5064047ae753dd06ab76c94d6e968d5c6c7"
MONTHS = c.MONTHS
SOURCE = "bcf735bbd7cb33c0bd5284c1197c5bdb0e219e49"
UNIT = 1000
BASE = ("elapsed", "minutes")
OPTIONS = {
    "feed300": (300, 0, False),
    "feed60": (60, 0, False),
    "feed15": (15, 0, False),
    "feed5": (5, 0, False),
    "feed1": (1, 0, False),
    "delay1": (60, 1, False),
    "delay5": (60, 5, False),
    "delay30": (60, 30, False),
    "gap": (60, 0, True),
}
COVER = ("events", "watches", "opportunities", "short", "last")
COST = ("private", "public")
MEASURES = (
    "both",
    "lost",
    "gained",
    "neither",
    "fast",
    "fast_lost",
    "short",
    "short_lost",
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent paired cadence replay")


def arms(base):
    return (*OPTIONS, "plus", *(("guard",) if base == "minutes" else ()))


# Probability of a scheduled retrieval exactly j minutes after a known retrieval.
def kernel(n):
    p = [1.0]
    for j in range(1, n + 1):
        p.append(((p[j - 5] if j >= 5 else 0) + 30 * (p[j - 6] if j >= 6 else 0)) / 31)
    return p


G = kernel(1440)
TOTAL = [0.0, *accumulate(G)]
# Prefix of scheduled consultations falling on a subset of missed minutes.
GAPS = [
    [0.0, *accumulate(p if j % 10 == phase else 0.0 for j, p in enumerate(G))]
    for phase in range(10)
]


class Result(NamedTuple):
    chance: float
    fast: float
    reads: float


def outcome(when, begin, end, reads):
    return Result(int(when < end), int(when < min(end, begin + 60)), reads)


def windows(changes, limit, stop):
    ts = []
    hit = None
    for t, price, _ in changes:
        if 0 < price <= limit:
            if hit is None:
                hit = t
        elif hit is not None:
            ts.append((hit, t))
            hit = None
    if hit is not None:
        ts.append((hit, stop))
    return ts


def first_tick(wins, stop, period, offset=0, skip=False):
    for a, b in wins:
        t = a + (offset - a) % period
        if skip and t % 600 == 0:
            t += period
        if t < b:
            return t
    return stop


def shared(wins, stop, period, delay, skip):
    # Submit while the public state matches. The completion also needs to match.
    # Charge the call if consent or price stops in transit.
    reads = 0
    for i, (a, b) in enumerate(wins):
        t = a + (-a) % period
        if skip and t % 600 == 0:
            t += period
        if t >= b:
            continue
        reads += 1
        if t + delay < b or any(x <= t + delay < y for x, y in wins[i + 1 :]):
            return t + delay, reads
    return stop, reads


def minutes(wins, start, stop, mode):
    """Random renewal schedule. 'plus' adds every minute. 'guard' keeps missed ticks."""
    begin, end = wins[0]
    origin = start // 60 + 1
    scheduled = (stop - 1) // 60 - origin + 1
    guard = mode == "guard"
    cutoff = stop if mode == "old" else first_tick(wins, stop, 60, skip=guard)
    n = min(scheduled, (cutoff - 1) // 60 - origin + 1)
    prefix = GAPS[(-origin) % 10] if guard else TOTAL
    reads = prefix[n]
    # Event at j is first if it occurs and no earlier eligible check occurred.
    # Subtract paths with first success at k, renewed from k. Only the first
    # six minutes can be first in an unbroken interval of ordinary checks.
    first = []
    for a, b in wins:
        if a >= cutoff:
            break
        lo = (a + 59) // 60 - origin
        hi = min(n, (b - 1) // 60 - origin + 1)
        if guard:
            lo += (-origin - lo) % 10
        for j in range(lo, min(hi, lo + 6), 10 if guard else 1):
            prob = max(0.0, G[j] - sum(p * G[j - k] for k, p in first))
            if prob:
                first.append((j, prob))
                # After a hit the next missed-feed slot has relative phase zero.
                continuation = GAPS[0] if guard else TOTAL
                reads -= prob * (continuation[n - j] - 1)
        if not guard and hi - lo >= 6:
            break
    chances = [((j + origin) * 60, p) for j, p in first]
    if cutoff < stop:
        odds = max(0.0, 1 - sum(p for _, p in first))
        chances.append((cutoff, odds))
        reads += odds

    def p(t):
        return min(1.0, sum(m for s, m in chances if s < t))

    return Result(p(end), p(min(end, begin + 60)), reads)


def compare(old, new, short, superset):
    # With a deterministic feed, each opportunity is either caught or missed.
    # For additive or guarded schedules, the first old hit is preserved or earlier.
    both = old.chance if superset else old.chance * new.chance
    lost_fast = 0.0 if superset else old.fast * (1 - new.fast)
    require(0 <= old.chance <= 1 and 0 <= new.chance <= 1 and new.chance >= both - 1e-8)
    return dict(
        zip(
            MEASURES,
            (
                both,
                old.chance - both,
                max(0.0, new.chance - both),
                max(0.0, 1 - old.chance - new.chance + both),
                new.fast,
                lost_fast,
                new.chance * short,
                (old.chance - both) * short,
            ),
            strict=True,
        )
    )


class Replay:
    def __init__(self):
        self.counts = Counter(dict.fromkeys(COVER, 0))
        self.idle = Counter()
        self.direct = 0
        self.base = {
            k: Counter(dict.fromkeys(("hits", "fast", "short", "private"), 0))
            for k in BASE
        }
        self.pairs = {
            k: {a: Counter(dict.fromkeys((*MEASURES, "private"), 0)) for a in arms(k)}
            for k in BASE
        }

    def watch(self, start, stop, wins):
        self.counts["watches"] += 1
        if not wins:
            self.idle[(start // 60 + 1) % 10, (stop - 1) // 60 - start // 60] += 1
            self.direct += (stop - start - 1) // 300
            return
        a, b = wins[0]
        short = b - a < 300
        self.counts["opportunities"] += 1
        self.counts["short"] += short
        elapsed = first_tick(wins, stop, 300, offset=start)

        def fixed(t, extra):
            return outcome(t, a, b, (min(t, stop - 1) - start) // 300 + extra)

        reference = {
            "elapsed": fixed(elapsed, 0),
            "minutes": minutes(wins, start, stop, "old"),
        }
        common = {
            k: outcome(t, a, b, r)
            for k, v in OPTIONS.items()
            for t, r in [shared(wins, stop, *v)]
        }
        supplement = first_tick(wins, stop, 60)
        for key, old in reference.items():
            self.base[key].update(
                hits=old.chance,
                fast=old.fast,
                short=old.chance * short,
                private=old.reads,
            )
            options = common.copy()
            if key == "elapsed":
                options["plus"] = fixed(
                    min(supplement, elapsed), int(supplement < elapsed)
                )
            else:
                options["plus"] = minutes(wins, start, stop, "plus")
                options["guard"] = minutes(wins, start, stop, "guard")
            for arm, new in options.items():
                r = self.pairs[key][arm]
                r["private"] += new.reads
                r.update(compare(old, new, short, arm in ("plus", "guard")))

    def product(self, rows, last, unused, seed):
        self.counts["last"] = last
        entries = {}
        values = {}
        changes = []
        ticks = []
        rows.sort()
        for t, events in groupby(rows, key=lambda x: x[0]):
            samples = []
            for _, kind, user, price in events:
                if not kind:
                    samples.append(price)
                    if user not in entries:
                        entries[user] = [t, bool(price), t + f.DAY, False]
                        continue
                if user not in entries:
                    continue
                info = entries[user]
                if t == info[0]:
                    info[3] |= bool(kind)
                    info[1] |= bool(price) and not kind
                elif t < info[2]:
                    info[2] = t
            if samples:
                values[t] = p = f.history.one(samples)
                if not changes or changes[-1][1] != p:
                    ticks.append(t)
                    changes.append((t, p, False))
        for start, known, stop, tied in entries.values():
            if start + f.DAY > last or tied or not known or not values[start]:
                continue
            i = bisect_right(ticks, start)
            spans = ()
            if i < len(ticks) and ticks[i] < stop:
                spans = windows(
                    changes[i : bisect_right(ticks, stop - 1, lo=i)],
                    95 * values[start] // 100,
                    stop,
                )
            self.watch(start, stop, spans)

    def finish(self, events):
        self.counts["events"] = events

        def scale(row):
            return {k: round(v * UNIT) for k, v in row.items()}

        def idle(mode):
            return sum(
                (GAPS[-phase % 10] if mode == "guard" else TOTAL)[n] * count
                for (phase, n), count in sorted(self.idle.items())
            )

        result = {"counts": dict(self.counts)}
        for k in BASE:
            visits = self.direct if k == "elapsed" else idle(k)
            base = self.base[k].copy()
            base["private"] += visits
            result[k] = {"old": scale(base)}
            for arm, pair in self.pairs[k].items():
                period = OPTIONS[arm][0] if arm in OPTIONS else 60
                r = pair.copy()
                if arm == "plus":
                    r["private"] += visits
                elif arm == "guard":
                    r["private"] += idle("guard")
                r["public"] = self.counts["last"] // period
                result[k][arm] = scale(r)
        return result


def replay(root, key):
    r = Replay()
    with patch.object(f, "product", r.product):
        _, data = f.replay((root, key))
    print(key, data["coverage"]["rows"], r.counts["opportunities"], flush=True)
    return r.finish(data["coverage"]["rows"])


def collect(root):
    return {
        "source": c.PIN,
        "pricebuddy": SOURCE,
        "plan": f.history.digest(PLAN),
        "unit": UNIT,
        "parts": {k: replay(root, k) for k in MONTHS},
    }


def verify(doc):
    require(
        type(doc) is dict
        and set(doc) == {"source", "pricebuddy", "plan", "unit", "parts"}
    )
    require(
        doc["source"] == c.PIN
        and doc["pricebuddy"] == SOURCE
        and doc["plan"] == f.history.digest(PLAN)
        and type(doc["unit"]) is int
        and doc["unit"] == UNIT
    )
    require(type(doc["parts"]) is dict and set(doc["parts"]) == set(MONTHS))
    earlier = c.sparse.load()["parts"]
    control = f.load()["parts"]
    for m, part in doc["parts"].items():
        require(type(part) is dict and set(part) == {"counts", *BASE})
        meta = part["counts"]
        c.counts(meta, COVER)
        ref = earlier[m]["counts"]
        for k in ("events", "watches", "opportunities", "short"):
            require(ref[k] == meta[k])
        require(meta["last"] // 300 == ref["active_slots"])
        all_count = UNIT * meta["opportunities"]
        short = UNIT * meta["short"]
        prior = control[m]["poll300"]
        require(
            part["elapsed"]["old"]
            == {
                key: UNIT * prior[old]
                for key, old in zip(
                    ("hits", "short", "fast", "private"),
                    ("first", "short", "under60", "scheduled"),
                    strict=True,
                )
            }
        )
        for baseline in BASE:
            section = part[baseline]
            require(type(section) is dict and set(section) == {"old", *arms(baseline)})
            old = section["old"]
            c.counts(old, ("hits", "fast", "short", "private"))
            require(
                old["hits"] <= all_count
                and old["short"] <= min(old["hits"], short)
                and old["fast"] <= old["hits"] <= old["private"]
            )
            for key in arms(baseline):
                q = section[key]
                c.counts(q, (*COST, *MEASURES))
                period = OPTIONS[key][0] if key in OPTIONS else 60
                require(q["public"] == meta["last"] // period * UNIT)
                require(abs(q["both"] + q["lost"] - old["hits"]) <= 1)
                require(
                    abs(
                        sum(q[k] for k in ("both", "lost", "neither", "gained"))
                        - all_count
                    )
                    <= 2
                )
                now = q["both"] + q["gained"]
                require(
                    q["fast"] <= now + 1 <= q["private"] + 2
                    and q["short"] <= min(now + 1, short)
                )
                require(
                    q["fast_lost"] <= old["fast"]
                    and q["short_lost"] <= min(old["short"], q["lost"])
                )
                require(old["fast"] - q["fast_lost"] <= q["fast"] + 1)
                require(old["short"] - q["short_lost"] <= q["short"] + 1)
                if baseline == "elapsed":
                    require(not any(x % UNIT for x in q.values()))
                if key in OPTIONS:
                    other = part["elapsed"][key]
                    require(
                        all(
                            q[metric] == other[metric]
                            for metric in (*COST, "fast", "short")
                        )
                    )
                    require(abs(now - other["both"] - other["gained"]) <= 1)
                    if key == "feed300":
                        require(
                            abs(now - ref["first"] * UNIT) <= 1
                            and q["fast"] == ref["under60"] * UNIT
                            and q["short"] == ref["short_first"] * UNIT
                            and q["private"] == ref["price_reads"] * UNIT
                        )
                    if key == "feed1":
                        require(abs(now - all_count) <= 1 and q["fast"] == all_count)
                if key in ("plus", "guard") or (
                    baseline == "minutes"
                    and key in ("feed60", "feed15", "feed5", "feed1")
                ):
                    require(not q["lost"] and not q["fast_lost"])
            if baseline == "minutes":
                require(section["guard"]["private"] <= section["plus"]["private"])
                require(
                    all(
                        abs(section["plus"][k] - section["feed60"][k]) <= 1
                        for k in MEASURES
                    )
                )
    return doc


def load():
    require(f.history.digest(OUT) == PIN)
    doc = verify(json.loads(OUT.read_bytes()))
    require(f.raw(doc) == OUT.read_bytes())
    return doc


def combine(doc, months=MONTHS):
    out = {"counts": Counter()}
    for base in BASE:
        out[base] = {a: Counter() for a in ("old", *arms(base))}
    for month in months:
        part = doc["parts"][month]
        out["counts"].update(part["counts"])
        for key in BASE:
            for arm, metrics in part[key].items():
                out[key][arm].update(metrics)
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    opt = cli.parse_args()
    doc = load()
    if opt.archives:
        require(f.raw(verify(collect(opt.archives))) == OUT.read_bytes())
    for months in (MONTHS, MONTHS[1:]):
        group = combine(doc, months)
        print(months, dict(group["counts"]))
        setup = group["counts"]["watches"]
        for base in BASE:
            section = group[base]
            print(base, {k: v / UNIT for k, v in section["old"].items()})
            print(
                "arm hits lost gained fast fast_lost short short_lost private public ratio_including_registration"
            )
            for arm in arms(base):
                q = section[arm]
                total = q["both"] + q["gained"]
                ratio = (setup * UNIT + section["old"]["private"]) / (
                    setup * UNIT + q["private"] + q["public"]
                )
                print(
                    arm,
                    total / UNIT,
                    *(
                        q[k] / UNIT
                        for k in (
                            "lost",
                            "gained",
                            "fast",
                            "fast_lost",
                            "short",
                            "short_lost",
                            *COST,
                        )
                    ),
                    round(ratio, 2),
                )


if __name__ == "__main__":
    main()

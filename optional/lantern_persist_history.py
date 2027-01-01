"""First-view price windows under recurring device outages. Store only monthly totals."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from . import lantern_flare_history as f

MONTHS = ("nov", "dec", "jan", "feb")
PLAN = f.PLAN.with_name("lantern-persist-history-plan.ko.md")
OUT = f.REPORT.parent.parent / "lantern-persist-history.json"
PIN = "6a1278c858edc24f9710f61516c137c7e2a731065e596dd23c5dd0bfbddd050a"
# (period, UTC phase), with account-based phase when None
SCENARIOS = {
    "30s": (300, None),
    "6m": (3600, None),
    "144m": (f.DAY, None),
    "utc00": (f.DAY, 0),
    "utc08": (f.DAY, 28800),
    "utc16": (f.DAY, 57600),
}
ARMS = ("direct", "retry", "ttl60", "latest", "marked", "all", "page")
STORED = ("ttl60", "latest", "marked")
METRICS = (
    "sends",
    "offline",
    "stores",
    "releases",
    "resumes",
    "reads",
    "first",
    "later",
    "under900",
    "before_return",
    "seen_again",
    "reversed",
)
WINDOWS = ("away", "closed", "missed_arrival", "closed_at_arrival")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent intermittent-device replay")


def phase(user, period, utc):
    if utc is not None:
        return utc
    return ((user * 2654435761) & 0xFFFFFFFF) * period >> 32


def resume(t, period, origin):
    """Earliest usable second at or after t. Outage is [origin, origin+width)."""
    return t + max(0, period // 10 - (t - origin) % period)


def reconnections(start, stop, period, origin):
    first = start + 1 + (origin + period // 10 - start - 1) % period
    return range(first, stop, period)


class Outcome(NamedTuple):
    hit: int
    sends: int
    offline: int
    stores: int
    releases: int
    resumes: int
    reads: int


def evaluate(arm, changes, start, stop, limit, period, origin):
    """Replay sender attempts, then deliver newest-first at each arrival second."""
    joins = reconnections(start, stop, period, origin)
    attempts = []
    arrivals = []
    held = {}
    for stamp, price, _ in changes if arm != "page" else ():
        for offset in (0, 30, 60) if arm == "retry" else (0,):
            sent = stamp + offset
            if sent >= stop:
                break
            due = sent + 5
            ready = resume(due, period, origin)
            lost = ready != due
            attempts.append((sent, due, lost))
            if due >= stop:
                continue
            if not lost:
                arrivals.append((due, -stamp, price))
            elif arm in STORED and ready < stop:
                held[ready] = (-stamp, price)
    # Entries in held collapse all missed changes per watch per interruption.
    for ready, (neg, price) in held.items():
        if arm != "ttl60" or ready + neg < 60:
            arrivals.append((ready, neg, price if arm != "marked" else None))

    # All-interest reads happen even without changes. Price is initially above
    # threshold. Find the first valid reconnect arithmetically, count all earlier reads.
    hit = stop
    if arm in ("all", "page"):
        for i, (stamp, price, _) in enumerate(changes):
            if 0 < price <= limit:
                when = (
                    joins.start
                    + max(0, (stamp - joins.start + period - 1) // period) * period
                )
                end = changes[i + 1][0] if i + 1 < len(changes) else stop
                if when < end:
                    hit = when
                    break
    reads = pos = 0
    newest = last_read = None
    for when, neg, price in sorted(arrivals):
        if when >= hit:
            break
        # A dirty flag always prompts a lookup, even if a simultaneous live
        # update supersedes the stored value. At most one read per second.
        if price is not None:
            if newest is not None and neg >= newest:
                continue
            newest = neg
            if not 0 < price <= limit:
                continue
        if when == last_read or (arm == "all" and when in joins):
            continue
        last_read = when
        reads += 1
        while pos + 1 < len(changes) and changes[pos + 1][0] <= when:
            pos += 1
        if 0 < changes[pos][1] <= limit:
            hit = when
    resumes = len(range(joins.start, min(stop, hit + 1), period))
    if arm in ("all", "page"):
        reads += resumes
    sends = offline = stores = 0
    for sent, due, lost in attempts:
        if sent <= hit:
            sends += 1
            offline += lost
            stores += int(lost and due < stop and due <= hit and arm in STORED)
    releases = sum(
        ready <= hit and (arm != "ttl60" or ready + neg < 60)
        for ready, (neg, _) in held.items()
    )
    return Outcome(hit, sends, offline, stores, releases, resumes, reads)


def blank():
    return {
        "coverage": Counter(dict.fromkeys(f.COVERAGE, 0)),
        **{
            name: {
                "windows": Counter(dict.fromkeys(WINDOWS, 0)),
                **{a: Counter(dict.fromkeys(METRICS, 0)) for a in ARMS},
            }
            for name in SCENARIOS
        },
    }


class Replay:
    def __init__(self):
        self.data = blank()
        self.idle = dict.fromkeys(SCENARIOS, 0)

    def watch(self, user, changes, start, stop, price, times):
        c = self.data["coverage"]
        c["change"] += 1
        limit = 95 * price // 100
        target = f.opportunity(changes, limit, stop)
        subset = {}
        if target:
            begin, end = target
            c["opportunity"] += 1
            subset = {
                "before_return": stop < start + f.DAY,
                "seen_again": bisect_right(times, begin + 59)
                < bisect_right(times, end - 1),
                "reversed": end != stop,
            }
            for key, flag in subset.items():
                c[key] += flag
            c["short"] += end - begin < 300
            c["reversed_short"] += end != stop and end - begin < 300
        for name, (period, utc) in SCENARIOS.items():
            origin = phase(user, period, utc)
            table = self.data[name]
            if target:
                w = table["windows"]
                opening = resume(begin, period, origin)
                w["away"] += opening != begin
                w["closed"] += opening >= end
                due = begin + 5
                receipt = resume(due, period, origin)
                w["missed_arrival"] += due < end and receipt != due
                w["closed_at_arrival"] += due < end <= receipt
            for arm in ARMS:
                r = evaluate(arm, changes, start, stop, limit, period, origin)
                rec = table[arm]
                for key in Outcome._fields[1:]:
                    rec[key] += getattr(r, key)
                if r.hit == stop:
                    continue
                require(target and begin <= r.hit)
                if r.hit >= end:
                    rec["later"] += 1
                    continue
                rec["first"] += 1
                rec["under900"] += r.hit - begin < 900
                for key, flag in subset.items():
                    rec[key] += flag

    def product(self, rows, last, unused, seed):
        """Preserve Flare first-view exclusions, retaining account phase in memory."""
        rows.sort()
        users = {}
        timeline = {}
        ticks = []
        prices = []
        for t, group in groupby(rows, key=lambda e: e[0]):
            samples = []
            for _, kind, user, price in group:
                if kind == 0:
                    samples.append(price)
                    if user not in users:
                        users[user] = [t, bool(price), t + f.DAY, False]
                state = users.get(user)
                if state is None:
                    continue
                if state[0] == t:
                    if kind:
                        state[3] = True
                    elif price:
                        state[1] = True
                elif t < state[2]:
                    state[2] = t
            if samples:
                timeline[t] = value = f.history.one(samples)
                if not prices or value != prices[-1][1]:
                    prices.append((t, value, False))
                    ticks.append(t)
        times = list(timeline)
        c = self.data["coverage"]
        c["first"] += len(users)
        for user, (start, known, stop, tied) in users.items():
            if start + f.DAY > last:
                c["right"] += 1
            elif tied:
                c["tied"] += 1
            elif not known or not timeline[start]:
                c["unknown"] += 1
            else:
                c["watches"] += 1
                c["return"] += stop < start + f.DAY
                j = bisect_right(times, start)
                c["other"] += j < len(times) and times[j] < stop
                left = bisect_right(ticks, start)
                right = bisect_right(ticks, stop - 1, lo=left)
                if left == right:
                    for name, (period, utc) in SCENARIOS.items():
                        origin = phase(user, period, utc)
                        self.idle[name] += len(
                            reconnections(start, stop, period, origin)
                        )
                else:
                    self.watch(
                        user, prices[left:right], start, stop, timeline[start], times
                    )

    def finish(self, rows):
        self.data["coverage"]["rows"] = rows
        for name, count in self.idle.items():
            for arm in ARMS:
                self.data[name][arm]["resumes"] += count
            self.data[name]["all"]["reads"] += count
            self.data[name]["page"]["reads"] += count
        return self.data


def replay(job):
    r = Replay()
    with patch.object(f, "product", r.product):
        key, original = f.replay(job)
    return key, r.finish(original["coverage"]["rows"])


def collect(root, workers=2):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, key) for key in MONTHS]))
    return {"parts": parts, "plan": f.history.digest(PLAN), "source": f.PIN}


def combine(doc, months=MONTHS):
    total = blank()
    for month in months:
        part = doc["parts"][month]
        total["coverage"].update(part["coverage"])
        for name in SCENARIOS:
            for arm, rec in part[name].items():
                total[name][arm].update(rec)
    return total


def cost(data, name, arm, with_resume=False):
    rec = data[name][arm]
    return (
        (1 if arm == "page" else 3) * data["coverage"]["watches"]
        + sum(rec[k] for k in ("sends", "stores", "releases", "reads"))
        + (rec["resumes"] if with_resume else 0)
    )


def verify(doc):
    require(type(doc) is dict and set(doc) == {"parts", "plan", "source"})
    require(doc["plan"] == f.history.digest(PLAN) and doc["source"] == f.PIN)
    require(type(doc["parts"]) is dict and set(doc["parts"]) == set(MONTHS))
    baseline = f.load()["parts"]
    for month, data in doc["parts"].items():
        require(type(data) is dict and set(data) == set(blank()))
        c = data["coverage"]
        require(type(c) in (dict, Counter) and set(c) == set(f.COVERAGE))
        require(c == baseline[month]["coverage"])
        require(all(type(n) is int and n >= 0 for n in c.values()))
        for name, (period, _) in SCENARIOS.items():
            table = data[name]
            require(type(table) is dict and set(table) == set(ARMS) | {"windows"})
            w = table["windows"]
            require(type(w) in (dict, Counter) and set(w) == set(WINDOWS))
            require(all(type(n) is int and n >= 0 for n in w.values()))
            require(0 <= w["closed"] <= w["away"] <= c["opportunity"])
            require(
                0 <= w["closed_at_arrival"] <= w["missed_arrival"] <= c["opportunity"]
            )
            for arm in ARMS:
                rec = table[arm]
                require(type(rec) in (dict, Counter) and set(rec) == set(METRICS))
                require(all(type(n) is int and n >= 0 for n in rec.values()))
                require(
                    rec["releases"] <= rec["stores"] <= rec["offline"] <= rec["sends"]
                )
                require(arm in STORED or not rec["stores"])
                require(rec["resumes"] <= c["watches"] * (f.DAY // period))
                require(rec["releases"] <= rec["resumes"])
                if arm == "all":
                    require(
                        rec["resumes"] <= rec["reads"] <= rec["resumes"] + rec["sends"]
                    )
                elif arm != "page":
                    require(rec["reads"] <= rec["sends"])

                require(
                    rec["under900"] <= rec["first"] <= c["opportunity"] - w["closed"]
                )
                require(
                    rec["first"] + rec["later"] <= min(c["opportunity"], rec["reads"])
                )
                for key in ("before_return", "seen_again", "reversed"):
                    require(rec[key] <= min(c[key], rec["first"]))
                    require(rec["first"] - rec[key] <= c["opportunity"] - c[key])
                if arm == "page":
                    require(not rec["sends"] and rec["reads"] == rec["resumes"])
            for better, worse in (
                ("retry", "direct"),
                ("ttl60", "direct"),
                ("latest", "ttl60"),
                ("marked", "latest"),
                ("all", "marked"),
                ("all", "page"),
            ):
                for key in (
                    "first",
                    "under900",
                    "before_return",
                    "seen_again",
                    "reversed",
                ):
                    require(table[better][key] >= table[worse][key])
                require(table[better]["resumes"] <= table[worse]["resumes"])
    return doc


def load():
    require(f.history.digest(OUT) == PIN)
    report = OUT.read_bytes()
    doc = verify(json.loads(report))
    require(f.raw(doc) == report)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    args = parser.parse_args()
    doc = load()
    if args.archives:
        require(f.raw(verify(collect(args.archives))) == OUT.read_bytes())
    data = combine(doc)
    print("scenario arm first under900 before_return cost cost_with_reconnect")
    for name in SCENARIOS:
        for arm in ARMS:
            r = data[name][arm]
            print(
                name,
                arm,
                r["first"],
                r["under900"],
                r["before_return"],
                cost(data, name, arm),
                cost(data, name, arm, True),
            )


if __name__ == "__main__":
    main()

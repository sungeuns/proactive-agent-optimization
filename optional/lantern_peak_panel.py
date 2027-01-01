"""Track repeated budget windows in fully observed daily seller histories."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

from . import lantern_tag_panel as prior
from . import patrol_history as patrol

OUT = patrol.OUT.with_name("lantern-peak-panel.json")
PLAN = patrol.PLAN.with_name("lantern-peak-panel-plan.ko.md")
PIN = "4962fe9636ee00fb3d543f05f90810ad358c44bfd173ced42bfc69ac3e096e63"
BUDGETS = (0, 1, 5, 10)
HORIZONS = {
    "1": {14: (7, 14), 21: (1, 3, 7, 21), 42: (7, 14, 21, 42)},
    "2": {14: (7, 14), 21: (1, 3, 7, 21)},
}
METHODS = (
    "total1",
    "total2",
    "pair1",
    "pair2",
    "peak1",
    "peak2",
    "old_max",
    "suffix",
    "total8",
    "peak8",
    "turn1",
    "turn2",
    "turn8",
    "unlimited_turns",
)


def require(condition):
    if not condition:
        raise ValueError("Inconsistent re-entry evidence")


def push(stack, day, total):
    """Each surviving date is the last date the corresponding value occurred."""
    while stack and stack[-1][1] <= total:
        stack.pop()
    stack.append((day, total))


def full_suffix(totals, end):
    """Independent reverse scan. Ties retain the latest date."""
    keep = []
    maximum = -1
    for day in range(end, -1, -1):
        if totals[day] > maximum:
            maximum = totals[day]
            keep.append((day, maximum))
    return keep[::-1]


def over_date(stack, last, cap):
    return next((i for i, p in reversed(stack) if i > last and p > cap), None)


class State(NamedTuple):
    total: tuple
    pair: tuple
    peaks: tuple
    turns: tuple
    cuts: tuple


def histories(rows):
    """Produce end-dated sum runs, item/fee runs and the decreasing peak history."""
    totals = [a + b for a, b, *_ in rows]
    whole = []
    pair = []
    stack = []
    turns = []
    cuts = [-1, -1, -1]
    rose = False
    states = []
    for day, price in enumerate(totals):
        if day and price == totals[day - 1]:
            whole.pop()
        if day and rows[day][:2] == rows[day - 1][:2]:
            pair.pop()
        whole.append((day, price))
        pair.append((day, price))
        push(stack, day, price)
        require(stack == full_suffix(totals, day))
        if day and totals[day - 1] != price:
            previous = totals[day - 1]
            if rose and previous > price:
                turns.append((day - 1, previous))
            while turns and turns[-1][1] <= price:
                turns.pop()
            for i, limit in enumerate((1, 2, 8)):
                if len(turns) > limit:
                    cuts[i] = max(cuts[i], turns[-limit - 1][0])
            rose = price > previous
        states.append(
            State(tuple(whole), tuple(pair), tuple(stack), tuple(turns), tuple(cuts))
        )
    return totals, states


def windows(totals, cap):
    """Label each active day by its window's start independently of the stack."""
    active_since = None
    count = 0
    ids = []
    starts = []
    for day, total in enumerate(totals):
        if total > cap:
            active_since = None
        elif active_since is None:
            active_since = day
            if day:
                count += 1
        ids.append(active_since)
        starts.append(count)
    return ids, starts


def witnesses(state, last):
    """Return evidence for each rule. Current cannot exceed the cap on re-entry."""
    found = []
    for tail in state[:3]:
        recent = 0
        for rank in (2, 3):
            if len(tail) >= rank and tail[-rank][0] > last:
                recent = max(recent, tail[-rank][1])
            found.append(recent)
    stamp, high = state.peaks[0]
    found.append(high if stamp > last else 0)
    found.append(next(p for d, p in state.peaks if d > last))
    for tail in (state.total, state.peaks):
        found.append(max((p for d, p in tail[-9:-1] if d > last), default=0))
    for cut in (*state.cuts, -1):
        found.append(next((p for d, p in state.turns if d > max(cut, last)), 0))
    return found


def pack(counter):
    return [[*key, n] for key, n in sorted(counter.items())]


def concentration(counter):
    return [len(counter), max(counter.values(), default=0), sum(counter.values())]


class Episodes:
    def __init__(self):
        self.visits = Counter()
        self.sequences = Counter()
        self.sellers = Counter()
        self.products = Counter()
        self.outside = Counter()

    def record(self, seller, code, totals, states, cap, visits):
        ids, starts = windows(totals, cap)
        exposed = reentries = 0
        for last, now, values, pattern in visits:
            fresh = ids[now] is not None and ids[now] > last
            live = ids[now] is not None
            past = ids[last] is not None
            witness = over_date(states[now].peaks, last, cap) if live else None
            require(fresh == (live and (not past or witness is not None)))
            if fresh:
                require((last if witness is None else witness) + 1 == ids[now])
                exposed += 1
            if fresh and past:
                flags = "".join("1" if p > cap else "0" for p in values)
                require(flags[-1] == "1")
                self.sellers[seller] += 1
                self.products[code] += 1
                self.outside[pattern] += 1
                reentries += 1
            else:
                flags = "entry" if fresh else "continuing" if live else "inactive"
            self.visits[flags] += 1
        self.sequences[starts[-1], exposed, reentries] += 1

    def dump(self):
        return {
            "states": self.visits,
            "paths": pack(self.sequences),
            "sellers": concentration(self.sellers),
            "products": concentration(self.products),
            "patterns": self.outside,
        }


class Schedule:
    def __init__(self, stride):
        self.stride = stride
        self.actors = {cut: Episodes() for cut in BUDGETS}
        self.possible = Counter()
        self.limits = Counter()

    def record(self, code, seller, rows, totals, states, base):
        visits = []
        for now in range(self.stride, len(totals), self.stride):
            last = now - self.stride
            values = witnesses(states[now], last)
            endmax = max(totals[last], totals[now])
            highest = max(totals[last + 1 : now + 1])
            require(values[METHODS.index("suffix")] == highest)
            if states[now].cuts[-1] > last:
                self.possible["discarded_after_visit"] += 1
            self.possible["visits"] += 1
            pattern = ""
            if highest > endmax:
                require(values[-1] == highest)
                self.possible["any"] += 1
                self.possible["at_least_five_percent"] += int(
                    (highest - endmax) * 100 >= 5 * highest
                )
                self.possible["same_amount"] += int(totals[last] == totals[now])
                self.possible["same_components"] += int(rows[last] == rows[now])
                if rows[last] == rows[now]:
                    pattern = "same_pair"
                elif totals[last] == totals[now]:
                    pattern = "same_total"
                else:
                    pattern = "new_total"
                if all(x[0] == rows[last][0] for x in rows[last : now + 1]):
                    pattern += "_unit_fixed"
                for m, value in zip(METHODS, values, strict=True):
                    if value < highest:
                        self.limits[m] += 1
            visits.append((last, now, values, pattern))
        for cut, actor in self.actors.items():
            actor.record(
                seller, code, totals, states, base * (100 - cut) // 100, visits
            )

    def dump(self):
        return {
            "possible": self.possible,
            "limits": self.limits,
            "budgets": {str(k): v.dump() for k, v in self.actors.items()},
        }


class Period:
    def __init__(self, steps):
        self.schedules = {k: Schedule(k) for k in steps}
        self.depth = Counter()
        self.sellers = set()
        self.products = set()

    def record(self, code, seller, rows, base):
        self.sellers.add(seller)
        self.products.add(code)
        totals, states = histories(rows)
        last = states[-1]
        self.depth[
            len(last.total),
            len(last.pair),
            len(last.peaks),
            max(len(s.peaks) for s in states),
            len(last.turns),
            max(len(s.turns) for s in states),
        ] += 1
        for schedule in self.schedules.values():
            schedule.record(code, seller, rows, totals, states, base)

    def dump(self):
        return {
            "products": len(self.products),
            "sellers": len(self.sellers),
            "depth": pack(self.depth),
            "schedules": {str(k): v.dump() for k, v in self.schedules.items()},
        }


def quality(timeline, left, right, base, dates, last):
    if right > last:
        return "censored"
    if left not in dates or right not in dates:
        return "endpoint_calendar"
    if left not in timeline or right not in timeline:
        return "endpoint_offer"
    if any(d not in dates for d in range(left + 1, right)):
        return "inside_calendar"
    if any(d not in timeline for d in range(left + 1, right)):
        return "inside_offer"
    if any(timeline[d][2:] != base[2:] for d in range(left, right + 1)):
        return "different_flags"
    return "complete"


def direct_check(timeline):
    """Independent 21-day control using runs of eligible days, no history stack."""
    left = min(timeline)
    if not all(left + i in timeline for i in range(22)):
        return Counter()
    seq = [timeline[left + i] for i in range(22)]
    if len({x[2:] for x in seq}) != 1:
        return Counter()
    totals = [x[0] + x[1] for x in seq]
    active = [100 * p <= 95 * totals[0] for p in totals]
    markers = {7, 14, 21}
    out = Counter(tracks=1)
    for yes, items in groupby(range(22), key=active.__getitem__):
        days = set(items)
        if not yes:
            continue
        out["started"] += 1
        out["open_at_visit"] += bool(days & markers)
    for right in markers:
        if not active[right]:
            continue
        if not active[right - 7]:
            out["latest_only"] += 1
        elif False in active[right - 6 : right]:
            out["merged"] += 1
            runs = [price for price, _ in groupby(totals[right - 6 : right + 1])]
            if all(100 * p <= 95 * totals[0] for p in runs[-3:]):
                out["missed_two"] += 1
        else:
            out["still_active"] += 1
    return out


def analyze(panel, run):
    start, end = map(prior.day_number, patrol.WINDOWS[int(run)])
    periods = {h: Period(steps) for h, steps in HORIZONS[run].items()}
    periods["weeks"] = Period((7,))
    periods["restart"] = Period((7,))
    partial = Counter()
    audits = {h: Counter() for h in periods}
    dates = set()
    n = series = 0
    direct = Counter()
    for days in panel.values():
        dates.update(d for d in days if start <= d <= end)
    for code, days in panel.items():
        timelines = defaultdict(dict)
        for day, (_, offers, _) in days.items():
            if start <= day <= end:
                for seller, record in offers.items():
                    if not isinstance(record, str):
                        timelines[seller][day] = record
                        n += 1
        for seller, timeline in timelines.items():
            series += 1
            direct.update(direct_check(timeline))
            first = min(timeline)
            initial = timeline[first]
            base = initial[0] + initial[1]
            for key, period in periods.items():
                if key == "restart":
                    observed = []
                    for d in sorted(timeline):
                        if observed and (
                            d != observed[-1] + 1
                            or timeline[d][2:] != timeline[observed[-1]][2:]
                        ):
                            observed = []
                        observed.append(d)
                        if len(observed) == 22:
                            reset = timeline[observed[0]]
                            period.record(
                                code,
                                seller,
                                [timeline[j] for j in observed],
                                sum(reset[:2]),
                            )
                            audits[key]["complete"] += 1
                            break
                    else:
                        audits[key]["excluded"] += 1
                    continue
                stride = 7 if key == "weeks" else key
                for i in range(3 if key == "weeks" else 1):
                    left = first + i * stride
                    right = left + stride
                    state = quality(timeline, left, right, initial, dates, end)
                    audits[key][state] += 1
                    if key == "weeks" and state in ("inside_calendar", "inside_offer"):
                        observed = [
                            timeline[j] for j in range(left, right + 1) if j in timeline
                        ]
                        cap = base * 95 // 100
                        if any(r[2:] != initial[2:] for r in observed):
                            partial["flags"] += 1
                        elif max(sum(observed[0][:2]), sum(observed[-1][:2])) > cap:
                            partial["outside"] += 1
                        elif any(sum(r[:2]) > cap for r in observed):
                            partial["observed_exit"] += 1
                        else:
                            partial["uncertain"] += 1
                    if state == "complete":
                        rows = [timeline[d] for d in range(left, right + 1)]
                        period.record(code, seller, rows, base)
    return {
        "valid": n,
        "partial": partial,
        "direct": direct,
        "series": series,
        "dates": len(dates),
        "periods": {
            str(k): {**v.dump(), "audit": audits[k]} for k, v in periods.items()
        },
    }


def source(path):
    with gzip.open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    require(digest == prior.verify()["source"]["daily_sha256"])
    panels = {}
    with gzip.open(path, "rb") as f:
        lines = (line.rstrip(b"\n").split(b"\t") for line in f)
        for key, rows in groupby(lines, key=lambda row: row[0]):
            run = key.decode()
            if run == "#":
                continue
            require(run in HORIZONS and run not in panels)
            panels[run] = analyze(dict(prior.products(rows)), run)
    return {"daily_sha256": digest, "panels": panels}


def depth(rows, n, span):
    values = {
        name: Counter()
        for name in ("totals", "pairs", "suffix", "max_suffix", "turns", "max_turns")
    }
    for totals, pairs, peak, peak_max, turn, turn_max, count in rows:
        require(1 <= peak <= totals <= pairs <= span + 1 and peak <= peak_max <= totals)
        require(0 <= turn < peak and turn <= turn_max < peak_max and count > 0)
        for key, samples in zip(
            values,
            (totals - 1, pairs - 1, peak - 1, peak_max - 1, turn, turn_max),
            strict=True,
        ):
            values[key][samples] += count
    summaries = {}
    for key, dist in values.items():
        require(sum(dist.values()) == n)
        summary = {
            "records": sum(k * v for k, v in dist.items()),
            "max": max(dist, default=0),
            "over_eight": sum(v for k, v in dist.items() if k > 8),
        }
        upto = 0
        for length, freq in sorted(dist.items()):
            upto += freq
            for percentile in (50, 95, 99):
                if upto * 100 >= n * percentile:
                    summary.setdefault("p" + str(percentile), length)
        summaries[key] = summary
    return summaries


def rates(actor, n, span, stride):
    states = Counter(actor["states"])
    require(sum(states.values()) == n * (span // stride))
    misses = Counter(dict.fromkeys(METHODS, 0))
    for word, count in states.items():
        require(type(count) is int and count > 0)
        if word in ("entry", "inactive", "continuing"):
            continue
        require(len(word) == len(METHODS) and set(word) <= {"0", "1"})
        for name, hit in zip(METHODS, word, strict=True):
            misses[name] += count * int(hit == "0")
    require(not misses["suffix"] and not misses["unlimited_turns"])
    for fam in ("total", "pair", "peak", "turn"):
        require(misses[fam + "2"] <= misses[fam + "1"])
        if fam != "pair":
            require(misses[fam + "8"] <= misses[fam + "2"])
    aggregate = Counter()
    for starts, covered, repeated, freq in actor["paths"]:
        require(0 <= repeated <= covered <= starts <= span and freq > 0)
        aggregate["tracks"] += freq
        aggregate["started"] += freq * starts
        aggregate["open_at_visit"] += freq * covered
        aggregate["merged"] += freq * repeated
        aggregate["expired"] += freq * (starts - covered)
        aggregate["tracks_started"] += freq * bool(starts)
        aggregate["tracks_open"] += freq * bool(covered)
        aggregate["tracks_merged"] += freq * bool(repeated)
    require(aggregate["tracks"] == n)
    require(aggregate["open_at_visit"] == states["entry"] + aggregate["merged"])
    require(
        aggregate["open_at_visit"] + states["inactive"] + states["continuing"]
        == sum(states.values())
    )
    require(aggregate["merged"] == sum(actor["patterns"].values()))
    for k in ("sellers", "products"):
        unique, maximum, total = actor[k]
        require(
            total == aggregate["merged"]
            and 0 <= unique <= total
            and 0 <= maximum <= total
        )
    return {
        **aggregate,
        "visits": sum(states.values()),
        "still_active": states["continuing"],
        "inactive": states["inactive"],
        "latest_only": states["entry"],
        "missed_by_history": misses,
    }


def review(raw, run, previous):
    require(raw["series"] == previous["paper"]["sizes"]["series"])
    require(raw["valid"] == previous["paper"]["sizes"]["valid"])
    periods = raw["periods"]
    expected = {str(k): v for k, v in HORIZONS[run].items()} | {
        "weeks": (7,),
        "restart": (7,),
    }
    require(set(expected) == set(periods))
    summary = {}
    for key, steps in expected.items():
        period = periods[key]
        audit = Counter(period["audit"])
        span = 7 if key == "weeks" else 21 if key == "restart" else int(key)
        n = audit["complete"]
        require(sum(audit.values()) == raw["series"] * (3 if key == "weeks" else 1))
        require(0 < period["sellers"] <= n and 0 < period["products"] <= n)
        if key == "weeks":
            require(
                sum(raw["partial"].values())
                == audit["inside_calendar"] + audit["inside_offer"]
            )
        require(set(map(int, period["schedules"])) == set(steps))
        schedules = {}
        totals = {}
        for stride in steps:
            entry = period["schedules"][str(stride)]
            possible = Counter(entry["possible"])
            limits = Counter(entry["limits"])
            require(
                0
                <= possible["same_components"]
                <= possible["same_amount"]
                <= possible["any"]
                <= possible["visits"]
                == n * (span // stride)
            )
            require(
                set(limits) <= set(METHODS)
                and not limits["suffix"]
                and not limits["unlimited_turns"]
            )
            require(all(0 <= v <= possible["any"] for v in limits.values()))
            require(set(map(int, entry["budgets"])) == set(BUDGETS))
            budgets = {}
            for cut in BUDGETS:
                metrics = rates(entry["budgets"][str(cut)], n, span, stride)
                require(metrics["merged"] <= possible["any"])
                require(
                    all(v <= limits[m] for m, v in metrics["missed_by_history"].items())
                )
                require(
                    metrics["started"] == totals.setdefault(cut, metrics["started"])
                )
                if stride == 1:
                    require(metrics["expired"] == metrics["merged"] == 0)
                budgets[str(cut)] = metrics
            schedules[str(stride)] = budgets
        summary[key] = {
            "depth": depth(period["depth"], n, span),
            "schedules": schedules,
        }
    main = summary["21"]["schedules"]["7"]["5"]
    check = {
        k: main[k]
        for k in (
            "tracks",
            "started",
            "open_at_visit",
            "latest_only",
            "merged",
            "still_active",
        )
    }
    check["missed_two"] = main["missed_by_history"]["total2"]
    require(Counter(raw["direct"]) == Counter(check))
    return summary


def package(data):
    previous = patrol.verified()
    require(set(data["panels"]) == set(previous["panels"]))
    require(data["daily_sha256"] == prior.verify()["source"]["daily_sha256"])
    return {
        "credit": patrol.CREDIT,
        "plan_sha256": patrol.digest(PLAN),
        "reference_sha256": patrol.PIN,
        "source": data,
        "results": {
            run: review(raw, run, previous["panels"][run])
            for run, raw in data["panels"].items()
        },
    }


def verify():
    require(patrol.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(prior.canonical(package(doc["source"])) == OUT.read_bytes())
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=patrol.CACHE)
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(prior.canonical(package(source(args.replay))) == prior.canonical(doc))
    for key, report in doc["results"].items():
        print(key, report["21"]["schedules"]["7"]["5"])

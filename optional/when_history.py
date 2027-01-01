"""Budgeted first-date recovery. Local pinned archives in, anonymous counts out."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from optional import since_history as base
from optional.aisle_history import BASE, canonical
from tools.sale_times import require, unique

OUT = base.OUT.with_name("when-history.json")
N = 14
DAYS = range(1, N + 1)
LIMIT = (1 << N) - 1
KEYS = base.prior.STORES
PIN = "c837821e15790443cb2efa1ae8bb3b94d859081111e83c3988f6b85d52392d6e"
THRESHOLDS = (1, 5, 10, 20)


def news(catalog):
    pairs = []
    for i in range(1, 28):
        known = down = 0
        for series in catalog.values():
            if series[i - 1]:
                known += 1
                down += int(bool(series[i]) and series[i] * 100 <= series[i - 1] * 95)
        pairs.append([known, down])
    return pairs


def announcements(pairs):
    return {
        p: sum(
            1 << day
            for day, (known, drop) in enumerate(pairs, start=1)
            if known and 100 * drop >= known * p
        )
        for p in THRESHOLDS
    }


class Request(NamedTuple):
    offset: int
    weekday: int
    goal: int
    seen: int
    other: int
    segment: int = 0


def requests(catalog, profiles, visits, anchor):
    agents = base.register(catalog, profiles)
    profiles.clear()
    for user, entries in agents.items():
        watches = []
        for item, r in entries:
            prices = catalog[item]
            ceiling = prices[r] * 95 // 100
            goal = sum(
                1 << (day - 1)
                for day in DAYS
                if prices[r + day] and prices[r + day] <= ceiling
            )
            *_, seen, other = base.checks(r, user, item, visits)
            watches.append(
                Request(
                    r + 1,
                    (anchor.weekday() + r) % 7,
                    goal,
                    seen >> (r + 1),
                    other >> (r + 1),
                )
            )
        yield watches


def load(root, key):
    rel, digest, *_ = base.prior.source.SOURCES[key]
    path = root / Path(rel).name
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == digest)
    windows = base.prior.source.starts(key)
    index = {
        (first + timedelta(days=t)).isoformat(): (i, t)
        for i, first in enumerate(windows)
        for t in range(28)
    }
    panels = [(defaultdict(lambda: [None] * 28), {}, {}) for _ in windows]
    with gzip.open(path, "rt", encoding="utf8", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == base.prior.pool.HEADER.split(","))
        for ts, action, sku, _, _, _, amount, owner, _ in rows:
            if action not in ("view", "purchase") or ts[:10] not in index:
                continue
            idx, t = index[ts[:10]]
            catalog, profiles, visits = panels[idx]
            u, k = int(owner), int(sku)
            if t < 14:
                profiles[u, k] = profiles.get((u, k), 0) | (
                    1 << (t + 14 * (action == "purchase"))
                )
            if action == "view":
                value = base.prior.cents(amount)
                series = catalog[k]
                series[t] = value if series[t] in (None, value) else 0
                pos = (u << 5) | t
                visits[pos] = k if visits.get(pos, k) == k else -1
    cohorts = []
    facts = []
    for (catalog, profiles, visits), first in zip(panels, windows, strict=True):
        cohorts.extend(
            [
                [w._replace(segment=len(facts)) for w in watches]
                for watches in requests(catalog, profiles, visits, first)
            ]
        )
        facts.append(news(catalog))
        catalog.clear()
        visits.clear()
    return cohorts, facts


def day(d):
    return (1 << (d - 1)) if 1 <= d <= N else 0


def first_k(mask, k):
    out = 0
    for _ in range(k):
        bit = base.first(mask)
        out |= bit
        mask -= bit
    return out


def extra(seen, d):
    if not 1 <= d <= N:
        return seen
    # An overdue check is spent at the close of the first non-browsing day.
    available = (LIMIT ^ (day(d) - 1)) & ~seen
    return seen | base.first(available)


def score(goal, wake):
    hit = base.first(goal & wake)
    live = wake if not hit else wake & (hit * 2 - 1)
    if not hit:
        return ("miss" if goal else "absent"), live
    first = base.first(goal)
    if hit == first:
        return "first", live
    # Require uninterrupted eligibility from first day through detection.
    if goal & (hit - first) == hit - first:
        return "same", live
    return "later", live


def histogram(groups):
    out = [[[0] * 14, [0] * 14] for _ in range(7)]
    for watches in groups:
        for w in watches:
            if not w.goal:
                continue
            d = base.first(w.goal)
            plain, added = out[w.weekday]
            plain[d.bit_length() - 1] += 1
            for i in DAYS:
                added[i - 1] += int(bool(extra(w.seen, i) & d))
    return out


def aggregate(hist):
    return [
        [sum(x) for x in zip(*rows, strict=True)] for rows in zip(*hist, strict=True)
    ]


def order(counts):
    return sorted(DAYS, key=lambda d: (-counts[d - 1], d))


def train(hist):
    def rule(pair):
        return {"priority": order(pair[0])[:4], "extra": order(pair[1])[0]}

    return {"all": rule(aggregate(hist)), "weekday": [rule(pair) for pair in hist]}


def schedules(w, rules):
    yield "daily", LIMIT
    yield "seen", w.seen
    yield "other", w.other
    for d in DAYS:
        yield f"plus-{d}", extra(w.seen, d)
    learnt = (("all", rules["all"]), ("weekday", rules["weekday"][w.weekday]))
    for name, rule in learnt:
        yield f"plus-{name}", extra(w.seen, rule["extra"])
        yield f"other-{name}", extra(w.other, rule["extra"])
    for k in (1, 4):
        yield f"budget{k}-seen", first_k(w.seen, k)
        yield f"budget{k}-early", (1 << k) - 1
        yield f"budget{k}-left", sum(day(i * N // k + 1) for i in range(k))
        yield f"budget{k}-right", sum(day((i + 1) * N // k) for i in range(k))
        for name, rule in learnt:
            yield f"budget{k}-{name}", sum(day(x) for x in rule["priority"][:k])
    for err in (-1, 0, 1):
        d = base.first(w.goal).bit_length() + err if w.goal else 0
        yield f"cue{err:+}", day(d)
        yield f"plus-cue{err:+}", extra(w.seen, d)


def counter():
    return {
        key: 0
        for key in (
            "first",
            "same",
            "later",
            "miss",
            "absent",
            "checks",
            "days",
            "background",
        )
    }


def signal_plans(w, facts):
    for p, mask in facts.items():
        for lag in (0, 1):
            receipt = base.first(((mask << lag) >> w.offset) & LIMIT)
            d = receipt.bit_length()
            yield f"notice{p}-{lag}", receipt, receipt
            yield f"plus-notice{p}-{lag}", extra(w.seen, d), receipt


def study(groups, rules, hist, facts):
    signals = [announcements(pairs) for pairs in facts]
    rows = defaultdict(counter)
    for watches in groups:
        active = defaultdict(int)
        read = defaultdict(int)
        sent = defaultdict(int)
        for w in watches:
            for name, wake, receipt in (
                *((k, m, None) for k, m in schedules(w, rules)),
                *signal_plans(w, signals[w.segment]),
            ):
                label, live = score(w.goal, wake)
                rec = rows[name]
                rec[label] += 1
                rec["checks"] += live.bit_count()
                rec["background"] += (live & ~w.seen).bit_count()
                active[name] |= live << w.offset
                if receipt is not None:
                    end = base.first(receipt | (w.goal & wake))
                    period = LIMIT if not end else end * 2 - 1
                    read[name] |= period << w.offset
                    sent[name] |= (receipt & period) << w.offset
        for name, mask in active.items():
            rows[name]["days"] += mask.bit_count()
            if name in read:
                rows[name]["pollDays"] = (
                    rows[name].get("pollDays", 0) + read[name].bit_count()
                )
                rows[name]["pushDays"] = (
                    rows[name].get("pushDays", 0) + sent[name].bit_count()
                )
    days = aggregate(hist)[0]
    return {
        "market": facts,
        "owners": len(groups),
        "registrations": sum(map(len, groups)),
        "dates": days,
        "cases": dict(rows),
    }


def calendar(groups):
    # Post hoc common absolute day, no user-specific registration offset.
    out = []
    for t in range(2, 28):
        checks = hits = plus = plus_checks = 0
        for watches in groups:
            for w in watches:
                d = t - w.offset + 1
                opportunity = base.first(w.goal)
                slot = day(d)
                checks += bool(slot)
                hits += bool(slot & opportunity)
                wake = extra(w.seen, d)
                plus += bool(wake & opportunity)
                plus_checks += score(w.goal, wake)[1].bit_count()
        out.append([t + 2, checks, hits, plus_checks, plus])
    return out


def replay(root):
    samples = {}
    for key in KEYS:
        print("processing", key, flush=True)
        groups, facts = load(root, key)
        hist = histogram(groups)
        if key == "oct":
            training = hist
            rules = train(training)
        samples[key] = study(groups, rules, hist, facts)
        if key == "nov":
            samples[key]["calendar"] = calendar(groups)
        print(samples[key]["cases"]["plus-weekday"], flush=True)
    return {"base": BASE, "october": training, "rules": rules, "samples": samples}


def verify(result):
    prior = base.OUT.read_bytes()
    require(hashlib.sha256(prior).hexdigest() == result["base"] == BASE)
    ref = json.loads(prior, object_pairs_hook=unique)["samples"]
    samples = result["samples"]
    require(set(samples) == set(KEYS))
    training = result["october"]
    require(
        len(training) == 7
        and all(
            len(group) == 2
            and all(
                len(row) == N and all(type(v) is int and v >= 0 for v in row)
                for row in group
            )
            for group in training
        )
    )
    rules = train(training)
    require(rules == result["rules"])
    require(samples["oct"]["dates"] == aggregate(training)[0])
    require(
        [samples["oct"]["cases"][f"plus-{i}"]["first"] for i in DAYS]
        == aggregate(training)[1]
    )
    empty = Request(2, 0, 0, 0, 0)
    names = {name for name, _ in schedules(empty, rules)}
    notices = {k for k, *_ in signal_plans(empty, announcements([]))}
    for key, sample in samples.items():
        count = sample["registrations"]
        dates = sample["dates"]
        require(len(dates) == N and all(type(v) is int and v >= 0 for v in dates))
        require(len(sample["market"]) == len(base.prior.source.starts(key)))
        for pairs in sample["market"]:
            require(
                len(pairs) == 27
                and all(type(a) is type(b) is int and 0 <= b <= a for a, b in pairs)
            )
        total = sum(dates)
        cases = sample["cases"]
        require(set(cases) == names | notices)
        for name, rec in cases.items():
            checks = rec["checks"]
            require(all(type(v) is int and v >= 0 for v in rec.values()))
            require(sum(rec[c] for c in ("first", "same", "later", "miss")) == total)
            require(total + rec["absent"] == count)
            require(total - rec["miss"] <= checks <= N * count)
            require(rec["days"] <= checks and rec["background"] <= checks)
            require(
                set(rec)
                == set(counter())
                | ({"pollDays", "pushDays"} if name in notices else set())
            )
            if name in notices:
                require(rec["pushDays"] <= rec["pollDays"] <= N * count)
            if name.startswith("plus-"):
                normal = cases["seen"]
                require(
                    rec["first"] >= normal["first"] and rec["miss"] <= normal["miss"]
                )
                require(rec["first"] + rec["same"] >= normal["first"] + normal["same"])
                require(
                    checks <= normal["checks"] + rec["background"]
                    and rec["background"] <= count
                )
            if name.startswith("budget"):
                k = int(name[6])
                require(checks <= k * count)
                if name.endswith(("-left", "-right", "-early", "-all")):
                    require(rec["first"] <= sum(sorted(dates, reverse=True)[:k]))
            if name.startswith(("notice", "cue")):
                require(checks <= count)
        require(cases["plus-all"] == cases[f"plus-{rules['all']['extra']}"])
        require(cases["cue+0"]["first"] == cases["plus-cue+0"]["first"] == total)
        require(cases["cue+0"]["checks"] == total)
        require(cases["cue-1"]["first"] == cases["cue+1"]["first"] == 0)
        require(cases["budget1-right"]["first"] == dates[-1])
        for d in (1, 4):
            require(cases[f"budget{d}-early"]["first"] == sum(dates[:d]))
        for mode in ("seen", "daily", "other"):
            row = ref[key][mode]
            basecase = row["outcomes"]
            cur = cases[mode]
            require(count == basecase["watches"] and total == basecase["eligibleDaily"])
            require(sample["owners"] == basecase["users"])
            require(cur["checks"] == basecase["direct"])
            require(cur["days"] == row["costs"]["all"]["deliveries"])
            require(
                cur["first"] == basecase.get("eligible", 0) - basecase.get("delayed", 0)
            )
            require(cur["miss"] == basecase["missedDaily"])
    rows = samples["nov"]["calendar"]
    require([r[0] for r in rows] == list(range(4, 30)))
    require(sum(r[1] for r in rows) == N * samples["nov"]["registrations"])
    require(sum(r[2] for r in rows) == sum(samples["nov"]["dates"]))
    require(all(0 <= r[2] <= r[1] and 0 <= r[4] <= r[3] for r in rows))
    return result


def check():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw, object_pairs_hook=unique))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    args = cli.parse_args()
    saved = check()
    if args.archives:
        require(canonical(verify(replay(args.archives))) == OUT.read_bytes())
    for key in KEYS:
        sample = saved["samples"][key]
        cases = sample["cases"]
        print(
            key,
            sum(sample["dates"]),
            cases["seen"]["first"],
            cases["plus-weekday"]["first"],
            max(cases[f"plus-{i}"]["first"] for i in DAYS),
            cases["plus-notice5-0"]["first"],
        )


if __name__ == "__main__":
    main()

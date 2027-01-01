"""Count two-plus-one assignments in continuing and newly observed promotions."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from . import lantern_history as source
from . import lantern_return_history as r

OUT = r.OUT.with_name("lantern-blend-history.json")
PLAN = r.PLAN.with_name("lantern-blend-history-plan.ko.md")
PIN = "43778341df77762a8809629d07ca32fa47b20ae560c8754507f9a54d1337f5eb"
UNITS = ("offer_id", "branch_offer", "day_offer")
MASKS = ("large", "entered", "expanded", "replaced", "lost_pair", "single_prior")
DAY = timedelta(days=1)


class State(NamedTuple):
    members: dict
    focus: dict
    clean: set
    expires: set
    uniform: int


class Event(NamedTuple):
    scope: str
    clean: int
    prior: int
    prior_focus: int
    size: int
    common: int
    future: int
    future_focus: int
    left: int
    triple: int
    expires: int


def sources():
    return {
        p.name: r.w.digest(p)
        for p in (PLAN, r.OUT, *(Path(m.__file__) for m in (r, r.b, r.b.e, source)))
    }


def pairs(n):
    return n * (n - 1)


def quantity(item, offer):
    a, b = item.get("minqty"), offer.get("minqty")
    if source.numeric(a) == 3 and b in (*source.MISSING, None):
        return "item"
    if source.numeric(b) == 3 and a in (*source.MISSING, None):
        return "offer"
    return None


def prepare(day, batch):
    _, members, bodies = batch
    seen, multiple = set(), set()
    focus = {}
    uniform = 0
    for pid, codes in members.items():
        multiple.update(seen & codes)
        seen.update(codes)
        if not 2 <= len(codes) <= 100:
            continue
        body = bodies[pid]
        _, items, same = r.b.own(body)
        require(items.keys() == codes)
        if same:
            uniform += 1
            item = json.loads(next(iter(items.values()))[0], object_pairs_hook=unique)
            where = quantity(item, body[2])
            if where:
                focus[pid] = where
    clean = {pid for pid in focus if not members[pid] & multiple}
    expires = {pid for pid in focus if bodies[pid][1] <= str(day + DAY)}
    return State(members, focus, clean, expires, uniform)


def event(old, now, after, pid):
    codes = now.members[pid]
    prev = old.members.get(pid, set())
    future = after.members.get(pid, set()) if after else set()
    return Event(
        now.focus[pid],
        int(pid in now.clean),
        len(prev),
        int(pid in old.focus),
        len(codes),
        len(prev & codes),
        len(future) if after else -1,
        int(after is not None and pid in after.focus),
        len(codes & future),
        len(prev & codes & future),
        int(pid in now.expires),
    )


def mask(e):
    return sum(
        1 << i
        for i, value in enumerate(
            (
                e.size >= 11,
                e.prior == 0,
                e.prior > 0 and e.common < e.size,
                e.prior == e.size > e.common,
                e.future > 0 and e.left < e.size,
                e.prior == 1,
            )
        )
        if value
    )


def replay(seller, files):
    chosen = {}
    for v in r.w.h.VERSIONS:
        name = f"{seller}-{v}.csv"
        require(r.w.digest(r.w.h.FOLDER / name) == files[name]["sha256"])
        chosen[files[name]["day"]] = name
    days = {}
    distinct = {key: defaultdict(int) for key in UNITS}
    for stamp, name in sorted(chosen.items()):
        day, data = r.b.e.snapshot(r.w.h.FOLDER / name, files[name])
        require(str(day) == stamp)
        days[day] = {k: prepare(day, b) for k, b in data.items()}
        del data
    observations = {}
    for day, states in sorted(days.items()):
        earlier = days.get(day - DAY, {})
        next_day = days.get(day + DAY, {})
        events = Counter()
        windows = []
        for branch in earlier.keys() & states.keys():
            now = states[branch]
            windows.append(
                [
                    len(now.members),
                    sum(map(len, now.members.values())),
                    now.uniform,
                    len(now.focus),
                ]
            )
            for pid in now.focus:
                e = event(earlier[branch], now, next_day.get(branch), pid)
                events[e] += 1
                bits = mask(e)
                for group, key in zip(
                    UNITS, (pid, (branch, pid), (day, pid)), strict=True
                ):
                    distinct[group][key] |= bits
        if windows:
            observations[str(day)] = {
                "windows": sorted(windows),
                "events": [[*e, k] for e, k in sorted(events.items())],
            }
    return {
        "days": observations,
        "groups": {
            unit: [[m, n] for m, n in sorted(Counter(values.values()).items())]
            for unit, values in distinct.items()
        },
    }


def collect():
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    return {s: replay(s, manifest[s]["files"]) for s in r.w.h.SELLERS}


def measures(e):
    n, a, b = e.size, e.prior, e.common
    total, fresh = pairs(n), pairs(n) - pairs(b)
    counts = {
        "events": 1,
        "items": n,
        "pairs": total,
        "added": n - b,
        "lost": a - b,
        "new_pairs": fresh,
        "lost_pairs": pairs(a) - pairs(b),
        "large": int(n >= 11),
        "switch": int(n == a > b),
        "changed": int(a > 0 and (n > b or a > b)),
        "joined": int(n > b),
        "removed": int(a > b),
        "at_least_two_new": int(n - b >= 2),
        "entered": int(not a),
        "one_to_many": int(a == 1),
        "crossed": int(a == 1 and b == 1),
        "left_only": int(b == n < a),
        "both": int(n > b and a > b),
        "over_one_hundred": int(a > 100),
    }
    if e.future < 0:
        return counts
    missing = not e.future
    common = pairs(e.left)
    still_fresh = common - pairs(e.triple)
    counts.update(
        followed=1,
        observed_pairs=total,
        observed_new=fresh,
        vanished=int(missing),
        ended=int(missing and e.expires),
        missing_pairs=total if missing else 0,
        lost_next=int(not missing and e.left < n),
        dropped_items=n - e.left if not missing else 0,
        dropped_pairs=total - common if not missing else 0,
        outside_next=common if not e.future_focus else 0,
        still_in_sample=common if e.future_focus else 0,
        fresh_missing=fresh if missing else 0,
        fresh_dropped=fresh - still_fresh if not missing else 0,
        fresh_outside=still_fresh if not e.future_focus else 0,
        fresh_inside=still_fresh if e.future_focus else 0,
    )
    return counts


def summarize(series):
    counts = defaultdict(Counter)
    distribution = Counter()
    distinct = defaultdict(Counter)
    for seller in series:
        for unit, groups in seller["groups"].items():
            for bits, n in groups:
                distinct[unit]["total"] += n
                for i, name in enumerate(MASKS):
                    distinct[unit][name] += n * int(bool(bits & (1 << i)))
        for block in seller["days"].values():
            for raw in block["events"]:
                e, num = Event(*raw[:-1]), raw[-1]
                distribution[e.size] += num
                labels = [
                    "all",
                    e.scope,
                    "large" if e.size >= 11 else "small",
                    "absent"
                    if not e.prior
                    else "single"
                    if e.prior == 1
                    else "multiple",
                ]
                if e.clean:
                    labels.append("clean")
                if e.prior:
                    labels.append("existing")
                if e.prior_focus:
                    labels.append("continuing")
                if e.prior and e.common < e.size:
                    labels.append("expansion")
                if not e.prior_focus and e.prior >= 2:
                    labels.append("other_prior")
                amounts = {k: v * num for k, v in measures(e).items()}
                for label in labels:
                    counts[label].update(amounts)
    return {
        "counts": {k: dict(v) for k, v in counts.items()},
        "sizes": [[s, n] for s, n in sorted(distribution.items())],
        "distinct": {k: dict(v) for k, v in distinct.items()},
        "caps": [
            [
                cap,
                sum(min(s, cap) * k for s, k in distribution.items()),
                sum(pairs(min(s, cap)) * k for s, k in distribution.items()),
            ]
            for cap in range(2, 101)
        ],
    }


def build(sellers):
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "fields": [*Event._fields, "count"],
        "bits": list(MASKS),
        "window": ["active_notices", "active_links", "uniform_2_to_100", "focus"],
        "sellers": sellers,
        "summary": {
            **{s: summarize([v]) for s, v in sellers.items()},
            "combined": summarize(sellers.values()),
        },
    }


def validate(raw):
    where, *values = raw
    require(where in ("item", "offer") and all(type(x) is int for x in values))
    e, k = Event(*raw[:-1]), raw[-1]
    require(k > 0 and 2 <= e.size <= 100)
    require(
        all(v in (0, 1) for v in (e.clean, e.prior_focus, e.future_focus, e.expires))
    )
    require(
        0 <= e.common <= min(e.size, e.prior)
        and (not e.prior_focus or 2 <= e.prior <= 100)
    )
    require(e.future >= -1 and (not e.future_focus or 2 <= e.future <= 100))
    require(0 <= e.left <= min(e.size, max(0, e.future)))
    require(max(0, e.common + e.left - e.size) <= e.triple <= min(e.common, e.left))
    return e, k


def check(data):
    ref = r.load()
    sellers = data["sellers"]
    require(sellers.keys() == ref["sellers"].keys())
    for name, seller in sellers.items():
        prior = ref["sellers"][name]["1"]["windows"]
        require(
            set(seller) == {"days", "groups"} and set(seller["groups"]) == set(UNITS)
        )
        require(set(seller["days"]) == {day for day, x in prior.items() if x["rows"]})
        flags = Counter()
        for day, block in seller["days"].items():
            require(set(block) == {"windows", "events"})
            rows = block["windows"]
            expected = sorted(
                [v[r.FIELDS.index(k)] for k in ("active_notices", "active_links")]
                for v in prior[day]["rows"]
            )
            require(rows == sorted(rows) and [w[:2] for w in rows] == expected)
            for a, b, c, d in rows:
                require(
                    all(type(x) is int for x in (a, b, c, d)) and b >= a >= c >= d >= 0
                )
            events = block["events"]
            require(
                events == sorted(events)
                and len({tuple(x[:-1]) for x in events}) == len(events)
            )
            n = 0
            for row in events:
                e, k = validate(row)
                flags[mask(e)] += k
                n += k
            require(n == sum(w[3] for w in rows))
        bounds = {}
        for unit, groups in seller["groups"].items():
            require(groups == sorted(groups) and len(dict(groups)) == len(groups))
            for bits, k in groups:
                require(
                    type(bits) is type(k) is int
                    and k > 0
                    and 0 <= bits < 2 ** len(MASKS)
                )
            bounds[unit] = dict(groups)
        for bit in (0, *(1 << i for i in range(len(MASKS)))):

            def total(table, bit=bit):
                return sum(n for m, n in table.items() if not bit or m & bit)

            unique_ids, branches, dates = (total(bounds[u]) for u in UNITS)
            require(
                unique_ids <= min(branches, dates)
                and max(branches, dates) <= total(flags)
            )
    require(data == build(sellers))
    return data


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(build(collect())) == data)
    for seller, summary in data["summary"].items():
        v = summary["counts"]["all"]
        print(
            seller,
            "events",
            v["events"],
            "items",
            v["items"],
            "ordered pairs",
            v["pairs"],
            "11+ products",
            v["large"],
        )


if __name__ == "__main__":
    main()

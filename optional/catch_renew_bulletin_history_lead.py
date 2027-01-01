"""Replay the next public timestamp, including unrelated products, from enrollment."""

from bisect import bisect_right
from collections import Counter, defaultdict
from hashlib import sha256

from .catch_renew_bulletin_history_replay import cohort_rows
from .catch_renew_watchlist_history import WEEK, need, prior, source

PLAN = prior.PLAN.with_name("catch-renew-bulletin-history-lead-plan.ko.md")
PLAN_PIN = "b695fbed0e8c94e2836ae225fe6d19a9807d0a4ae959ee61e978af6b9c5850ac"
OUT = prior.OUT.with_name("catch-renew-bulletin-history-lead.json")
PIN = "694a4481e836ad00b8a9185d616cb43a5c32977e33c01aa37be11e9b85aa628f"
SETTINGS = (
    (60, 0, 1),
    (300, 0, 1),
    (300, 30, 1),
    (300, 60, 1),
    (300, 300, 1),
    (300, 300, 10),
    (300, 300, 30),
    (900, 0, 1),
    (900, 300, 1),
    (900, 900, 1),
    (900, 900, 10),
    (900, 900, 30),
)


def forecast(ts, target, entered, period, lead, spread, cache):
    """Jump over intervals where no forecast could yet advance the next check.

    All modeled GETs occur 350ms past an integer second. The count includes
    the first read, and the first read at or after the target even if too late.
    A caller must remove the last read when it falls outside the window.
    """
    if lead == 0:
        n = (target - entered + period - 1) // period
        return entered + n * period, 1 + n
    offset = entered % spread
    horizon = min(period, lead)
    t = entered
    calls = 1
    trail = []
    while t < target:
        # ts includes all drops from this catalog, even without any associated user.
        upcoming = ts[bisect_right(ts, t)]
        delta = upcoming - t
        if delta > horizon:
            n = (delta - horizon + period - 1) // period
            t += n * period
            calls += n
            continue
        t = min(t + period, upcoming + offset)
        calls += 1
        if t < target:
            key = t, offset
            if key in cache:
                t, more = cache[key]
                calls += more
                break
            trail.append((key, calls))
    for key, before in trail:
        cache[key] = (t, calls - before)
    return t, calls


def simulate(name, data):
    placement = {k: rank // 1000 for k, (rank, _) in data.launch.items()}
    starts = defaultdict(set)
    for r in data.rows:
        starts[placement[r.sku]].add(r.start)
    schedule = {k: sorted(v) for k, v in starts.items()}
    find = source.cohort(name)
    groups = sorted({find(d) for d in range(WEEK, data.end, 86400)})
    audit = {g: Counter() for g in groups}
    keys = list(cohort_rows(data, find, audit))
    results = {}
    for period, lead, spread in SETTINGS:
        outcomes = {g: Counter() for g in groups}
        hits = Counter()
        previous = None
        for group, i, entered in keys:
            item = data.rows[i]
            shop = placement[item.sku]
            if previous != i:
                cache = {}
                previous = i
            when, n = forecast(
                schedule[shop], item.start, entered, period, lead, spread, cache
            )
            until = min(item.start + 60, item.end, entered + WEEK, data.end)
            valid = when < until
            bucket = outcomes[group]
            bucket["polls"] += n - int(not valid)
            if valid:
                bucket["hits"] += 1
                bucket["after"] += int(when < item.last)
                bucket["first5"] += int(when - item.start < 5)
                hits[shop, when] += 1
        results[f"{period}/{lead}/{spread}"] = {
            "groups": outcomes,
            "peak": max(hits.values(), default=0),
        }
    return results


def package(records, baseline):
    return {
        "plan": PLAN_PIN,
        "baseline": baseline,
        "markets": {k: simulate(k, v) for k, v in records.items()},
    }


def verify(data, base, pin):
    need(data["plan"] == PLAN_PIN and data["baseline"] == pin)
    need(data["markets"].keys() == base["markets"].keys())
    for name, tables in data["markets"].items():
        cohorts = base["markets"][name]["cohorts"]
        need(set(tables) == {f"{p}/{h}/{s}" for p, h, s in SETTINGS})
        for k, rec in tables.items():
            need(rec["groups"].keys() == cohorts.keys())
            total = 0
            for g, row in rec["groups"].items():
                need(row.keys() <= {"hits", "first5", "after", "polls"})
                need(all(type(v) is int and v >= 0 for v in row.values()))
                c = Counter(row)
                count = cohorts[g].get("enrolled", 0)
                need(c["after"] <= c["hits"] <= count <= c["polls"])
                need(c["first5"] <= c["hits"])
                if k in ("300/300/1", "900/900/1"):
                    need(c["first5"] == count)
                total += c["hits"]
            need(0 <= rec["peak"] <= total)
        need(tables["300/300/1"]["peak"] == tables["900/900/1"]["peak"])


def check(base, pin):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    data = prior.load(OUT, PIN)
    verify(data, base, pin)
    return data

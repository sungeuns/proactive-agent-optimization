"""Assess fixed agent clocks and capacity using aggregate-only event-time joins."""

from bisect import bisect_left, bisect_right, insort
from collections import Counter, defaultdict
from dataclasses import dataclass

from .catch_renew_watchlist_history import DAY, WEEK, need, source

PERIODS = (60, 300, 900, 3600)
WIDTHS = (100, 300, 1000, 0)
CAPS = (100, 300)


@dataclass(frozen=True)
class Policy:
    period: int = 300
    absolute: bool = False
    publish: int = 0
    late: int = 0
    ttl: int = DAY
    outages: bool = False
    resume: bool = False
    missed: bool = False


def policies():
    normal = {str(p): Policy(p) for p in PERIODS}
    return normal | {
        "clock": Policy(absolute=True),
        "post30": Policy(publish=30),
        "post300": Policy(publish=300),
        "sleep2": Policy(late=2),
        "miss": Policy(missed=True),
        "offline": Policy(outages=True),
        "resume": Policy(outages=True, resume=True),
        "short60": Policy(ttl=60),
        "short300": Policy(ttl=300),
        "s60clock": Policy(ttl=60, absolute=True),
        "s60p60": Policy(60, ttl=60),
        "s60post30": Policy(60, publish=30, ttl=60),
        "s60miss": Policy(60, ttl=60, missed=True),
        "s60offline": Policy(60, ttl=60, outages=True),
        "s60resume": Policy(60, ttl=60, outages=True, resume=True),
        "s300post30": Policy(publish=30, ttl=300),
        "s300miss": Policy(ttl=300, missed=True),
        "s300offline": Policy(ttl=300, outages=True),
        "s300resume": Policy(ttl=300, outages=True, resume=True),
        "s300p60": Policy(60, ttl=300),
    }


def wake(entered, start, rule):
    """Read strictly after publication. Schedules run independently of drops."""
    phase = 0 if rule.absolute else entered
    ready = start + rule.publish
    p = rule.period
    due = ready + p - (ready - phase) % p + rule.late * p
    if rule.missed:
        # A shared irregular service interruption calendar with 4 lost minutes per 20.
        while (due // 60) % 20 in (0, 3, 11, 12):
            due += p
    if rule.outages:
        # First 13 minutes of every 4 hours offline. The clock stays anchored on resumption.
        into = due % (4 * 3600)
        if into < 780:
            gap = 780 - into
            due += gap if rule.resume else ((gap + p - 1) // p) * p
    return due


def cohort_rows(data, cohort, audit):
    """Separate impossible enrollments. IDs and clocks retained in RAM only."""
    starts = defaultdict(list)
    ends = defaultdict(list)
    for row in data.rows:
        starts[row.sku].append(row.start)
        ends[row.sku].append(row.end)
    for i, row in enumerate(data.rows):
        if not row.hits:
            continue
        group = cohort(row.start)
        dst = audit[group]
        dst["crossingDrops"] += 1
        need(len(data.starts[row.start, row.sku]) == row.hits)
        for entered, certain in data.starts[row.start, row.sku]:
            dst["crossings"] += 1
            j = bisect_right(starts[row.sku], entered) - 1
            if not certain:
                dst["ambiguous"] += 1
            elif j >= 0 and ends[row.sku][j] > entered:
                dst["alreadyActive"] += 1
            else:
                need(data.launch[row.sku][1] <= entered < row.start < entered + WEEK)
                dst["enrolled"] += 1
                yield group, i, entered


def clocks(data, keys, groups):
    base = {}
    series = {}
    for k, rule in policies().items():
        grid = {g: Counter() for g in groups}
        q = []
        lag = Counter()
        for group, i, entered in keys:
            row = data.rows[i]
            t = wake(entered, row.start, rule)
            dst = grid[group]
            gap = t - row.start
            need(gap > 0)
            if t >= data.end:
                dst["unobserved"] += 1
            elif t >= entered + WEEK:
                dst["expired"] += 1
            elif t >= row.end:
                dst["changed"] += 1
            elif gap >= rule.ttl:
                dst["closed"] += 1
            else:
                dst["available"] += 1
                dst["confirmed"] += int(t <= row.last)
                dst["by60"] += int(gap <= 60)
                dst["by300"] += int(gap <= 300)
                lag[gap] += 1
                if k in ("60", "300", "900", "3600"):
                    q.append((t, i, entered + WEEK))
        series[k] = {"groups": grid, "p50": quantile(lag, 50), "p95": quantile(lag, 95)}
        if k in ("60", "300", "900", "3600"):
            base[k] = sorted(q)
    return series, base


def quantile(counter, n):
    target = counter.total() * n
    sofar = 0
    for t, v in sorted(counter.items()):
        sofar += v
        if sofar * 100 >= target:
            return t
    return None


def changes(data, width):
    """A hypothetical set of separate catalogs, filled in first-observation order."""
    placement = {
        sku: (rank // width if width else 0) for sku, (rank, _) in data.launch.items()
    }
    turns = [(t, 0, placement[sku], sku) for sku, (_, t) in data.launch.items()]
    for i, row in enumerate(data.rows):
        shop = placement[row.sku]
        turns.extend([(row.start, 2, shop, i), (row.end, 1, shop, i)])
    return placement, sorted(turns)


class Shelf:
    def __init__(self, rows):
        self.rows = rows
        self.count = Counter()
        self.active = defaultdict(list)

    def apply(self, move):
        _, kind, shop, i = move
        if kind == 0:
            self.count[shop] += 1
            return
        row = self.rows[i]
        entry = (-row.start, row.sku)
        if kind == 2:
            insort(self.active[shop], entry)
        else:
            self.active[shop].remove(entry)

    def rank(self, shop, row):
        order = self.active[shop]
        key = (-row.start, row.sku)
        j = bisect_left(order, key)
        need(order[j] == key)
        return j + 1


def ranking(data, cohort, groups, q, placement, turns):
    current = Shelf(data.rows)
    it = iter(turns)
    move = next(it, None)
    out = {g: {str(k): Counter() for k in CAPS} for g in groups}
    for due, i, until in q:
        while move and move[0] <= due:
            current.apply(move)
            move = next(it, None)
        row = data.rows[i]
        shop = placement[row.sku]
        rank = current.rank(shop, row)
        grid = out[cohort(row.start)]
        n = len(current.active[shop])
        for cap in CAPS:
            dst = grid[str(cap)]
            dst["first"] += int(rank <= cap)
            dst["overflow"] += int(n > cap)
            dst["coveredByFallback"] += int(
                rank > cap and due + 1 < min(data.end, row.end, until)
            )
            dst["fallbackLost"] += int(
                n > cap and due + 1 >= min(data.end, row.end, until)
            )
    return out


def fleets(data, turns):
    """300 hypothetical agents in each launched store, one check per 300 seconds."""
    current = Shelf(data.rows)
    since = defaultdict(int)
    sets = {str(k): Counter() for k in CAPS}

    def span(shop, stop):
        start = max(since[shop], WEEK)
        until = min(stop, data.end)
        since[shop] = stop
        if start >= until or current.count[shop] == 0:
            return
        active = len(current.active[shop])
        products = current.count[shop]
        need(active <= products)
        grid = 300 * ((until - 1) // 300 - (start - 1) // 300)
        seconds = until - start
        for cap in CAPS:
            dst = sets[str(cap)]
            dst["peakActive"] = max(dst["peakActive"], active)
            dst["checks"] += seconds
            dst["catalogRows"] += seconds * products
            dst["bulletinRows"] += seconds * min(cap, active)
            dst["overflowChecks"] += seconds * int(active > cap)
            dst["extraRows"] += seconds * products * int(active > cap)
            dst["syncChecks"] += grid
            dst["syncCatalogRows"] += grid * products
            dst["syncBulletinRows"] += grid * min(cap, active)
            dst["syncOverflow"] += grid * int(active > cap)
            dst["syncExtraRows"] += grid * products * int(active > cap)

    for move in turns:
        span(move[2], move[0])
        current.apply(move)
    for shop in current.count:
        span(shop, data.end)
    return sets


def simulate(name, data):
    cohort = source.cohort(name)
    groups = sorted({cohort(t) for t in range(WEEK, data.end, DAY)})
    audit = {g: Counter() for g in groups}
    keys = list(cohort_rows(data, cohort, audit))
    series, base = clocks(data, keys, groups)
    boards = {}
    for width in WIDTHS:
        placement, turns = changes(data, width)
        boards[str(width)] = {
            "catalogs": len(set(placement.values())),
            "loads": fleets(data, turns),
            "ranks": {
                p: ranking(data, cohort, groups, q, placement, turns)
                for p, q in base.items()
            },
        }
    return {
        "inputs": data.audit,
        "cohorts": audit,
        "products": len(data.launch),
        "clocks": series,
        "boards": boards,
    }

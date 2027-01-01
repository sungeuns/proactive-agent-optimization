"""Count public subscription changes on Spot price clocks, with no delivery inference."""

import argparse
import hashlib
import re
from array import array
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_catch_finish as gate
from tools.lantern_latch_pulse_gap_window_overlap_run import decode

from . import surprise_history as spot
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-signal-history.json"
PLAN = ROOT / "research/catch-signal-history-plan.ko.md"
PLAN_SHA = "e92d5e66529aaad33bbe52899ffdbba748c7ec82eb1fbb799bd2198fe587c2b7"
PIN = "179b04d39a8c81f4ba2ccaab43096c5374b9843d1e4b034ffada7c2fb66d0ff2"
PRIMARY = "edfce2e8da08b33e42ce902d97b2885397c1b3f907620347539b5a1a207a3581"
PRIMARY_COLLECTOR = "cfe9c215d5b99655f40c81bd6850fad8cb39583f6fc365a939deb814eda5dd9e"
MONTHS = {
    "2024-03": (31, "d2de097404c76e995edb414c331af84e09726b66a1e40a3cd7f449eea8a542c9"),
    **spot.MONTHS,
    "2024-07": (31, "acdc655ffa115b65a67903e6c2d6a681cd2139caaeb4311db842eb63dc4f6580"),
    "2024-08": (31, "75c90b06779b49bb8ff515fcf64593ec3326f4de758b493d083997ae9efe8a67"),
    "2024-09": (30, "817939ceafee2fc507c4e2448a7373d3619aaf6850d9ca451d4e477671620974"),
    "2025-11": (30, "cabf4ea4e866f950edadbfbfe8f676782ee5c4b3ef2e454ba9690da7ae9859dd"),
}
SIZES = (1, 10, 100, 1000, 2000)
SCOPES = (*map(str, SIZES), "cohort", "catalog")
# Added after observing the primary 100 and 1,000 series. No changes to membership.
EXTRA = (200, 250, 300, 375, 400, 500, 600, 750)
ALL_SCOPES = (*SCOPES, *map(str, EXTRA))
HOUR = 3600
DAY = 24 * HOUR
DELAYS = (0, 500, 1200)
ARMS = ("event", "poll", "pulse_after_loss", "echo_after_loss")
HIST = ("hours", "changes", "repair_overlap", "candidates", "fresh")
PRIOR = ("unaged_seed", "outside_day", "expired", "short", "fresh")
SPAN = ("under_5s", "5s_to_1m", "1m_to_15m", "15m_to_1h", "at_least_1h")


def sources():
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    exact([gate.AGE, gate.RESERVE, gate.WINDOW], [10800, 3630, 5000])
    return {
        "plan": PLAN_SHA,
        "collector": digest(code.replace(marker, b'PIN = ""')),
        "reader": digest(Path(spot.__file__).read_bytes()),
        "credit": "Eric Pauley, AWS Spot Price History, CC BY 4.0. Filtered, grouped and replayed on hypothetical signal clocks.",
        "source": "https://zenodo.org/records/18249626",
        "archive": "https://github.com/ExpSecLab/aws-spot-price-history/tree/99042f7b01c979f36cc5cbbb07ed522952693cdd/prices/2024",
        "sha256": {key: pair[1] for key, pair in MONTHS.items()},
        "signal_delays_ms": list(DELAYS),
        "arms": list(ARMS),
        "histogram_columns": list(HIST),
        "hourly_rows_after_seed": 167,
        "exploratory_sizes": list(EXTRA),
        "primary_sha256": PRIMARY,
    }


class Candidate(NamedTuple):
    t: int
    status: str
    budget: int
    price_seconds: int
    low_seconds: int
    censored: bool


class Product(NamedTuple):
    edits: array
    entries: list


def trajectory(quotes):
    """Use raw own-quote age even when the price itself did not change."""
    previous, price = 0, quotes[0]
    day = 0
    cap = price * 99 // 100
    changes, amounts = array("I"), []
    pending = []
    for t, value in sorted(quotes.items())[1:]:
        current = t // DAY
        if current != day:
            day = current
            cap = (value if not t % DAY else price) * 99 // 100
        if price != value:
            if t % DAY and price > cap >= value:
                pending.append((len(changes), previous, cap))
            changes.append(t)
            amounts.append(value)
        previous, price = t, value

    entries = []
    for i, high, cap in pending:
        t = changes[i]
        end = (t // DAY + 1) * DAY
        changed = min(end, changes[i + 1]) if i + 1 < len(changes) else end
        j = i + 1
        while j < len(changes) and changes[j] < end and amounts[j] <= cap:
            j += 1
        left = min(end, changes[j]) if j < len(changes) else end
        budget = (
            min(gate.WINDOW, (changed - t) * 1000, (high + gate.AGE - t) * 1000)
            - gate.RESERVE
        )
        if high == 0:
            state = "unaged_seed"
        elif high // DAY != t // DAY:
            state = "outside_day"
        elif high + gate.AGE <= t:
            state = "expired"
        elif budget <= 0:
            state = "short"
        else:
            state = "fresh"
        entries.append(
            Candidate(
                t,
                state,
                budget if state == "fresh" else 0,
                changed - t,
                left - t,
                left == end,
            )
        )
    return Product(changes, entries)


def load_month(month):
    from compression import zstd

    days, sha = MONTHS[month]
    path = spot.ARCHIVE / (month + ".tsv.zst")
    with path.open("rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == sha)
    records = defaultdict(dict)
    conflicts = set()
    selected = duplicate = 0
    with zstd.open(path, "rb") as f:
        for rows, line in enumerate(f, 1):
            if (
                not line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                or b"\tLinux/UNIX\t" not in line
            ):
                continue
            if line.rstrip().endswith(b"Z"):
                line = line.rstrip()[:-1] + b"+00:00"
            key, t, price = spot.point(line, month)
            if not re.fullmatch(r"(apne2|euc1|use1)-az[0-9]+", key[0]):
                continue
            selected += 1
            values = records[key]
            if t in values:
                if values[t] != price:
                    conflicts.add(key)
                else:
                    duplicate += 1
            values[t] = price
    products = {
        key: trajectory(seq)
        for key, seq in records.items()
        if key not in conflicts and 0 in seq
    }
    return {
        "days": days,
        "rows": rows,
        "selected": selected,
        "duplicate_rows": duplicate,
        "products": len(records),
        "missing_seed": len(records) - len(products) - len(conflicts),
        "conflicts": len(conflicts),
        "usable": len(products),
        "observations": sum(len(records[key]) for key in products),
    }, products


def bucket(seconds):
    return SPAN[sum(seconds >= k for k in (5, 60, 900, 3600))]


def waits(t):
    ms = t * 1000
    pulse = min((2500 - ms) % 5000, (30000 - ms) % 60000)
    return (0, (-ms) % 300, pulse, min(pulse, 200))


def opportunities(items):
    age, price, below, steps = Counter(), Counter(), Counter(), Counter()
    phases = Counter()
    right_censored = 0
    hits = {arm: [0] * len(DELAYS) for arm in ARMS}
    for item in items:
        for c in item.entries:
            age[c.status] += 1
            price[bucket(c.price_seconds)] += 1
            below[bucket(c.low_seconds)] += 1
            right_censored += int(c.censored)
            if c.budget:
                phases[(c.t % 60, c.budget)] += 1
                delays = waits(c.t)
                steps[delays[2]] += 1
                for arm, delay in zip(ARMS, delays, strict=True):
                    for j, lag in enumerate(DELAYS):
                        hits[arm][j] += int(delay + lag < c.budget)
    return {
        "age": {k: age[k] for k in PRIOR},
        "price_seconds": {k: price[k] for k in SPAN},
        "low_seconds": {k: below[k] for k in SPAN},
        "censored": right_censored,
        "fallback_ms": [list(p) for p in sorted(steps.items())],
        "fresh_second_budget_count": [
            [t, b, n] for (t, b), n in sorted(phases.items())
        ],
        "hits": hits,
    }


def grouped(items, size, hours):
    """Accumulate only populated hours. Empty subscription hours stay in the denominator."""
    hist = Counter()
    channels = Counter()
    edits = 0
    for lo in range(0, len(items), size):
        block = items[lo : lo + size]
        need(len(block) == size)
        times = set()
        candidates = Counter()
        fresh = Counter()
        for item in block:
            edits += len(item.edits)
            times.update(item.edits)
            for c in item.entries:
                candidates[c.t // HOUR] += 1
                if c.budget:
                    fresh[c.t // HOUR] += 1
        channels[len(times)] += 1
        counts = Counter()
        overlap = Counter()
        for t in times:
            hour = t // HOUR
            counts[hour] += 1
            if t % HOUR == 0 or t % 60 == 30:
                overlap[hour] += 1
        hist[(0, 0, 0, 0)] += hours - len(counts)
        for hour, n in counts.items():
            hist[(n, overlap[hour], candidates[hour], fresh[hour])] += 1
    return {
        "size": size,
        "edits": edits,
        "channel_months": [list(p) for p in sorted(channels.items())],
        "hourly": [[v, *k] for k, v in sorted(hist.items()) if v],
    }


def quantile(hist, p):
    cutoff = (sum(hist.values()) * p + 99) // 100
    for value, count in sorted(hist.items()):
        cutoff -= count
        if cutoff <= 0:
            return value
    raise ValueError


def summary(groups):
    dist = Counter()
    m = Counter(
        hours=0,
        overlap=0,
        additional_files=0,
        goods=0,
        edits=0,
        above_24=0,
        above_59=0,
        above_59_merged=0,
        above_167=0,
        above_1139=0,
        above_1139_merged=0,
        candidates=0,
        fresh=0,
        candidates_above_24=0,
        candidates_above_59=0,
        candidates_above_167=0,
        fresh_above_24=0,
        fresh_above_59=0,
        fresh_above_167=0,
    )
    for g in groups:
        m["edits"] += g["edits"]
        m["additional_files"] += sum(
            max(0, (c - 1) // 167) * n for c, n in g["channel_months"]
        )
        for n, c, overlap, k, fresh in g["hourly"]:
            dist[c] += n
            m["hours"] += n
            m["goods"] += n * g["size"]
            m["overlap"] += n * overlap
            m["candidates"] += n * k
            m["fresh"] += n * fresh
            for bound in (24, 59, 167, 1139):
                if c > bound:
                    m[f"above_{bound}"] += n
                    if bound != 1139:
                        m[f"candidates_above_{bound}"] += n * k
                        m[f"fresh_above_{bound}"] += n * fresh
                if bound in (59, 1139) and c - overlap > bound:
                    m[f"above_{bound}_merged"] += n
    h = m["hours"]
    c = sum(value * weight for value, weight in dist.items())
    m.update(
        changes=c,
        quiet=dist[0],
        exactly_24=dist[24],
        p50=quantile(dist, 50),
        p95=quantile(dist, 95),
        p99=quantile(dist, 99),
        peak=max(dist),
        cold_posts=12000 * h,
        poll_gets=12000 * h,
        poll_posts=h + c,
        stream_posts=61 * h + c,
        merged_posts=61 * h + c - m["overlap"],
        event_hints=721 * h + c,
        echo_hints=721 * h + 2 * c,
    )
    return dict(m)


def panel(meta, catalog, cohort):
    items = [catalog[key] for key in cohort]
    all_items = list(catalog.values())
    hours = meta["days"] * 24
    groups = {str(n): grouped(items, n, hours) for n in SIZES + EXTRA}
    groups["cohort"] = grouped(items, len(items), hours)
    groups["catalog"] = grouped(all_items, len(all_items), hours)
    return {
        "input": meta,
        "cohort": opportunities(items),
        "catalog": opportunities(all_items),
        "groups": groups,
    }


def measure():
    inputs = {}
    common = None
    for month in sorted(MONTHS):
        pair = load_month(month)
        inputs[month] = pair
        common = set(pair[1]) if common is None else common.intersection(pair[1])
        print(month, pair[0], flush=True)
    count = len(common) // max(SIZES) * max(SIZES)
    need(count >= max(SIZES))
    cohort = sorted(common, key=lambda k: (digest("\t".join(k).encode("ascii")), k))[
        :count
    ]
    months = {k: panel(*v, cohort) for k, v in inputs.items()}
    return {
        "sources": sources(),
        "common": len(common),
        "size": len(cohort),
        "cohort_sha256": digest(canonical(cohort)),
        "months": months,
        "total": {
            s: summary([m["groups"][s] for m in months.values()]) for s in ALL_SCOPES
        },
    }


def verify_opportunities(table):
    n = sum(table["age"].values())
    fresh = table["age"]["fresh"]
    exact(sorted(table["age"]), sorted(PRIOR))
    need(0 <= table["censored"] <= n)
    for name in ("price_seconds", "low_seconds"):
        exact(sorted(table[name]), sorted(SPAN))
        exact(sum(table[name].values()), n)
    for i in range(len(SPAN)):
        need(
            sum(table["price_seconds"][k] - table["low_seconds"][k] for k in SPAN[:i])
            >= 0
        )
    steps = table["fallback_ms"]
    exact(sum(v for t, v in steps), fresh)
    # Independently scan each schedule from the beginning of a UTC minute.
    # The 30s repair can shorten a pulse wait to 1s or 2s.
    expected_delays = Counter()
    checks = {arm: [0] * len(DELAYS) for arm in ARMS}
    for second, budget, count in table["fresh_second_budget_count"]:
        need(type(second) is type(budget) is type(count) is int)
        need(0 <= second < 60 and budget in (370, 1370) and count > 0)
        ms = second * 1000
        poll = next(t for t in range(0, 60300, 300) if t >= ms)
        pulse = next(t for t in range(2500, 65000, 5000) if t >= ms)
        repair = 30000 if ms <= 30000 else 90000
        fallback = min(pulse, repair)
        expected_delays[fallback - ms] += count
        for key, arrival in zip(
            ARMS, (ms, poll, fallback, min(fallback, ms + 200)), strict=True
        ):
            for index, delay in enumerate(DELAYS):
                checks[key][index] += count * int(arrival + delay < ms + budget)
    exact(steps, [list(p) for p in sorted(expected_delays.items())])
    exact(table["hits"], checks)
    hits = table["hits"]
    exact(sorted(hits), sorted(ARMS))
    for scores in hits.values():
        need(
            len(scores) == len(DELAYS)
            and 0 <= scores[2] <= scores[1] <= scores[0] <= fresh
        )
    for p, q, r, s in zip(*(hits[k] for k in ARMS), strict=True):
        need(p >= q and p >= s >= r)
    exact(hits["event"][0], fresh)
    return n, fresh


def verify_group(g, size, hours, n, candidates):
    exact(g["size"], size)
    need(n % size == 0)
    counts = g["channel_months"]
    exact(sum(v for k, v in counts), n // size)
    need(
        all(
            type(k) is type(v) is int and 0 <= k <= hours * HOUR and v > 0
            for k, v in counts
        )
    )
    rows = g["hourly"]
    need(all(all(type(i) is int for i in row) for row in rows))
    need(
        all(
            h > 0
            and 0 <= c <= HOUR
            and 0 <= z <= min(c, 61)
            and 0 <= f <= k <= c * size
            for h, c, z, k, f in rows
        )
    )
    exact(sum(row[0] for row in rows), (n // size) * hours)
    exact([sum(row[0] * row[i] for row in rows) for i in (3, 4)], list(candidates))
    exact(sum(row[0] * row[1] for row in rows), sum(k * v for k, v in counts))
    s = summary([g])
    need(s["changes"] <= s["edits"] <= s["changes"] * size)
    need(
        s["above_59_merged"]
        <= s["above_59"]
        <= s["above_24"]
        <= s["hours"] - s["quiet"]
    )
    need(s["above_1139_merged"] <= s["above_1139"] <= s["above_167"] <= s["above_59"])
    return s


def primary_digest(doc):
    """Remove exploratory columns and compare against the original replay."""
    source = doc["sources"].copy()
    del source["exploratory_sizes"], source["primary_sha256"]
    source["collector"] = PRIMARY_COLLECTOR
    months = {
        k: v | {"groups": {s: v["groups"][s] for s in SCOPES}}
        for k, v in doc["months"].items()
    }
    summary_rows = {s: doc["total"][s] for s in SCOPES}
    return digest(
        canonical(doc | {"sources": source, "months": months, "total": summary_rows})
    )


def verify(doc):
    exact(doc["sources"], sources())
    exact(primary_digest(doc), PRIMARY)
    exact(sorted(doc["months"]), sorted(MONTHS))
    size = doc["size"]
    exact(size, doc["common"] // max(SIZES) * max(SIZES))
    need(size >= max(SIZES) and re.fullmatch(r"[0-9a-f]{64}", doc["cohort_sha256"]))
    for month, row in doc["months"].items():
        stats = row["input"]
        exact(stats["days"], MONTHS[month][0])
        exact(
            stats["products"],
            stats["usable"] + stats["missing_seed"] + stats["conflicts"],
        )
        need(
            stats["rows"]
            >= stats["selected"]
            >= stats["observations"]
            >= stats["usable"]
            >= doc["common"]
        )
        exact(sorted(row["groups"]), sorted(ALL_SCOPES))
        opportunities = {s: verify_opportunities(row[s]) for s in ("catalog", "cohort")}
        results = {}
        for key in ALL_SCOPES:
            kind = "catalog" if key == "catalog" else "cohort"
            n = stats["usable"] if key == "catalog" else size
            width = int(key) if key.isdigit() else n
            results[key] = verify_group(
                row["groups"][key], width, 24 * stats["days"], n, opportunities[kind]
            )
        need(results["catalog"]["edits"] <= stats["observations"] - stats["usable"])
        need(results["cohort"]["changes"] <= results["catalog"]["changes"])
        need(results["cohort"]["edits"] <= results["catalog"]["edits"])
        for a in set(ALL_SCOPES) - {"catalog"}:
            exact(results[a]["edits"], results["cohort"]["edits"])
            for b in set(ALL_SCOPES) - {"catalog", a}:
                if row["groups"][b]["size"] % row["groups"][a]["size"] == 0:
                    need(results[a]["changes"] >= results[b]["changes"])
    exact(
        doc["total"],
        {
            s: summary([m["groups"][s] for m in doc["months"].values()])
            for s in ALL_SCOPES
        },
    )
    return doc


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = decode(raw)
    exact(raw == canonical(doc), True)
    return verify(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(verify(measure()), doc)
    for key in ALL_SCOPES:
        row = doc["total"][key]
        print(
            key,
            {
                field: row[field]
                for field in (
                    "hours",
                    "changes",
                    "above_24",
                    "above_59",
                    "above_167",
                    "stream_posts",
                )
            },
        )

"""Catalog-wide checks on private threshold signals and non-resetting timers."""

import argparse
import hashlib
import json
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_trigger as trigger

rhythm, source, field, base = (
    trigger.rhythm,
    trigger.source,
    trigger.field,
    trigger.base,
)
MAIN, EXTRA, YEARS = trigger.MAIN, trigger.EXTRA, trigger.YEARS
WEEK, DAY = trigger.WEEK, trigger.DAY
STEM = field.STEM + "-coalesce"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "51439e4f1fe4a7023f9d866a8ab8ba47d8db23c2d3c954964d3fc14d57ba4743"
PIN = "f707bc33e0ff4ce898254ec03c3fb8a87dc2090919f19eff63b25653d438307f"
CREDIT = trigger.CREDIT | {
    "changes": "French diesel replay of non-resetting catalog check timers and weekly caps. Simulated opportunities and payloads only, no actual alerts or transport costs."
}
MINUTES = (0, 10, 60)
CHANNELS = {v: k for k, v in trigger.MODES.items() if v[0] in (0, 600, 3600)}
POLICIES = tuple((hold, capped) for hold in MINUTES for capped in (False, True))
COUNTS = (*trigger.COUNTS, "hourly_requests", "hourly_within3h")
TRAFFIC = ("sent", "received", "irrelevant", "received_irrelevant", "late_signals")
FIELDS = ("found", "within3h", "both_within3h", "requests")


def key(hold, capped):
    return f"{hold}-{'capped' if capped else 'open'}"


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "channels": {
            name: {
                "traffic": dict.fromkeys(TRAFFIC, 0),
                "policies": {
                    key(*p): dict.fromkeys(FIELDS, 0) | {"hist": {}} for p in POLICIES
                },
            }
            for name in CHANNELS.values()
        },
    }


def deliver(traffic, signals, week, delay, outage):
    """Sorted arrivals before close. Delay uses seconds, not intentional wait."""
    arrivals = []
    for issued, valid in signals:
        traffic["sent"] += 1
        traffic["irrelevant"] += not valid
        at = issued + delay
        if outage and (7 * week + at // DAY) % 5 == 2:
            continue
        traffic["received"] += 1
        traffic["received_irrelevant"] += not valid
        if at >= WEEK:
            traffic["late_signals"] += 1
        elif valid:
            arrivals.append(at)
    return arrivals


def schedule(arrivals, hold=0, capped=True):
    """One timer per catalog. Arrivals on the expiry tick share the same read."""
    deadline = -1
    checks = []
    for at in arrivals:
        if at <= deadline:
            continue
        deadline = at + 60 * hold
        if deadline >= WEEK:
            break
        checks.append(deadline)
        if capped and len(checks) == 14:
            break
    return (*checks, WEEK)


def seen(episodes, checks):
    """Stable positions identify episodes within one group-week, including ties."""
    found = 0
    timely = set()
    for i, (start, end, *_) in enumerate(episodes):
        t = checks[bisect_left(checks, start)]
        if t < end:
            found += 1
            if t - start <= 10800:
                timely.add(i)
    return found, timely


def score_week(panel, week, signals, episodes):
    c = panel["counts"]
    c["weeks"] += 1
    c["episodes"] += len(episodes)
    close = sum(end > WEEK for _, end, *_ in episodes)
    c["close"] += close
    c["ended"] += len(episodes) - close
    _, hourly = seen(episodes, trigger.HOURLY)
    c["hourly_requests"] += len(trigger.HOURLY)
    c["hourly_within3h"] += len(hourly)
    for (delay, lost), name in CHANNELS.items():
        channel = panel["channels"][name]
        arrivals = deliver(channel["traffic"], signals, week, delay, lost)
        for hold, capped in POLICIES:
            row = channel["policies"][key(hold, capped)]
            checks = schedule(arrivals, hold, capped)
            n = len(checks)
            row["requests"] += n
            row["hist"][str(n)] = row["hist"].get(str(n), 0) + 1
            found, timely = seen(episodes, checks)
            row["found"] += found
            row["within3h"] += len(timely)
            row["both_within3h"] += len(timely & hourly)


def batch(panel, stations):
    require(1 <= len(stations) <= 20)
    panel["counts"]["stations"] += len(stations)
    panel["counts"]["catalogs"] += 1
    caps = [prices[0] - 20 for _, prices in stations]
    for week in range(4, 24):
        (_, crossings), episodes = rhythm.observations(stations, week)
        signals = [
            trigger.receive(raw, caps) for raw in trigger.messages(stations, week)
        ]
        require([t for t, valid in signals if valid] == sorted(crossings))
        score_week(panel, week, signals, episodes)


def panel(year):
    support = dict.fromkeys(field.SUPPORT, 0)
    result = blank()
    group = []
    for times, raw in field.histories(year, YEARS[year], support):
        prices = (
            rhythm.holdout.normalize(raw)
            if year in ("2018", "2019", "2020", "2021")
            else raw
        )
        group.append((times, prices))
        if len(group) == 20:
            batch(result, group)
            group = []
    if group:
        batch(result, group)
    require(result["counts"]["stations"] == support["selected"])
    return result


def p95(hist):
    """Nearest-rank 95th percentile, weighted by observed group-week counts."""
    total = sum(hist.values())
    cumulative = 0
    for n in sorted(hist):
        cumulative += hist[n]
        if 100 * cumulative >= 95 * total:
            return n
    raise ValueError("An observed catalog-week is required")


def totals(doc, delay=0, hold=0, outage=False, capped=True, selected=MAIN):
    """Minutes for both delays. MAIN and EXTRA are disjoint sets of years."""
    name = CHANNELS[delay * 60, outage]
    panels = [doc["panels"][year] for year in selected]
    channels = [p["channels"][name] for p in panels]
    rows = [ch["policies"][key(hold, capped)] for ch in channels]
    counts = {k: sum(p["counts"][k] for p in panels) for k in COUNTS}
    counts.update({k: sum(ch["traffic"][k] for ch in channels) for k in TRAFFIC})
    counts.update({k: sum(row[k] for row in rows) for k in FIELDS})
    hist = {}
    for row in rows:
        for n, v in row["hist"].items():
            hist[int(n)] = hist.get(int(n), 0) + v
    c = counts
    c["peak"] = max(hist)
    c["p95"] = p95(hist)
    c["missed"] = c["episodes"] - c["found"]
    c["late"] = c["found"] - c["within3h"]
    c["late_or_missed"] = c["missed"] + c["late"]
    c["hourly_missed"] = c["episodes"] - c["hourly_within3h"]
    c["hourly_only"] = c["hourly_within3h"] - c["both_within3h"]
    c["policy_only"] = c["within3h"] - c["both_within3h"]
    c["lost"] = c["sent"] - c["received"]
    for k in ("sent", "received"):
        c[k + "_bytes"] = 16 * c[k]
    tenfold = 10 * c["requests"] <= c["hourly_requests"]
    c["meets_target"] = tenfold and 100 * c["within3h"] >= 95 * c["hourly_within3h"]
    c["paired_target"] = (
        tenfold and 100 * c["both_within3h"] >= 95 * c["hourly_within3h"]
    )
    return c


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA)
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == trigger.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    previous = trigger.read()
    for year, p in doc["panels"].items():
        require(
            set(p) == {"counts", "channels"}
            and p["channels"].keys() == set(CHANNELS.values())
        )
        c = p["counts"]
        base.counts(c, COUNTS)
        ref = previous["panels"][year]
        for k, v in ref["counts"].items():
            require(c[k] == v)
        hourly = ref["arms"]["hourly"]
        require(
            c["hourly_requests"] == hourly["requests"]
            and c["hourly_within3h"] == hourly["within3h"] == hourly["found"]
        )
        for name, ch in p["channels"].items():
            require(set(ch) == {"traffic", "policies"})
            traffic = ch["traffic"]
            base.counts(traffic, TRAFFIC)
            require(all(traffic[k] == ref["arms"][name][k] for k in TRAFFIC))
            policies = ch["policies"]
            require(set(policies) == {key(*pair) for pair in POLICIES})
            for hold, capped in POLICIES:
                row = policies[key(hold, capped)]
                require(set(row) == {*FIELDS, "hist"})
                base.counts({k: row[k] for k in FIELDS}, FIELDS)
                hist = row["hist"]
                require(
                    type(hist) is dict
                    and all(
                        str(int(n)) == n
                        and int(n) > 0
                        and type(freq) is int
                        and freq > 0
                        for n, freq in hist.items()
                    )
                )
                require(sum(hist.values()) == c["weeks"])
                require(
                    sum(int(n) * freq for n, freq in hist.items())
                    == row["requests"]
                    <= c["weeks"] + traffic["received"] - traffic["received_irrelevant"]
                )
                require(c["close"] <= row["found"] <= c["episodes"])
                require(
                    row["both_within3h"] <= min(row["within3h"], c["hourly_within3h"])
                )
                require(row["within3h"] <= row["found"])
                require(
                    row["within3h"] + c["hourly_within3h"] - row["both_within3h"]
                    <= c["episodes"]
                )
                if capped:
                    free = policies[key(hold, False)]
                    require(all(row[k] <= free[k] for k in FIELDS))
                    expected = {}
                    for n, freq in free["hist"].items():
                        v = str(min(15, int(n)))
                        expected[v] = expected.get(v, 0) + freq
                    require(hist == expected)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": trigger.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for years in (MAIN, EXTRA):
        print(totals(data, selected=years))

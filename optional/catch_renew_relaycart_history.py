"""How many final checks can share a public quote after a witnessed price drop?"""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict, deque
from datetime import date, timedelta
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from . import board_history as board

source = board.source
OUT = source.REPORT.parent / "measured/catch-renew-relaycart-history.json"
PIN = "adb3650df6e8171fe404cdffdebab462719b123ecd07def521497ca6fc74fe95"
FILES = {
    "cosmetics": {m + ".csv.gz": digest for m, digest in board.MONTHS.items()},
    "electronics": {"electronics-events.csv.gz": source.SOURCES["electronics"][1]},
}
START = {"cosmetics": "2019-10-01", "electronics": "2020-09-25"}
STOP = {"cosmetics": "2020-02-29", "electronics": "2021-02-28"}
KINDS = ("cart", "repeat", "view")
RATE = (1, 10, 25, 50, 100)
BUCKETS = ("one", "twoToNine", "tenTo99", "hundredPlus")
FIELDS = (
    "watchers",
    "events",
    "zones",
    "classes",
    "skewZones",
    "skewClasses",
    "fiveWindows",
    "private10",
    "private50",
    "mixed",
    "merchant10",
    "merchant50",
    "largeOnly",
    "peakWatchers",
    "peakClass",
    "peakDay",
    "peakMonth",
    "soloClasses",
    "tenClasses",
    "hundredClasses",
    "usersInHundredClasses",
    "sameAtClose",
)
TIME = (
    "observedDays",
    "previousKnown",
    "comparable",
    "drops",
    "same",
    "higher",
    "lower",
    "unknown",
    "conflicts",
)
FLOW = ("interest", "alreadyActive", "alreadySent", "aboveTarget", "watchers")
MONTHLY = ("watchers", "events", "zones", "classes")
EV = {"view": 0, "cart": 1, "remove_from_cart": 2, "purchase": 3}
price = lru_cache(maxsize=100000)(source.cents)


def need(condition):
    if not condition:
        raise ValueError("Inconsistent relay quote replay")


def counts(fields):
    return Counter(dict.fromkeys(fields, 0))


def credit():
    return {
        "files": FILES,
        "firstUTC": START,
        "lastUTC": STOP,
        "reader": {
            m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (source, board)
        },
        "source": "REES46 Marketing Platform / Michael Kechinov",
        "website": "https://rees46.com/en/datasets",
        "archives": "https://data.rees46.com/",
        "cosmetics": "https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop",
        "electronics": "https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-electronics-store",
        "use": "Research only. No redistribution of events or identifiers. Shipping, consent, equivalence and timing are simulated.",
    }


def report():
    return {
        "files": {},
        "market": counts(TIME),
        "cohorts": {
            kind: {
                "flow": counts(FLOW),
                "adoption": {
                    str(rate): {
                        "counts": counts(FIELDS),
                        "sizes": {
                            key: counts(("events", "watchers", "zones", "classes"))
                            for key in BUCKETS
                        },
                    }
                    for rate in RATE
                },
            }
            for kind in KINDS
        },
        "months": {},
    }


def rows(folder, store, out):
    last = ""
    for name, digest in FILES[store].items():
        path = folder / name
        with path.open("rb") as f:
            need(hashlib.file_digest(f, "sha256").hexdigest() == digest)
        count = out["files"][name] = counts(EV)
        with gzip.open(path, "rt", encoding="utf8", newline="") as f:
            reader = csv.reader(f)
            need(next(reader) == source.HEADER.split(","))
            for t, event, sku, _, _, _, amount, user, _ in reader:
                need(last <= t and t.endswith(" UTC") and event in EV)
                count[event] += 1
                last = t
                if START[store] <= t[:10] <= STOP[store]:
                    kind = EV[event]
                    yield (
                        t[:10],
                        int(sku),
                        t[11:19],
                        int(user),
                        kind,
                        price(amount) if kind < 2 else 0,
                    )


def changes(events, previous):
    """First two-witness drop and the final run's confirmed price, independently."""
    level = closing = conflicts = 0
    witness = drop = None
    for clock, batch in groupby(
        (row for row in events if row[2] == 0), lambda row: row[0]
    ):
        _, user, _, amount = next(batch)
        if any(v != amount for _, _, _, v in batch):
            amount = 0
            conflicts += 1
        if not amount or amount != level:
            level = amount
            witness = user
            closing = 0
        elif user != witness:
            closing = amount
            if drop is None and previous and amount * 100 <= previous * 95:
                drop = (clock, amount)
    return closing, drop, conflicts


def audience(history, sku):
    # Previous complete UTC days only. Purchase or removal clears stale interest.
    state = {}
    for ordinal, daily in history:
        for _, owner, event, amount in daily.get(sku, ()):
            if event >= 2:
                state.pop(owner, None)
                continue
            row = state.get(owner)
            if row is None:
                row = state[owner] = [0, 0, 0, 0, 0]
            if event == 0:
                row[2] += ordinal != row[0]
                row[0] = ordinal
                row[1] = amount
            else:
                row[3] = ordinal
                row[4] = amount
    return state


@lru_cache(maxsize=250000)
def draw(store, owner):
    seed = hashlib.sha256(f"relaycart-v1|{store}|{owner}".encode()).digest()
    vals = [int.from_bytes(seed[j : j + 4], "big") for j in range(0, 24, 4)]
    skew = vals[3] % 8 if vals[2] % 5 < 4 else 8 + vals[3] % 56
    return vals[0] % 100, vals[1] % 64, skew, vals[4] % 5, vals[5] % 100


def tally(row, group, same, merchant):
    n = len(group)
    if not n:
        return
    zones = set()
    skew = set()
    classes = Counter()
    windows = set()
    personal = {10: set(), 50: set()}
    mixed = set()
    for _, zone, other, window, private in group:
        key = zone // 8
        zones.add(zone)
        skew.add(other)
        classes[key] += 1
        windows.add((key, window))
        for k, shared in personal.items():
            if private >= k:
                shared.add(key)
        if private >= 10:
            mixed.add((key, window))
    m = row["counts"]
    bucket = BUCKETS[0 if n == 1 else 1 if n < 10 else 2 if n < 100 else 3]
    for part in (m, row["sizes"][bucket]):
        part["watchers"] += n
        part["events"] += 1
        part["zones"] += len(zones)
        part["classes"] += len(classes)
    m["skewZones"] += len(skew)
    m["skewClasses"] += len({v // 8 for v in skew})
    m["fiveWindows"] += len(windows)
    for k, shared in personal.items():
        m["private" + str(k)] += len(shared) + sum(u[-1] < k for u in group)
    m["mixed"] += len(mixed) + sum(u[-1] < 10 for u in group)
    for level in (10, 50):
        m["merchant" + str(level)] += len(classes) if merchant < level else n
    m["largeOnly"] += len(classes) if n >= 10 else n
    m["peakWatchers"] = max(n, m["peakWatchers"])
    m["peakClass"] = max(max(classes.values()), m["peakClass"])
    m["sameAtClose"] += n * same
    for v in classes.values():
        m["soloClasses"] += v == 1
        m["tenClasses"] += v >= 10
        m["hundredClasses"] += v >= 100
        m["usersInHundredClasses"] += v if v >= 100 else 0


def review(store, cohorts, seen, sku, day, state, active, offer, same):
    members = {k: [] for k in KINDS}
    tag = hashlib.sha256(f"relaycart-sku-v1|{store}|{sku}".encode()).digest()
    merchant = int.from_bytes(tag[:8], "big") % 100
    for owner, (vd, v, days, cd, c) in state.items():
        for kind, when, anchor in (
            ("view", vd, v),
            ("repeat", vd if days >= 2 else 0, v),
            ("cart", cd, c),
        ):
            if not when:
                continue
            m = cohorts[kind]["flow"]
            m["interest"] += 1
            if owner in active:
                m["alreadyActive"] += 1
            elif seen[kind].get((sku, owner), 0) >= when:
                m["alreadySent"] += 1
            elif offer * 100 > anchor * 95:
                m["aboveTarget"] += 1
            else:
                m["watchers"] += 1
                members[kind].append(draw(store, owner))
                seen[kind][sku, owner] = day
    for kind, all_users in members.items():
        for rate in RATE:
            eligible = (
                all_users if rate == 100 else [u for u in all_users if u[0] < rate]
            )
            tally(cohorts[kind]["adoption"][str(rate)], eligible, same, merchant)


def simulate(store, events, out):
    history = deque(maxlen=14)
    prior = {}
    seen = {k: {} for k in KINDS}
    market = out["market"]
    cohorts = out["cohorts"]
    expected = date.fromisoformat(START[store])
    for day, lines in groupby(events, lambda x: x[0]):
        need(day == expected.isoformat())
        ordinal = expected.toordinal()
        expected += timedelta(days=1)
        daily = defaultdict(list)
        for _, sku, clock, user, kind, amount in lines:
            daily[sku].append((clock, user, kind, amount))
        before = {
            (k, r): dict(a["counts"])
            for k, cohort in cohorts.items()
            for r, a in cohort["adoption"].items()
        }
        count = market["drops"]
        closing = {}
        for sku, visits in daily.items():
            old = prior.get(sku)
            end, drop, conflict = changes(visits, old)
            if end:
                closing[sku] = end
            if len(history) < 14:
                continue
            market["observedDays"] += 1
            market["previousKnown"] += bool(old)
            market["comparable"] += bool(old and end)
            market["conflicts"] += conflict
            if drop:
                clock, offer = drop
                market["drops"] += 1
                market[
                    "unknown"
                    if not end
                    else "same"
                    if end == offer
                    else "higher"
                    if end > offer
                    else "lower"
                ] += 1
                active = {user for t, user, _, _ in visits if t <= clock}
                review(
                    store,
                    cohorts,
                    seen,
                    sku,
                    ordinal,
                    audience(history, sku),
                    active,
                    offer,
                    end == offer,
                )
        prior = closing
        history.append((ordinal, daily))
        if day[:7] not in out["months"]:
            out["months"][day[:7]] = {
                "drops": 0,
                **{k: {str(r): counts(MONTHLY) for r in RATE} for k in KINDS},
            }
        month = out["months"][day[:7]]
        month["drops"] += market["drops"] - count
        for k, cohort in cohorts.items():
            for r, a in cohort["adoption"].items():
                m = a["counts"]
                delta = m["watchers"] - before[k, r]["watchers"]
                m["peakDay"] = max(delta, m["peakDay"])
                for field in MONTHLY:
                    month[k][r][field] += m[field] - before[k, r][field]
                m["peakMonth"] = max(m["peakMonth"], month[k][r]["watchers"])
    need(expected == date.fromisoformat(STOP[store]) + timedelta(days=1))


def measure(folder):
    data = {"source": credit(), "stores": {}}
    for store in FILES:
        result = report()
        simulate(store, rows(folder, store, result), result)
        data["stores"][store] = result
    return data


def integers(row, keys):
    need(set(row) == set(keys) and all(type(v) is int and v >= 0 for v in row.values()))


def check_sizes(row):
    n = row["watchers"]
    e = row["events"]
    c = row["classes"]
    z = row["zones"]
    need(e <= c <= z <= n and z <= e * 64 and c <= e * 8)
    need(not n or e)


def check_policy(row, total):
    need(set(row) == {"sizes", "counts"})
    m = row["counts"]
    integers(m, FIELDS)
    check_sizes(m)
    e, n, c = m["events"], m["watchers"], m["classes"]
    need(e <= total and m["sameAtClose"] <= n)
    need(e <= m["skewClasses"] <= m["skewZones"] <= n)
    need(m["skewClasses"] <= e * 8 and m["skewZones"] <= e * 64)
    need(c <= m["fiveWindows"] <= min(c * 5, n))
    need(c <= m["private10"] <= m["private50"] <= n)
    need(c <= m["merchant50"] <= m["merchant10"] <= n)
    need(c <= m["largeOnly"] <= n)
    need(max(m["private10"], m["fiveWindows"]) <= m["mixed"] <= n)
    need(m["peakClass"] <= m["peakWatchers"] <= m["peakDay"] <= m["peakMonth"] <= n)
    need(n <= e * m["peakWatchers"] and n <= c * m["peakClass"])
    need(m["hundredClasses"] <= m["tenClasses"] <= c - m["soloClasses"])
    need(100 * m["hundredClasses"] <= m["usersInHundredClasses"] <= n)
    need((m["peakClass"] >= 100) == bool(m["hundredClasses"]))
    need(set(row["sizes"]) == set(BUCKETS))
    for key, lo, hi in zip(BUCKETS, (1, 2, 10, 100), (1, 9, 99, n), strict=True):
        part = row["sizes"][key]
        integers(part, MONTHLY)
        check_sizes(part)
        need(part["events"] * lo <= part["watchers"] <= part["events"] * hi)
    for metric in MONTHLY:
        need(sum(part[metric] for part in row["sizes"].values()) == m[metric])
    need(
        sum(
            x["watchers" if key in BUCKETS[:2] else "classes"]
            for key, x in row["sizes"].items()
        )
        == m["largeOnly"]
    )


def validate(data):
    need(set(data) == {"source", "stores"} and data["source"] == credit())
    need(set(data["stores"]) == set(FILES))
    total = 0
    for store, r in data["stores"].items():
        need(set(r) == set(report()) and set(r["files"]) == set(FILES[store]))
        for events in r["files"].values():
            integers(events, EV)
            total += sum(events.values())
        p = r["market"]
        integers(p, TIME)
        need(
            max(p["drops"], p["comparable"]) <= p["previousKnown"] <= p["observedDays"]
        )
        need(sum(p[k] for k in ("unknown", "higher", "same", "lower")) == p["drops"])
        need(set(r["cohorts"]) == set(KINDS))
        days = (
            date.fromisoformat(STOP[store]) - date.fromisoformat(START[store])
        ).days + 1
        need(
            set(r["months"])
            == {
                (date.fromisoformat(START[store]) + timedelta(days=j)).isoformat()[:7]
                for j in range(days)
            }
        )
        months = list(r["months"].values())
        need(sum(m["drops"] for m in months) == p["drops"])
        for m in months:
            need(
                set(m) == {"drops", *KINDS}
                and type(m["drops"]) is int
                and m["drops"] >= 0
            )
            for kind in KINDS:
                need(set(m[kind]) == set(map(str, RATE)))
        for kind, cohort in r["cohorts"].items():
            need(set(cohort) == {"flow", "adoption"})
            f = cohort["flow"]
            integers(f, FLOW)
            need(sum(f.values()) == 2 * f["interest"])
            need(set(cohort["adoption"]) == set(map(str, RATE)))
            previous = counts(FIELDS)
            for rate in map(str, RATE):
                entry = cohort["adoption"][rate]
                check_policy(entry, p["drops"])
                current = entry["counts"]
                for metric in MONTHLY:
                    need(
                        previous[metric]
                        <= current[metric]
                        == sum(m[kind][rate][metric] for m in months)
                    )
                need(
                    current["peakMonth"]
                    == max(m[kind][rate]["watchers"] for m in months)
                )
                for m in months:
                    part = m[kind][rate]
                    integers(part, MONTHLY)
                    check_sizes(part)
                    need(part["events"] <= m["drops"])
                previous = current
            need(f["watchers"] == previous["watchers"])
    need(total == 21577969)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument(
        "--archives",
        type=Path,
        default=source.REPORT.parent.parent / "artifacts/rees46",
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(data == measure(args.archives))
    for store, record in data["stores"].items():
        m = record["cohorts"]["cart"]["adoption"]["10"]["counts"]
        print(
            store,
            record["market"]["drops"],
            "price drops",
            m["watchers"],
            "cart candidates",
            m["classes"],
            "simulated shared checks",
        )


if __name__ == "__main__":
    main()

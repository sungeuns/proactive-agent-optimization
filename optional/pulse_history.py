"""Aggregate change signals against fixed anonymous demand. No identifiers on disk."""

import argparse
import csv
import gzip
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from optional import board_history as board
from optional import pool_interest as pool
from optional import surprise_history as spot
from optional.surprise_bands import SOURCES

REPORT = board.REPORT.with_name("pulse-history.json")
MONTH = "2024-07"
LEVELS = {"store": 0, "hundred": 100, "ten": 10, "item": 1}
ROUTES = ("direct", "store", "hundred", "ten", "item", "gap_only", "full", "values")
SPAN = (300, 900, 3600)
INTRADAY = REPORT.with_name("pulse-history-intraday.json")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent pulse evidence")


LAST = REPORT.with_name("pulse-history-last.json")


def record_latest(day, sku, clock, value):
    old = day.get(sku)
    if old is None or clock > old[0]:
        day[sku] = (clock, value)
    elif clock == old[0] and old[1] != value:
        day[sku] = (clock, 0)


def read_retail(path, month, latest=None):
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == board.MONTHS[month]
        )
    panel = pool.new_panel()
    users, prices, counts, _ = panel
    with gzip.open(path, "rt", newline="") as stream:
        rows = csv.reader(stream)
        require(next(rows) == pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, price, owner, _ in rows:
            d = int(stamp[8:10]) - 2
            if 0 <= d < 28 and (d < 14 or event == "view"):
                pool.collect(panel, d, event, int(sku), int(owner), price)
                if latest is not None and d >= 14:
                    record_latest(
                        latest[d - 14], int(sku), stamp[11:19], pool.cents(price)
                    )
    selected = []
    for owner, items in users.items():
        if pool.assignment("cosmetics", owner)[0] >= 10:
            continue
        enrolled = []
        for sku, mask in items.items():
            days = mask & pool.DAYS
            if days.bit_count() >= 2 and not mask & pool.PURCHASE:
                amount = prices[days.bit_length() - 1][sku]
                if amount:
                    enrolled.append((sku, amount))
        if enrolled:
            selected.append((0, enrolled))
    order = board.rank(counts, len(counts))
    return order, board.schedules(selected, prices[14:], 250), prices[14:]


def sensitivity(folder):
    months = {}
    for month in list(board.MONTHS)[1:]:
        clocks = [{} for _ in range(14)]
        order, scheduled, prices = read_retail(
            folder / (month + ".csv.gz"), month, clocks
        )
        last = [{k: quote[1] for k, quote in day.items()} for day in clocks]
        for a, b in zip(prices, last, strict=True):
            require(a.keys() == b.keys() and all(b[k] == v for k, v in a.items() if v))
        moved = Counter(same=0, earlier=0, new=0, never=0)
        revised = []
        for draw, tasks in scheduled:
            checks = []
            for sku, cap, first in tasks:
                now = next(
                    (
                        j
                        for j, d in enumerate(last, 1)
                        if d.get(sku) and board.delivered(d[sku], 250) <= cap
                    ),
                    None,
                )
                if first is not None:
                    require(now is not None and now <= first)
                    moved["same" if first == now else "earlier"] += 1
                else:
                    moved["never" if now is None else "new"] += 1
                checks.append((sku, cap, now))
            revised.append((draw, checks))
        days = replay_retail(order, revised, last)
        months[month] = {"moved": dict(moved), "summary": total_retail(days)}
        print(month, moved, flush=True)
    return months


def group_ids(values, size):
    if size:
        return {i // size for i in values}
    return {0} if values else set()


def bits(n):
    return (n + 7) // 8


def slot_cost(n, changed, size):
    # Fixed mapping, cheaper of uint32 list and bitmap, excluding control headers.
    if size == 0:
        return 1
    return min(4 * len(changed), bits((n + size - 1) // size))


def step(previous, today, positions, active, cold, prior_conflicts=frozenset()):
    """Publish transitions to/from unknown, but do not label them price changes."""
    current = {positions[k]: v for k, v in today.items() if v}
    comparable = current.keys() & previous.keys()
    price = {sku for sku in comparable if current[sku] != previous[sku]}
    gaps = previous.keys() ^ current.keys()
    updates = price | gaps
    n = len(positions)
    row = Counter(
        slots=n,
        known=len(current),
        cold=int(cold),
        users=len(active),
        full_rows=len(active) * n,
    )
    reads = {name: Counter() for name in ROUTES}
    if not cold:
        head = set(range(min(100, n)))
        row.update(
            top_known=len(head & comparable),
            top_changes=len(head & price),
            top_changed=bool(head & price) * 1,
            top_gaps=len(head & gaps),
        )
        row.update(
            comparable=len(comparable),
            changes=len(price),
            gained=len(current) - len(comparable),
            lost=len(previous) - len(comparable),
            observed_pollers=len(active),
            changed_day=int(bool(price)),
            any_transition=int(bool(updates)),
            scan_slots=n,
        )
    signals = {}
    prices_only = {}
    for name, size in LEVELS.items():
        signals[name] = group_ids(updates, size)
        prices_only[name] = group_ids(price, size)
        if not cold:
            row[name + "_edits"] = len(prices_only[name])
            row[name + "_sent"] = len(signals[name])
            row[name + "_pulse_bytes"] = slot_cost(n, signals[name], size)
    for tasks in active:
        wanted = {positions[k] for k, _ in tasks}
        hits = {positions[k] for k, due in tasks if due}
        row["watches"] += len(wanted)
        row["hits"] += len(hits)
        row["unavailable"] += sum(k not in current for k in wanted)
        if cold:
            row["cold_hits"] += len(hits)
            row["cold_rows"] += len(wanted)
            row["cold_get"] += pool.batches(len(wanted))
        else:
            certain = wanted & comparable
            row["adjacent_rows"] += len(certain)
            row["own_changed_rows"] += len(wanted & price)
            row["own_changed_users"] += not wanted.isdisjoint(price)
            row["unknown_users"] += wanted != certain
            row["unknown_rows"] += len(wanted) - len(certain)
            row["all_known_users"] += wanted == certain
            row["known_hits"] += len(hits & comparable)
            row["after_gap_hits"] += len(hits - comparable)
            row["after_conflict_hits"] += len(hits & prior_conflicts)
            row["after_absent_hits"] += len(hits - comparable - prior_conflicts)
            row["previous_unknown"] += sum(k not in previous for k in wanted)
            row["conditional_rows"] += (
                len(wanted) if not wanted.isdisjoint(updates) else 0
            )
            require(hits <= updates)
            if wanted == certain:
                row["certain_edits"] += not wanted.isdisjoint(price)
                for name, size in LEVELS.items():
                    triggered = not group_ids(wanted, size).isdisjoint(
                        prices_only[name]
                    )
                    row[name + "_certain_wake"] += triggered
            for name, size in LEVELS.items():
                if not group_ids(wanted, size).isdisjoint(prices_only[name]):
                    row[name + "_price_only_wake"] += 1
                row[name + "_price_only_hits"] += sum(
                    (k // size if size else 0) in prices_only[name] for k in hits
                )
        for name, r in reads.items():
            if name == "direct" or (cold and name != "full"):
                query = wanted
            elif name in ("full", "values"):
                # Full value on appearance/change and tombstone on loss.
                query = {k for k in wanted if k not in current}
            elif name == "gap_only":
                # Pessimistic whole-response fallback on any price coverage transition.
                query = (
                    wanted
                    if gaps
                    else ((wanted & price) | ({k for k in wanted if k not in previous}))
                )
            else:
                size = LEVELS[name]
                if size:
                    query = {
                        i
                        for i in wanted
                        if i not in previous or i // size in signals[name]
                    }
                else:
                    query = (
                        wanted
                        if signals[name]
                        else {k for k in wanted if k not in previous}
                    )
            if name not in ("values", "full"):
                require(hits <= query)
            r["get"] += pool.batches(len(query))
            r["rows"] += len(query)
            if not cold and query:
                r["no_proven_edit"] += wanted.isdisjoint(price)
                r["unrelated"] += wanted <= comparable and wanted.isdisjoint(price)
    return current, {
        "counts": dict(row),
        "reads": {k: dict(v) for k, v in reads.items()},
    }


def replay_retail(order, scheduled, prices):
    positions = {key: i for i, key in enumerate(order)}
    previous = {}
    prior_conflicts = set()
    days = []
    for j, today in enumerate(prices, 1):
        for k in sorted(today.keys() - positions.keys()):
            positions[k] = len(positions)
        active = []
        for _, items in scheduled:
            tasks = [
                (sku, stop == j) for sku, _, stop in items if not stop or j <= stop
            ]
            if tasks:
                active.append(tasks)
        previous, record = step(
            previous, today, positions, active, j == 1, prior_conflicts
        )
        prior_conflicts = {positions[k] for k, v in today.items() if not v}
        days.append(record)
    return days


def total_retail(days):
    totals = Counter()
    costs = {k: Counter() for k in ROUTES}
    for day in days:
        row = Counter(day["counts"])
        totals.update(row)
        for k, cost in costs.items():
            cost.update(day["reads"][k])
            page_queries = 0
            payload = 0
            if k == "full":
                page_queries = row["users"]
                payload = 8 * row["slots"]
            elif k != "direct" and not row["cold"]:
                page_queries = row["users"]
                if k == "values":
                    payload = row["item_pulse_bytes"] + 4 * row["item_sent"]
                elif k == "gap_only":
                    payload = row["item_pulse_bytes"] + 1
                else:
                    payload = row[k + "_pulse_bytes"]
            cost["feed_requests"] += page_queries
            cost["feed_bytes"] += page_queries * payload
            cost["publication_bytes"] += payload
            cost["publications"] += int(page_queries > 0)
    for k, cost in costs.items():
        cost["pull_requests"] = cost["feed_requests"] + cost["get"]
        cost["model_bytes"] = cost["rows"] * 8 + cost["feed_bytes"]
        cost["with_common_checks"] = (
            cost["pull_requests"] + totals["cold_rows"] + totals["hits"]
        )
    totals["conditional_rows"] += totals["cold_rows"]
    return {"counts": dict(totals), "reads": {k: dict(v) for k, v in costs.items()}}


def retail(folder):
    months = {}
    for month in list(board.MONTHS)[1:]:
        order, tasks, prices = read_retail(folder / (month + ".csv.gz"), month)
        days = replay_retail(order, tasks, prices)
        months[month] = {"source": board.MONTHS[month], "days": days}
        print(month, flush=True)
    return {
        "months": months,
        "summary": total_retail(
            [day for panel in months.values() for day in panel["days"]]
        ),
    }


def read_spot(path):
    """Keep stable product order across days, unlike daily eligibility windows."""
    days, sha = SOURCES[MONTH]
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == sha)
    entries = defaultdict(list)
    selected = 0
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as proc:
        for n, line in enumerate(proc.stdout, 1):
            if (
                line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                and b"\tLinux/UNIX\t" in line
            ):
                key, t, p = spot.point(line, MONTH)
                if re.fullmatch("(apne2|euc1|use1)-az[0-9]+", key[0]):
                    entries[key].append((t, p))
                    selected += 1
        require(proc.wait() == 0)
    edits = []
    no_open = conflict = 0
    for key in sorted(entries):
        rows = entries[key]
        values = dict(rows)
        if len(values) != len(set(rows)):
            conflict += 1
            continue
        if 0 not in values:
            no_open += 1
            continue
        prior = values[0]
        changes = []
        for t, p in sorted(values.items()):
            if p != prior:
                changes.append((t, prior, p))
                prior = p
        edits.append(changes)
    return {
        "archive": sha,
        "days": days,
        "rows": n,
        "selected": selected,
        "no_open": no_open,
        "conflict": conflict,
        "products": len(edits),
    }, edits


def longest_silence(windows, count):
    prev = -1
    length = 0
    for index in windows:
        length = max(length, index - prev - 1)
        prev = index
    return max(length, count - 1 - prev)


def percentile(seq, points):
    ordered = sorted(seq)
    return [ordered[(len(seq) * p + 99) // 100 - 1] for p in points]


def hourly(edits, period, days, permutation=None):
    """Every product has one persistent subscriber. Half-open UTC sampling windows."""
    count = len(edits)
    each = 86400 // period
    windows = days * each
    slots = [set() for _ in range(windows)]
    daily = [Counter() for _ in range(days)]
    quiet = []
    for product, changes in enumerate(edits):
        grouped = {}
        for t, before, after in changes:
            index = t // period
            grouped[index] = (grouped.get(index, (before, None))[0], after)
            daily[index // each]["edits"] += 1
        quiet.append(longest_silence(grouped, windows))
        for index, (before, after) in grouped.items():
            daily[index // each]["reversals"] += before == after
            slots[index].add(permutation[product] if permutation else product)

    def record(i):
        return daily[i // each]

    for i, active in enumerate(slots):
        row = record(i)
        row["events"] += len(active)
        row["busy"] += bool(active)
        for name, size in LEVELS.items():
            changed = group_ids(active, size)
            row[name + "_emitted"] += len(changed)
            wake = (
                sum(min(count - g * size, size) for g in changed)
                if size
                else count * bool(active)
            )
            row[name + "_wake"] += wake
            row[name + "_bytes"] += slot_cost(count, changed, size)
    totals = Counter()
    for row in daily:
        totals.update(row)
    return {
        "windows": windows,
        "subscriptions": count,
        "all_polls": windows * count,
        "store_quiet_max": longest_silence(
            (j for j, s in enumerate(slots) if s), windows
        ),
        "item_quiet_median_p95_max": percentile(quiet, (50, 95, 100)),
        "uninterrupted": sum(x == windows for x in quiet),
        "summary": dict(totals),
        "days": [dict(day) for day in daily],
    }


def intraday(folder):
    meta, edits = read_spot(folder / (MONTH + ".tsv.zst"))
    count = len(edits)
    shuffled = sorted(
        range(count), key=lambda i: hashlib.sha256(f"permutation-{i}".encode()).digest()
    )
    runs = {str(t): hourly(edits, t, meta["days"]) for t in SPAN}
    runs["permuted"] = hourly(edits, 900, meta["days"], shuffled)
    return {"source": meta, "runs": runs}


def natural(numbers):
    return all(type(v) is int and v >= 0 for v in numbers)


def verify_retail(data):
    require(
        set(data) == {"months", "summary"}
        and list(data["months"]) == list(board.MONTHS)[1:]
    )
    all_days = []
    for month, panel in data["months"].items():
        require(
            set(panel) == {"source", "days"} and panel["source"] == board.MONTHS[month]
        )
        days = panel["days"]
        require(len(days) == 14)
        all_days.extend(days)
        prev = None
        for index, day in enumerate(days):
            require(set(day) == {"counts", "reads"})
            r = Counter(day["counts"])
            direct = day["reads"]["direct"]
            by = day["reads"]
            require(natural(r.values()) and set(by) == set(ROUTES))
            require(r["cold"] == (index == 0))
            require(
                r["known"] <= r["slots"] and r["full_rows"] == r["slots"] * r["users"]
            )
            require(r["hits"] <= r["watches"] - r["unavailable"])
            require(r["users"] <= direct["get"] <= direct["rows"] == r["watches"])
            require(direct["rows"] >= r["conditional_rows"])
            for route in by.values():
                require(natural(route.values()))
                require(route["get"] <= direct["get"] and route["rows"] <= r["watches"])
                require(
                    route.get("unrelated", 0)
                    <= route.get("no_proven_edit", 0)
                    <= route["get"]
                )
            require(by["full"]["rows"] == r["unavailable"])
            if index == 0:
                require(r["hits"] == r["cold_hits"] and r["watches"] == r["cold_rows"])
                require(r["cold_get"] == direct["get"])
                require(all(v == direct for k, v in by.items() if k != "full"))
            else:
                require(r["users"] <= prev["users"] and r["slots"] >= prev["slots"])
                require(r["watches"] == prev["watches"] - prev["hits"])
                require(r["known"] == r["comparable"] + r["gained"])
                require(prev["known"] == r["comparable"] + r["lost"])
                require(r["top_known"] <= min(100, r["comparable"]))
                require(r["top_changes"] <= min(r["top_known"], r["changes"]))
                require(r["top_changed"] == bool(r["top_changes"]))
                require(
                    r["changes"] <= r["comparable"]
                    and r["changed_day"] == bool(r["changes"])
                )
                require(r["item_sent"] == r["changes"] + r["gained"] + r["lost"])
                require(r["store_sent"] == r["any_transition"] == bool(r["item_sent"]))
                require(
                    r["users"]
                    == r["unknown_users"] + r["all_known_users"]
                    == r["observed_pollers"]
                )
                require(r["adjacent_rows"] + r["unknown_rows"] == r["watches"])
                require(r["own_changed_rows"] <= r["adjacent_rows"])
                require(r["after_gap_hits"] + r["known_hits"] == r["hits"])
                require(
                    r["after_gap_hits"]
                    == r["after_absent_hits"] + r["after_conflict_hits"]
                )
                require(
                    r["item_price_only_hits"]
                    == r["known_hits"]
                    <= r["own_changed_rows"]
                )
                require(
                    r["item_certain_wake"]
                    == r["certain_edits"]
                    <= r["own_changed_users"]
                )
                require(
                    r["store_certain_wake"] == r["changed_day"] * r["all_known_users"]
                )
                require(r["item_price_only_wake"] == r["own_changed_users"])
                require(by["item"]["rows"] == r["unknown_rows"] + r["own_changed_rows"])
                require(
                    by["values"]["rows"] == r["unavailable"]
                    and by["full"] == by["values"]
                )
                for field in ("get", "rows"):
                    sizes = [by[k][field] for k in LEVELS]
                    require(sizes == sorted(sizes, reverse=True))
                for suffix in ("_edits", "_sent", "_price_only_hits", "_certain_wake"):
                    vals = [r[k + suffix] for k in LEVELS]
                    require(
                        vals
                        == sorted(
                            vals,
                            reverse=suffix in ("_price_only_hits", "_certain_wake"),
                        )
                    )
            prev = r
    require(total_retail(all_days) == data["summary"])


def verify_intraday(data):
    meta = data["source"]
    require(set(data) == {"source", "runs"})
    require(meta["archive"] == SOURCES[MONTH][1] and meta["days"] == SOURCES[MONTH][0])
    require(0 < meta["products"] <= meta["selected"] <= meta["rows"])
    runs = data["runs"]
    require(set(runs) == {"300", "900", "3600", "permuted"})
    for name, run in runs.items():
        period = 900 if name == "permuted" else int(name)
        each = 86400 // period
        n = meta["products"]
        require(len(run["days"]) == meta["days"])
        require(run["windows"] == each * meta["days"] and run["subscriptions"] == n)
        require(run["all_polls"] == run["windows"] * n)
        a, b, c = run["item_quiet_median_p95_max"]
        require(0 <= run["store_quiet_max"] <= a <= b <= c <= run["windows"])
        require(0 <= run["uninterrupted"] <= n)
        aggregate = Counter()
        for day in run["days"]:
            require(natural(day.values()))
            require(day["reversals"] <= day["events"] <= day["edits"])
            require(day["busy"] == day["store_emitted"] <= each)
            require(day["store_wake"] == n * day["busy"])
            require(day["item_wake"] == day["events"] == day["item_emitted"])
            require(day["store_bytes"] == each)
            for key, width in LEVELS.items():
                events = day[key + "_emitted"]
                require(events <= day[key + "_wake"] <= events * (width or n))
            require(
                day["store_wake"]
                >= day["hundred_wake"]
                >= day["ten_wake"]
                >= day["item_wake"]
            )
            aggregate.update(day)
        require(dict(aggregate) == run["summary"])
    for dates in zip(*(v["days"] for v in runs.values()), strict=True):
        require(len({d["edits"] for d in dates}) == 1)
    for k in ("busy", "store_wake", "events", "reversals"):
        require(runs["900"]["summary"][k] == runs["permuted"]["summary"][k])


def verify_latest(last, data):
    require(last.keys() == data["months"].keys())
    for month, trial in last.items():
        ref = total_retail(data["months"][month]["days"])["counts"]
        moved = trial["moved"]
        r = trial["summary"]["counts"]
        require(set(moved) == {"same", "earlier", "new", "never"})
        require(natural(moved.values()) and natural(r.values()))
        require(sum(moved.values()) == ref["cold_rows"] == r["cold_rows"])
        require(moved["same"] + moved["earlier"] == ref["hits"])
        require(ref["hits"] + moved["new"] == r["hits"])
        require(r["watches"] <= ref["watches"] and r["users"] <= ref["users"])
        require(r["cold_hits"] + r["known_hits"] + r["after_gap_hits"] == r["hits"])
        require(
            r["after_gap_hits"] == r["after_conflict_hits"] + r["after_absent_hits"]
        )
        require(r["all_known_users"] + r["unknown_users"] == r["observed_pollers"])
        require(r["item_certain_wake"] == r["certain_edits"] <= r["store_certain_wake"])
        require(r["item_price_only_hits"] == r["known_hits"])
        reads = trial["summary"]["reads"]
        require(reads["direct"]["rows"] == r["watches"])
        require(
            reads["item"]["rows"]
            == r["cold_rows"] + r["unknown_rows"] + r["own_changed_rows"]
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cosmetics", type=Path, help="Rebuild and compare from local .csv.gz files"
    )
    parser.add_argument(
        "--spot", type=Path, help="Rebuild and compare from local July .tsv.zst"
    )
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes())
    intraday_data = json.loads(INTRADAY.read_bytes())
    latest = json.loads(LAST.read_bytes())
    verify_latest(latest, data)
    verify_retail(data)
    verify_intraday(intraday_data)
    if args.cosmetics:
        require(retail(args.cosmetics) == data)
        require(sensitivity(args.cosmetics) == latest)
    if args.spot:
        require(intraday(args.spot) == intraday_data)
    print(
        json.dumps(
            {
                "retail": data["summary"],
                "quarter_hour": intraday_data["runs"]["900"]["summary"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

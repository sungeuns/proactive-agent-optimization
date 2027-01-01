"""Causal row ordering under a visible prefix budget. Only aggregate data leaves memory."""

import argparse
import csv
import gzip
import hashlib
import html
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from optional import board_history as board
from optional import directory_history as grocer
from optional import pool_interest as pool
from optional import pulse_history as pulse
from tools import board as renderer

REPORT = board.REPORT.with_name("lead-history.json")
MARKET = REPORT.with_name("lead-history-market.json")
MONTH = "2026-08"
SHA = "98b66ef52a0d7833270e4ae4a83a8b61bf0a011fc940226c27cb6bc3733860d2"
HOLDOUT = "2026-07"
MONTHS = {
    MONTH: SHA,
    HOLDOUT: "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
}
BUDGETS = (1, 5, 10, 20, 24, 50, 100)
ORDERS = ("id", "changed", "drop", "four", "rotate", "lowest", "bridge")
SCHEDULES = (
    "first",
    "next",
    "third",
    "periodic",
    "daily_recovered",
    "periodic_recovered",
)
WIDTH = 100
DAYS = 17
K = 10


def require(test):
    if not test:
        raise ValueError("Inconsistent ranking evidence")


def amount(unit, fee):
    return board.delivered(unit, fee) if unit else 0


def ratio(before, after):
    if before > after > 0:
        return Fraction(before - after, before)
    return 0


def priority(page, series, fee):
    """No watch, household, budget or future price determines the order."""
    require(0 < len(page) <= WIDTH and list(page) == sorted(set(page)))
    recent = {k: [] for k in page}
    bridge = {k: [] for k in page}
    revisions = set()
    previous = {}
    for day, catalog in enumerate(series, -1):
        visible = {k: amount(catalog[k], fee) for k in page if catalog.get(k)}
        current = {k: catalog[k] for k in visible}
        new = {k for k, v in current.items() if v != previous.get(k)}
        if day >= 0:
            if current != previous:
                revisions = new

            def descending(
                k, horizon, archive=recent, values=visible, changed=revisions
            ):
                reference = max(archive[k][-horizon:], default=0)
                return -ratio(reference, values[k]), k not in changed, k

            offset = (day * 17) % len(page)
            lists = [
                list(visible),
                sorted(visible, key=lambda k: (k not in revisions, k)),
                sorted(visible, key=lambda k: descending(k, 1)),
                sorted(visible, key=lambda k: descending(k, 4)),
                [k for k in page[offset:] + page[:offset] if k in visible],
                sorted(visible, key=lambda k: (visible[k], k)),
                sorted(visible, key=lambda k: descending(k, 4, bridge)),
            ]
            ranks = {k: [] for k in visible}
            for ordered in lists:
                for j, item in enumerate(ordered, 1):
                    ranks[item].append(j)
            yield (visible, ranks, len(new))
        for k in page:
            bridge[k] = (bridge[k] + [visible.get(k, 0)])[-4:]
            if k in visible:
                recent[k] = (recent[k] + [visible[k]])[-4:]
            else:
                recent[k] = []
        previous = current


def html_proof(page, series, fee):
    """Render representative real observations. Persist no product identifiers."""
    index = {sku: i + 1 for i, sku in enumerate(page)}
    result = Counter()
    for j, (visible, ranks, _) in enumerate(priority(page, series, fee), 1):
        if not visible:
            continue
        normalized = {}
        for sku, price in visible.items():
            unit = series[j][sku]
            normalized[index[sku]] = [
                index[sku],
                f"DEMO-{index[sku]:03}",
                unit,
                price - unit,
                1800007200,
            ]
        width = set()
        for i in range(len(ORDERS)):
            ids = [index[sku] for sku in sorted(visible, key=lambda k: ranks[k][i])]
            data = {
                "origin": "https://offerwatch.invalid",
                "read": 1800000000,
                "rows": [normalized[k] for k in ids],
            }
            text = renderer.visible(data, False).decode()
            raw = renderer.visible(data, True)
            inside = html.unescape(raw.decode().split("<pre>")[1].split("</pre>")[0])
            require(text == inside + "\n")
            actual = [row.split("\t") for row in inside.splitlines()[2:]]
            require(actual == [list(map(str, normalized[k])) for k in ids])
            for k in BUDGETS:
                require(
                    {int(row[0]) for row in actual[:k]}
                    == {index[x] for x in visible if ranks[x][i] <= k}
                )
                result["prefixes"] += 1
            width.add(len(raw))
            result["documents"] += 1
        require(len(width) == 1)
        result["pages"] += 1
        result["one_order_bytes"] += width.pop()
    return dict(result)


def load_month(path, month):
    with path.open("rb") as raw:
        require(hashlib.file_digest(raw, "sha256").hexdigest() == board.MONTHS[month])
    interests = defaultdict(dict)
    prices = [{} for _ in range(27)]
    latest = [{} for _ in prices]
    catalog = set()
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        require(next(reader) == pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, value, owner, _ in reader:
            day = int(stamp[8:10]) - 1
            if day >= 27 or event != "view" and not (day < 10 and event == "purchase"):
                continue
            key = int(sku)
            if day < 10:
                ledger = interests[int(owner)]
                ledger[key] = ledger.get(key, 0) | (
                    1 << day if event == "view" else 1024
                )
            if event != "view":
                continue
            if day < 10:
                catalog.add(key)
            price = pool.cents(value)
            previous = prices[day].get(key, price)
            prices[day][key] = price if previous == price else 0
            pulse.record_latest(latest[day], key, stamp[11:19], price)
    selected = defaultdict(list)
    for owner, items in interests.items():
        _, phase = pool.assignment("cosmetics", owner)
        for key, days in items.items():
            if days >= 1024 or days.bit_count() < 2:
                continue
            ref = prices[days.bit_length() - 1][key]
            if ref:
                selected[key].append((owner, ref, phase % 4))
    end = [{k: v[1] for k, v in d.items()} for d in latest]
    return sorted(catalog), selected, prices[9:], end[9:]


def samples(page, selected, series, fee, percent, cohort):
    """Emit each participant/product's first uninterrupted observation interval."""
    frames = list(priority(page, series, fee))
    for k in page:
        if k not in selected:
            continue
        for owner, reference, phase in selected[k]:
            budget = amount(reference, fee) * percent // 100
            if 0 < amount(series[0].get(k), fee) <= budget:
                cohort["already"][owner] += 1
                continue
            start = next(
                (
                    i
                    for i, (prices, _, _) in enumerate(frames)
                    if k in prices and prices[k] <= budget
                ),
                None,
            )
            cohort["registered"][owner] += 1
            if start is None:
                continue
            stop = start + 1
            while stop < len(frames) and 0 < frames[stop][0].get(k, 0) <= budget:
                stop += 1
            before = amount(series[start].get(k), fee)
            require(not before or before > budget)
            reason = (
                "right_censored"
                if stop == len(frames)
                else ("observations_end" if k not in frames[stop][0] else "rose")
            )
            path = [frames[d][1][k] for d in range(start, stop)]
            cohort["events"].append(
                (
                    owner,
                    k,
                    start,
                    phase,
                    path,
                    bool(before),
                    len(frames[start][0]),
                    frames[start][2],
                    reason,
                )
            )
            cohort["basket"][owner] += 1


def cohort():
    return {
        "registered": Counter(),
        "basket": Counter(),
        "events": [],
        "already": Counter(),
    }


def retail_month(root, month):
    catalog, selected, ordinary, latest = load_month(root / (month + ".csv.gz"), month)
    variants = {}
    for label, history, fee in (
        ("main", ordinary, 250),
        ("free", ordinary, 0),
        ("last", latest, 250),
    ):
        users = cohort()
        for i in range(0, len(catalog), WIDTH):
            page = catalog[i : i + WIDTH]
            if not any(k in selected for k in page):
                continue
            samples(page, selected, history, fee, 95, users)
        variants[label] = users
    subset = cohort()
    owners = {
        o
        for o in variants["main"]["registered"].keys()
        | variants["main"]["already"].keys()
        if pool.assignment("cosmetics", o)[0] < 10
    }
    for key in ("registered", "basket", "already"):
        subset[key] = Counter(
            {k: v for k, v in variants["main"][key].items() if k in owners}
        )
    subset["events"] = [e for e in variants["main"]["events"] if e[0] in owners]
    variants["sample"] = subset
    demo = Counter()
    for i in range(0, min(1000, len(catalog)), 100):
        demo.update(html_proof(catalog[i : i + 100], ordinary, 250))
    return {
        "sha256": board.MONTHS[month],
        "catalog": len(catalog),
        "html": dict(demo),
    }, variants


def market(month):
    inventory = list(grocer.daily(month, MONTHS[month], 31))
    users = cohort()
    listings = 0
    demo = Counter()
    for store, opening in inventory[9].items():
        history = [day.get(store, {}) for day in inventory[9:27]]
        catalog = sorted(set().union(*(day.get(store, {}) for day in inventory[:10])))
        selected = {}
        for k, price in opening.items():
            owner = (store, k)
            phase = pool.assignment("market", owner)[1] % 4
            selected[k] = [(owner, price, phase)]
        for i in range(0, len(catalog), WIDTH):
            page = catalog[i : i + WIDTH]
            if listings < 10:
                demo.update(html_proof(page, history, 0))
            samples(page, selected, history, 0, 90, users)
            listings += 1
    return {
        "sha256": MONTHS[month],
        "stores": len(inventory[9]),
        "pages": listings,
        "html": dict(demo),
    }, users


def evaluate(users, is_market=False):
    registered = users["registered"]
    baskets = users["basket"]
    cutoff = Counter(
        people=len(registered),
        enrolled=sum(registered.values()),
        candidate_people=len(baskets),
        opportunities=len(users["events"]),
    )
    if users["already"]:
        cutoff["already"] = sum(users["already"].values())
    hits = {k: [Counter() for _ in ORDERS] for k in SCHEDULES}
    people = {k: [Counter() for _ in ORDERS] for k in SCHEDULES}
    slices = defaultdict(Counter)
    pairs = defaultdict(Counter)
    dates = Counter()
    due = Counter()
    observed = set()
    for owner, item, start, phase, path, known, lines, changes, reason in users[
        "events"
    ]:
        rankset = [
            path[0],
            path[1] if len(path) > 1 else None,
            path[3] if len(path) > 3 else None,
        ]
        periodic = path[(phase - start) % 4 :: 4]
        rankset.extend(
            [
                periodic[0] if periodic else None,
                list(map(min, zip(*path, strict=True))),
                list(map(min, zip(*periodic, strict=True))) if periodic else None,
            ]
        )
        for schedule, ranks in zip(SCHEDULES, rankset, strict=True):
            if ranks:
                for i, rank in enumerate(ranks):
                    hits[schedule][i][rank] += 1
                    if rank <= K:
                        people[schedule][i][owner] += 1
                for a, b in (
                    (0, 1),
                    (1, 2),
                    (2, 3),
                    (1, 3),
                    (4, 3),
                    (3, 6),
                    (5, 6),
                    (1, 6),
                ):
                    if (ranks[a] <= K) != (ranks[b] <= K):
                        pairs[schedule][
                            f"{ORDERS[a]}_to_{ORDERS[b]}_"
                            + ("win" if ranks[b] <= K else "loss")
                        ] += 1
        cutoff[reason] += 1
        dates[start] += 1
        sku = owner if is_market else item
        due[sku] += 1
        categories = [
            "prev_known" if known else "prev_unknown",
            "single" if registered[owner] == 1 else "multiple",
            "crowded" if changes >= 17 else "few_edits",
            "at_least_50" if lines >= 50 else "under_50",
            "short" if len(path) <= 3 else "long",
        ]
        if (sku, start) not in observed:
            categories.append("one_per_product_day")
            observed.add((sku, start))
        for label in categories:
            row = slices[label]
            row["n"] += 1
            for i, name in enumerate(ORDERS):
                row[name] += path[0][i] <= K
    cutoff["distinct_products"] = len(due)
    cutoff["largest_product"] = max(due.values(), default=0)
    cutoff["largest_day"] = max(dates.values(), default=0)
    stats = {}
    for key in SCHEDULES:
        stats[key] = {}
        for i, name in enumerate(ORDERS):
            count = people[key][i]
            counters = hits[key][i]
            all_found = sum(n == baskets[k] for k, n in count.items())
            stats[key][name] = [
                sum(v for rank, v in counters.items() if rank <= k) for k in BUDGETS
            ] + [len(count), all_found]
    return {
        "counts": dict(cutoff),
        "dates": [dates[i] for i in range(DAYS)],
        "results": stats,
        "slices": {k: dict(v) for k, v in slices.items()},
        "differences": {k: dict(v) for k, v in pairs.items()},
    }


def process_month(folder, month):
    source, cohorts = retail_month(folder, month)
    return {"source": source, "runs": {k: evaluate(v) for k, v in cohorts.items()}}


def retail(folder):
    reports = {}
    for name in board.MONTHS:
        reports[name] = process_month(folder, name)
        primary = reports[name]["runs"]["main"]
        print(name, primary["counts"], primary["results"]["first"], flush=True)
    return reports


def market_results():
    reports = {}
    for month in MONTHS:
        source, users = market(month)
        reports[month] = {"source": source, "run": evaluate(users, True)}
        print(month, reports[month]["run"]["counts"], flush=True)
    return reports


SUMMARY = REPORT.with_name("lead-history-sensitivity.json")
VARIANTS = ("main", "sample", "free", "last")
PAIRS = (
    ("id", "changed"),
    ("changed", "drop"),
    ("drop", "four"),
    ("changed", "four"),
    ("rotate", "four"),
    ("four", "bridge"),
    ("lowest", "bridge"),
    ("changed", "bridge"),
)
PARTITIONS = (
    ("prev_known", "prev_unknown"),
    ("single", "multiple"),
    ("crowded", "few_edits"),
    ("at_least_50", "under_50"),
    ("short", "long"),
)


def aggregate(rows):
    counts = Counter()
    totals = {s: {name: [] for name in ORDERS} for s in SCHEDULES}
    for s, orders in totals.items():
        for name in orders:
            orders[name] = [
                sum(col)
                for col in zip(*(row["results"][s][name] for row in rows), strict=True)
            ]
    sums = {}
    for metric in ("slices", "differences"):
        cells = defaultdict(Counter)
        for row in rows:
            for key, values in row[metric].items():
                cells[key].update(values)
        sums[metric] = {key: dict(values) for key, values in cells.items()}
    for row in rows:
        counts.update(row["counts"])
    for key in ("largest_product", "largest_day"):
        counts[key] = max(row["counts"][key] for row in rows)
    return {"counts": dict(counts), "results": totals, **sums}


def summaries(data):
    outcomes = {k: aggregate([p["runs"][k] for p in data.values()]) for k in VARIANTS}
    outcomes["no_november"] = aggregate(
        [p["runs"]["main"] for m, p in data.items() if m != "2019-Nov"]
    )
    return {
        "columns": [f"top{n}" for n in BUDGETS]
        + ["people_any_at_10", "people_all_at_10"],
        "comparisons": outcomes,
    }


def natural(values):
    return all(type(x) is int and x >= 0 for x in values)


def verify_run(result):
    require(set(result) == {"counts", "dates", "results", "slices", "differences"})
    c = Counter(result["counts"])
    require(natural(c.values()))
    require(len(result["dates"]) == DAYS and natural(result["dates"]))
    n = c["opportunities"]
    require(
        n
        == sum(result["dates"])
        == c["rose"] + c["right_censored"] + c["observations_end"]
    )
    require(c["largest_day"] == max(result["dates"]))
    require(c["candidate_people"] <= c["people"] <= c["enrolled"])
    require(c["candidate_people"] <= n <= c["enrolled"] and c["distinct_products"] <= n)
    require(c["largest_product"] <= n)
    results = result["results"]
    require(set(results) == set(SCHEDULES))
    full = len(BUDGETS) - 1
    k = BUDGETS.index(K)
    for s, metrics in results.items():
        require(set(metrics) == set(ORDERS))
        possible = metrics["id"][full]
        for stats in metrics.values():
            require(len(stats) == len(BUDGETS) + 2 and natural(stats))
            require(stats[: full + 1] == sorted(stats[: full + 1]))
            require(stats[full] == possible <= n)
            require(stats[-1] <= stats[-2] <= min(c["candidate_people"], stats[k]))
        changes = Counter(result["differences"].get(s, {}))
        require(natural(changes.values()))
        for a, b in PAIRS:
            prefix = a + "_to_" + b
            won, lost = changes[prefix + "_win"], changes[prefix + "_loss"]
            require(won <= metrics[b][k] and lost <= metrics[a][k])
            require(won + lost <= possible)
            require(metrics[b][k] - metrics[a][k] == won - lost)
    require(results["first"]["id"][full] == n)
    require(results["third"]["id"][full] <= results["next"]["id"][full])
    require(results["third"]["id"][full] <= results["periodic"]["id"][full])
    for a, b in (("first", "daily_recovered"), ("periodic", "periodic_recovered")):
        for name in ORDERS:
            require(
                all(
                    x <= y
                    for x, y in zip(results[a][name], results[b][name], strict=True)
                )
            )
            require(results[a][name][full] == results[b][name][full])
    slices = result["slices"]
    for part in slices.values():
        require(set(part) == set(ORDERS) | {"n"} and natural(part.values()))
        require(all(part[name] <= part["n"] for name in ORDERS))
    for a, b in PARTITIONS:
        combined = Counter(slices.get(a, {})) + Counter(slices.get(b, {}))
        require(combined["n"] == n)
        require(all(combined[name] == results["first"][name][k] for name in ORDERS))
    require(slices.get("long", {}).get("n", 0) == results["third"]["id"][full])


def verify_html(source):
    demo = source["html"]
    require(0 < demo["pages"] <= 10 * DAYS)
    require(demo["documents"] == demo["pages"] * len(ORDERS))
    require(demo["prefixes"] == demo["documents"] * len(BUDGETS))
    require(demo["one_order_bytes"] > demo["pages"])


def verify(data, markets, summary):
    require(set(data) == set(board.MONTHS) and set(markets) == set(MONTHS))
    for m, record in data.items():
        require(
            set(record) == {"source", "runs"} and set(record["runs"]) == set(VARIANTS)
        )
        require(record["source"]["sha256"] == board.MONTHS[m])
        verify_html(record["source"])
        for run in record["runs"].values():
            verify_run(run)
        for key in ("people", "enrolled", "opportunities"):
            require(
                record["runs"]["sample"]["counts"][key]
                <= record["runs"]["main"]["counts"][key]
            )
    for m, record in markets.items():
        require(record["source"]["sha256"] == MONTHS[m])
        verify_html(record["source"])
        verify_run(record["run"])
        c = record["run"]["counts"]
        require(
            c["enrolled"] == c["people"] and c["opportunities"] == c["candidate_people"]
        )
    require(summaries(data) == summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cosmetics", type=Path, help="Replay all five local REES46 files"
    )
    parser.add_argument(
        "--market",
        action="store_true",
        help="Replay PriceCatcher from artifacts/prices-grocery",
    )
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes())
    markets = json.loads(MARKET.read_bytes())
    combined = json.loads(SUMMARY.read_bytes())
    verify(data, markets, combined)
    if args.cosmetics:
        require(data == retail(args.cosmetics))
    if args.market:
        require(markets == market_results())
    for label, r in combined["comparisons"].items():
        print(
            label,
            r["counts"]["opportunities"],
            {name: r["results"]["first"][name][2] for name in ORDERS},
        )


if __name__ == "__main__":
    main()

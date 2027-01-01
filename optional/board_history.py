"""Previous-month ranked pages versus personal and operator batches. Aggregate only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

from optional import pool_interest as source
from optional.turns_interest import MONTHS as FOLLOW

REPORT = source.REPORT.with_name("board-history.json")
MONTHS = {"2019-Oct": source.SOURCES["cosmetics"][1], **FOLLOW}
WIDTH = 100


def require(ok):
    if not ok:
        raise ValueError("Inconsistent board evidence")


def rank(scores, size=WIDTH):
    return tuple(sorted(scores, key=lambda k: (-scores[k], k))[:size])


def delivered(price, fee):
    return price + (fee if price < 2000 else 0)


def aggregate(path, month):
    """Ranks do not depend on the future cohort, price schedule or outcomes."""
    with path.open("rb") as handle:
        require(hashlib.file_digest(handle, "sha256").hexdigest() == MONTHS[month])
    window = source.new_panel()
    users, prices, recent, _ = window
    views = Counter()
    rows = used = 0
    with gzip.open(path, "rt", encoding="utf8", newline="") as raw:
        reader = csv.reader(raw)
        require(next(reader) == source.HEADER.split(","))
        for stamp, event, code, _, _, _, raw_price, user, _ in reader:
            rows += 1
            day = int(stamp[8:10]) - 2
            if not 0 <= day < 28:
                continue
            used += 1
            sku = int(code)
            if event == "view":
                views[sku] += 1
            source.collect(window, day, event, sku, int(user), raw_price)
    interest = []
    solo = Counter()
    for owner, items in users.items():
        enrolled = []
        for sku, mask in items.items():
            days = mask & source.DAYS
            if days.bit_count() < 2 or mask & source.PURCHASE:
                continue
            reference = prices[days.bit_length() - 1][sku]
            if reference:
                enrolled.append((sku, reference))
        if len(enrolled) == 1:
            solo[enrolled[0][0]] += 1
        if enrolled:
            interest.append((source.assignment("cosmetics", owner)[0], enrolled))
    rankings = {
        "previous": rank(views),
        "single": rank(solo),
        "number": tuple(sorted(views)[:WIDTH]),
        "recent": rank(recent),
    }
    require(all(len(r) == WIDTH for r in rankings.values()))
    rankings["thousand"] = rank(views, 1000)
    rankings["five_thousand"] = rank(views, 5000)
    meta = {
        "file": month + ".csv.gz",
        "sha256": MONTHS[month],
        "rows": rows,
        "used": used,
        "viewed_items": len(views),
        "views": sum(views.values()),
        "top_views": sum(views[p] for p in rankings["previous"]),
    }
    return rankings, meta, interest, prices[14:]


def schedules(interest, prices, fee):
    schedules = []
    for draw, enrolled in interest:
        tasks = []
        for sku, initial in enrolled:
            budget = delivered(initial, fee) * 95 // 100
            first = next(
                (
                    i
                    for i, d in enumerate(prices, 1)
                    if d.get(sku) and delivered(d[sku], fee) <= budget
                ),
                None,
            )
            tasks.append((sku, budget, first))
        schedules.append((draw, tasks))
    return schedules


FIELDS = (
    "users",
    "watches",
    "personal",
    "unknown",
    "no_view",
    "unit_under",
    "hits",
    "members",
    "covered",
    "any_board",
    "all_members",
    "all_usable",
    "all_rows",
    "all_fallback",
    "mixed_fallback",
    "listed_hits",
    "all_hits",
    "distinct",
    "unique_covered",
    "available_slots",
    "top_ten",
    "unusable_slots",
    "all_pages",
    "mixed_pages",
)
GROUPS = ("one", "two_to_five", "six_plus")


def measure(scheduled, prices, ranking, rate):
    size = len(ranking)
    require(size > 0 and size % WIDTH == 0 and len(set(ranking)) == size)
    slots = {sku: i // WIDTH for i, sku in enumerate(ranking)}
    board = set(ranking)
    head = set(ranking[:10])
    active = [items for draw, items in scheduled if draw < rate]
    demand = Counter()
    candidates = Counter()
    groups = {name: [0, 0, 0] for name in GROUPS}
    plans = Counter(
        people=len(active), enrolled=0, any_member=0, all_members=0, entirely_usable=0
    )
    days = [Counter() for _ in prices]
    unique = [set() for _ in prices]
    for items in active:
        n = len(items)
        members = sum(p in board for p, _, _ in items)
        plans["enrolled"] += n
        plans["any_member"] += members > 0
        plans["all_members"] += members == n
        segment = groups["one" if n == 1 else "two_to_five" if n <= 5 else "six_plus"]
        segment[0] += 1
        segment[1] += members > 0
        segment[2] += members == n
        complete = True
        for j, catalog in enumerate(prices, 1):
            total = in_board = covered = first = on_board = 0
            row = days[j - 1]
            pages = set()
            for sku, budget, stop in items:
                if stop and j > stop:
                    continue
                amount = catalog.get(sku)
                unique[j - 1].add(sku)
                demand[sku] += 1
                total += 1
                if not amount:
                    row["unknown"] += 1
                    row["no_view"] += amount is None
                elif amount <= budget:
                    row["unit_under"] += 1
                if stop == j:
                    candidates[sku] += 1
                    first += 1
                if sku in board:
                    in_board += 1
                    pages.add(slots[sku])
                    covered += bool(amount)
                    on_board += stop == j
                    row["top_ten"] += sku in head
            if not total:
                break
            full = total == covered
            complete = complete and full
            row["users"] += 1
            row["watches"] += total
            row["personal"] += source.batches(total)
            row["hits"] += first
            row["members"] += in_board
            row["covered"] += covered
            row["any_board"] += bool(in_board)
            row["all_members"] += in_board == total
            row["all_pages"] += len(pages) if in_board == total else 0
            row["mixed_pages"] += len(pages)
            row["all_usable"] += full
            row["all_rows"] += total if full else 0
            row["all_fallback"] += 0 if full else source.batches(total)
            row["mixed_fallback"] += source.batches(total - covered)
            row["listed_hits"] += on_board
            row["all_hits"] += first if full else 0
        plans["entirely_usable"] += complete
    for day, seen, catalog in zip(days, unique, prices, strict=True):
        available = {sku for sku in board if catalog.get(sku)}
        day.update(
            distinct=len(seen),
            unique_covered=len(seen & available),
            available_slots=len(available),
            unusable_slots=size - len(available),
        )
    plans.update(
        demand_upper=sum(v for _, v in demand.most_common(size)),
        hit_upper=sum(v for _, v in candidates.most_common(size)),
    )
    return {
        "initial": dict(plans),
        "sizes": groups,
        "days": [[row[k] for k in FIELDS] for row in days],
    }


VARIANTS = {
    "main": ("previous", 10, 250),
    "thousand": ("thousand", 10, 250),
    "five_thousand": ("five_thousand", 10, 250),
    "one_percent": ("previous", 1, 250),
    "everyone": ("previous", 100, 250),
    "free": ("previous", 10, 0),
    "single": ("single", 10, 250),
    "number": ("number", 10, 250),
    "recent": ("recent", 10, 250),
}


def run(folder):
    archives = {}
    rounds = {}
    previous = None
    for month in MONTHS:
        ranks, meta, interest, prices = aggregate(folder / (month + ".csv.gz"), month)
        print(month, meta["rows"], flush=True)
        archives[month] = meta
        if previous is not None:
            variants = {}
            for fee in (250, 0):
                tasks = schedules(interest, prices, fee)
                for key, (kind, rate, cost) in VARIANTS.items():
                    if cost == fee:
                        ranking = (ranks if kind == "recent" else previous)[kind]
                        variants[key] = measure(tasks, prices, ranking, rate)
            rounds[month] = {
                "panels": variants,
                "rank_overlap": len(set(previous["previous"]) & set(ranks["previous"])),
            }
        previous = ranks
    data = {"sources": archives, "columns": list(FIELDS), "months": rounds}
    data["summary"] = summary(data)
    verify(data)
    return data


def summarize(panels):
    """Cost model computed entirely from the aggregate, identifier-free ledger."""
    initial = Counter()
    portfolio = {name: [0, 0, 0] for name in GROUPS}
    rows = Counter()
    for panel in panels:
        initial.update(panel["initial"])
        for name, group in panel["sizes"].items():
            portfolio[name] = [
                x + y for x, y in zip(portfolio[name], group, strict=True)
            ]
        for values in panel["days"]:
            r = dict(zip(FIELDS, values, strict=True))
            rows.update(r)
            count = (r["available_slots"] + r["unusable_slots"]) // WIDTH
            rows["generations"] += count
            rows["blind"] += count * r["users"]
            rows["operator_batches"] += source.batches(r["distinct"])
            rows["operator_residual"] += source.batches(
                r["distinct"] - r["unique_covered"]
            )
            if not r["unusable_slots"]:
                rows["publishable"] += 1
                rows["strict_mix_saves"] += r["personal"] - r["mixed_fallback"]
    generation = rows["generations"]
    common = initial["enrolled"] + rows["hits"]
    routes = {}
    for route, full in (("all", True), ("mixed", False)):
        regular = rows["all_fallback" if full else "mixed_fallback"]
        downloads = rows["all_pages" if full else "mixed_pages"]
        avoided = rows["all_rows" if full else "covered"]
        regular_rows = rows["watches"] - avoided
        routes[route] = {
            "fixed_downloads": downloads,
            "custom_get": regular,
            "replaced_get": rows["personal"] - regular,
            "replaced_rows": avoided,
            "offline_hits": rows["all_hits" if full else "listed_hits"],
            "custom_rows": regular_rows,
            "delivered_rows": regular_rows + WIDTH * downloads,
            "unused_download_rows": WIDTH * downloads - avoided,
            "client_get": downloads + regular,
            "origin_with_generation": generation + regular,
            "origin_registration_and_check": generation + regular + common,
            "blind_client_get": rows["blind"] + regular,
        }
    totals = {
        "users": rows["users"],
        "watches": rows["watches"],
        "personal_get": rows["personal"],
        "operator_get": rows["operator_batches"],
        "operator_unique_rows": rows["distinct"],
        "operator_fixed_origin": rows["operator_residual"] + generation,
        "operator_fixed_rows": rows["distinct"]
        - rows["unique_covered"]
        + generation * WIDTH,
        "operator_covered": rows["unique_covered"],
        "personal_registration_and_check": rows["personal"] + common,
        "operator_registration_and_check": rows["operator_batches"] + common,
        "fixed_daily_generations": generation,
        "available": rows["available_slots"],
        "available_all_days": rows["publishable"],
        "strict_mix_replaced_get": rows["strict_mix_saves"],
        "roster_only": rows["members"],
        "all_known_user_days": rows["all_usable"],
        "roster_head_10": rows["top_ten"],
        "unknown": rows["unknown"],
        "no_view": rows["no_view"],
        "price_under": rows["unit_under"],
        "follow_up": rows["hits"],
    }
    return {"enrollment": dict(initial), "size": portfolio, "costs": totals, **routes}


def verify_panel(panel, count=1):
    info = panel["initial"]
    require(set(panel) == {"initial", "days", "sizes"})
    require(
        set(info)
        == {
            "people",
            "enrolled",
            "any_member",
            "all_members",
            "entirely_usable",
            "demand_upper",
            "hit_upper",
        }
    )
    require(len(panel["days"]) == 14 and set(panel["sizes"]) == set(GROUPS))
    require(all(type(value) is int and value >= 0 for value in info.values()))
    require(
        0
        <= info["entirely_usable"]
        <= info["all_members"]
        <= info["any_member"]
        <= info["people"]
        <= info["enrolled"]
    )
    require(
        all(len(x) == 3 and 0 <= x[2] <= x[1] <= x[0] for x in panel["sizes"].values())
    )
    require(
        [sum(col) for col in zip(*panel["sizes"].values(), strict=True)]
        == [info[k] for k in ("people", "any_member", "all_members")]
    )
    active = info["enrolled"]
    people = info["people"]
    known = matched = 0
    demand = hits = 0
    for day, values in enumerate(panel["days"]):
        require(all(type(n) is int and n >= 0 for n in values))
        r = Counter(dict(zip(FIELDS, values, strict=True)))
        require(
            r["watches"] == active
            and r["users"] <= people
            and (r["users"] == people or day > 0)
        )
        if not day:
            require(
                r["all_members"] == info["all_members"]
                and r["any_board"] == info["any_member"]
            )
        require(r["users"] <= r["personal"] <= active and r["distinct"] <= active)
        require(r["all_usable"] <= r["all_members"] <= r["any_board"] <= r["users"])
        require(
            r["all_rows"] <= r["covered"] <= r["members"] <= active
            and r["top_ten"] <= r["members"]
        )
        require(
            r["all_hits"]
            <= r["listed_hits"]
            <= r["hits"]
            <= r["unit_under"]
            <= active - r["unknown"]
        )
        require(
            r["no_view"] <= r["unknown"] and r["members"] - r["covered"] <= r["unknown"]
        )
        require(r["available_slots"] + r["unusable_slots"] == WIDTH * count)
        require(
            r["unique_covered"]
            <= min(r["distinct"], r["available_slots"], r["covered"])
        )
        require(
            r["users"] - r["all_usable"]
            <= r["mixed_fallback"]
            <= r["all_fallback"]
            <= r["personal"]
        )
        require(r["personal"] - r["mixed_fallback"] <= r["mixed_pages"])
        require(r["all_usable"] <= r["personal"] - r["all_fallback"] <= r["all_pages"])
        require(r["all_members"] <= r["all_pages"] <= r["all_members"] * count)
        require(
            r["any_board"]
            <= r["mixed_pages"]
            <= min(r["any_board"] * count, r["members"])
        )
        require(r["all_pages"] <= r["mixed_pages"])
        require(
            source.batches(r["distinct"])
            <= count + source.batches(r["distinct"] - r["unique_covered"])
        )
        require(
            r["all_usable"] >= info["entirely_usable"] - (info["people"] - r["users"])
        )
        demand += active
        hits += r["hits"]
        known += r["members"]
        matched += r["listed_hits"]
        active -= r["hits"]
        people = r["users"]
    require(
        known <= info["demand_upper"] <= demand and matched <= info["hit_upper"] <= hits
    )


def summary(data):
    return {
        k: summarize([v["panels"][k] for v in data["months"].values()])
        for k in VARIANTS
    }


def verify(data):
    require(set(data) == {"sources", "columns", "months", "summary"})
    require(data["columns"] == list(FIELDS) and list(data["sources"]) == list(MONTHS))
    require(list(data["months"]) == list(MONTHS)[1:])
    for m, expected in MONTHS.items():
        meta = data["sources"][m]
        require(
            set(meta)
            == {"file", "sha256", "rows", "used", "views", "viewed_items", "top_views"}
        )
        require(WIDTH < meta["viewed_items"] <= meta["views"])
        require(meta["sha256"] == expected and meta["file"] == m + ".csv.gz")
        require(0 < meta["top_views"] < meta["views"] <= meta["used"] <= meta["rows"])
    for period in data["months"].values():
        require(set(period) == {"rank_overlap", "panels"})
        require(0 <= period["rank_overlap"] <= WIDTH)
        panels = period["panels"]
        require(set(panels) == set(VARIANTS))
        for k, panel in panels.items():
            verify_panel(panel, {"thousand": 10, "five_thousand": 50}.get(k, 1))
        for k in ("number", "single", "recent", "thousand", "five_thousand"):
            for x, y in zip(panels["main"]["days"], panels[k]["days"], strict=True):
                require(x[:7] == y[:7])
        # Increasing a prefix preserves the identity of its first ten entries.
        for columns in zip(
            *(panels[k]["days"] for k in ("main", "thousand", "five_thousand")),
            strict=True,
        ):
            for key in ("distinct", "top_ten"):
                require(len({values[FIELDS.index(key)] for values in columns}) == 1)
            for key in (
                "members",
                "covered",
                "all_members",
                "any_board",
                "all_usable",
                "all_rows",
                "listed_hits",
                "all_hits",
                "unique_covered",
                "all_pages",
                "mixed_pages",
            ):
                x, y, z = (values[FIELDS.index(key)] for values in columns)
                require(x <= y <= z)
        require(
            panels["one_percent"]["initial"]["people"]
            <= panels["main"]["initial"]["people"]
            <= panels["everyone"]["initial"]["people"]
        )
        require(
            panels["main"]["initial"]["enrolled"]
            == panels["free"]["initial"]["enrolled"]
        )
    require(data["summary"] == summary(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archives",
        type=Path,
        help="Also replay and compare local REES46 cosmetics .csv.gz files",
    )
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes())
    verify(data)
    if args.archives:
        require(run(args.archives) == data)
    print(json.dumps(data["summary"]["main"], indent=2))


if __name__ == "__main__":
    main()

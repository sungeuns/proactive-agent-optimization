"""Follow two-to-four product cohorts in the pinned daily promotion archive."""

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_flock_history as f
from . import lantern_history as source

r = f.r
OUT = f.OUT.with_name("lantern-tide-history.json")
PLAN = f.PLAN.with_name("lantern-tide-history-plan.ko.md")
PIN = "8ba42d5befa8eda0b8f159d976d7d877a2d86591a0563dd0c83475786232f90f"
DAY = timedelta(days=1)
FLAGS = (
    "item_min_qty",
    "offer_min_qty",
    "allow_multiple",
    "discount_type",
    "reward_type",
    "item_amount",
    "item_rate",
    "minimum_spend",
    "max_qty",
    "weighted",
    "coupon",
    "offer_reward_type",
    "offer_amount",
    "offer_rate",
)
FIELDS = ("existing", "size", "days_to_end_capped_8", *FLAGS, "follow")
FOLLOW = ("linked", "eligible", "same", "continuous")


def sources():
    return {
        path.name: r.w.digest(path)
        for path in (
            PLAN,
            f.OUT,
            *(Path(m.__file__) for m in (f, r, r.b, r.b.e, source)),
        )
    }


def quantity(value):
    n = source.numeric(value)
    if n is not None:
        if n < 1:
            return "fraction" if n else "zero"
        return "one" if n == 1 else "multi"
    return source.category(value)


def rate(value):
    """Separate signs and literal percent suffixes without interpreting the rate."""
    if not isinstance(value, str):
        return source.category(value)
    n = source.numeric(value.removeprefix("-").removesuffix("%"))
    if n is None:
        return source.category(value)
    sign = "zero" if not n else "negative" if value.startswith("-") else "positive"
    return sign + ("_pct" if value.endswith("%") else "")


def marker(value):
    n = source.numeric(value)
    if n is None:
        return source.category(value)
    return str(int(n)) if n <= 99 and n == int(n) else "other"


def profile(body):
    """Compare wrapper and common item terms without unrelated members."""
    outer, by_code, same = r.b.own(body)
    require(same)
    text = next(iter(by_code.values()))[0]
    item = json.loads(text, object_pairs_hook=unique)
    row = body[2]
    group = (
        json.loads(row["groups"], object_pairs_hook=unique).get("group", {})
        if "groups" in row
        else {}
    )
    flags = [
        quantity(item.get("minqty")),
        quantity(row.get("minqty")),
        marker(row.get("allowmultiplediscounts")),
        marker(group.get("discounttype", row.get("discounttype"))),
        marker(item.get("rewardtype")),
        source.category(item.get("discountedprice")),
        rate(item.get("discountrate")),
        source.category(group.get("minpurchaseamount", row.get("minpurchaseamount"))),
        source.category(item.get("maxqty", row.get("maxqty"))),
        marker(item.get("bisweighted", row.get("isweightedpromo"))),
        marker(source.nested(row, "additionalrestrictions", "additionaliscoupon")),
        marker(row.get("rewardtype")),
        source.category(row.get("discountedprice")),
        rate(row.get("discountrate")),
    ]
    return (outer, text), flags


@dataclass
class Track:
    branch: tuple
    pid: str
    codes: set
    terms: tuple
    continuous: set
    row: list

    def step(self, state, bodies):
        linked = self.codes & state.members.get(self.pid, set())
        eligible = linked - state.multiple if self.pid in state.uniform else set()
        same = (
            eligible
            if eligible and profile(bodies[self.pid])[0] == self.terms
            else set()
        )
        self.continuous.intersection_update(same)
        self.row[-1].append(
            [len(linked), len(eligible), len(same), len(self.continuous)]
        )


def start_tracks(branch, prior, now, bodies):
    require(now.day == prior.day + DAY)
    grouped = defaultdict(set)
    for pid, sku in r.additions(prior, now):
        if pid in now.uniform and sku not in now.multiple:
            grouped[pid].add(sku)
    require(
        {(pid, c) for pid, codes in grouped.items() for c in codes}
        == set(f.inverse([prior, now]))
    )
    for pid, codes in grouped.items():
        if 2 <= len(codes) <= 4:
            terms, flags = profile(bodies[pid])
            left = (date.fromisoformat(bodies[pid][1]) - now.day).days
            require(left >= 1)
            row = [int(pid in prior.members), len(codes), min(8, left), *flags, []]
            yield Track(branch, pid, codes, terms, codes.copy(), row)


def replay(seller, files):
    selected = {}
    for version in r.w.h.VERSIONS:
        name = f"{seller}-{version}.csv"
        require(r.w.digest(r.w.h.FOLDER / name) == files[name]["sha256"])
        selected[files[name]["day"]] = name
    days, prior, pending = {}, {}, []
    last = None
    for stamp, name in sorted(selected.items()):
        day, batches = r.b.e.snapshot(r.w.h.FOLDER / name, files[name])
        require(str(day) == stamp)
        now = {branch: r.reduce_state(day, s) for branch, s in batches.items()}
        if last is None or day != last + DAY:
            prior, pending = {}, []
        continued = []
        for group in pending:
            if group.branch not in now:
                continue
            group.step(now[group.branch], batches[group.branch][2])
            if len(group.row[-1]) < 7:
                continued.append(group)
        found = [
            group
            for branch in prior.keys() & now.keys()
            for group in start_tracks(
                branch, prior[branch], now[branch], batches[branch][2]
            )
        ]
        days[stamp] = [group.row for group in found]
        pending = continued + found
        prior, last = now, day
        del batches
    return {stamp: sorted(rows) for stamp, rows in days.items() if rows}


def tally(rows):
    return [len(rows), sum(row[1] for row in rows)]


def columns(rows):
    counts = {}
    for key in ("size", "existing", *FLAGS):
        parts = defaultdict(list)
        for row in rows:
            parts[str(row[FIELDS.index(key)])].append(row)
        counts[key] = {label: tally(part) for label, part in parts.items()}
    return counts


def horizon(rows, lag):
    observed = [row for row in rows if len(row[-1]) >= lag]
    result = {
        "observed": tally(observed),
        "deadline_all": tally([row for row in rows if row[2] <= lag]),
        "deadline_observed": tally([row for row in observed if row[2] <= lag]),
    }
    for i, name in enumerate(FOLLOW):
        kept = [(row[1], row[-1][lag - 1][i]) for row in observed]
        result[name] = [
            sum(n == k for n, k in kept),
            sum(k > 0 for n, k in kept),
            sum(k for n, k in kept),
        ]
    return result


def summary(days, last):
    rows = [row for day in days.values() for row in day]
    full = [row for row in rows if len(row[-1]) == 7]
    outcomes = {}
    for lag in range(1, 8):
        data = horizon(rows, lag)
        tail = [
            row
            for stamp, group in days.items()
            if date.fromisoformat(stamp) + lag * DAY > last
            for row in group
        ]
        data["past_end"] = tally(tail)
        data["missing_branch"] = [
            a - b - c
            for a, b, c in zip(
                tally(rows), data["observed"], data["past_end"], strict=True
            )
        ]
        require(min(data["missing_branch"]) >= 0)
        outcomes[str(lag)] = data
    return {
        "cohort": tally(rows),
        "fields": columns(rows),
        "delays": outcomes,
        "balanced": {str(k): horizon(full, k) for k in range(1, 8)},
    }


def combine(sellers, last):
    days = defaultdict(list)
    reports = {}
    for seller, calendar in sellers.items():
        reports[seller] = summary(calendar, last)
        for stamp, rows in calendar.items():
            days[stamp].extend(rows)
    reports["combined"] = summary(days, last)
    return reports


def gather():
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {
        seller: replay(seller, manifest[seller]["files"]) for seller in r.w.h.SELLERS
    }
    dates = {
        max(entry["day"] for entry in block["files"].values())
        for block in manifest.values()
    }
    (last,) = dates
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "last": last,
        "fields": list(FIELDS),
        "follow": list(FOLLOW),
        "counts": ["groups", "candidates"],
        "outcomes": ["all_members", "any_member", "candidates"],
        "sellers": sellers,
        "summary": combine(sellers, date.fromisoformat(last)),
    }


def verify_row(row, span):
    require(len(row) == len(FIELDS))
    existing, n, remaining, *flags, follow = row
    require(all(type(x) is int for x in row[:3]))
    require(existing in (0, 1) and 2 <= n <= 4 and 1 <= remaining <= 8)
    for name, value in zip(FLAGS, flags, strict=True):
        if name in ("item_min_qty", "offer_min_qty"):
            require(
                value
                in ("one", "multi", "fraction", "zero", "absent", "blank", "other")
            )
        elif name in ("item_rate", "offer_rate"):
            require(
                value
                in (
                    *source.CATEGORIES,
                    "negative",
                    "negative_pct",
                    "positive_pct",
                    "zero_pct",
                )
            )
        elif name in ("item_amount", "offer_amount", "minimum_spend", "max_qty"):
            require(value in source.CATEGORIES)
        else:
            require(value in ("absent", "blank", "other") or marker(value) == value)
    require(len(follow) <= min(7, span))
    prior = n
    for lag, step in enumerate(follow, 1):
        require(len(step) == 4 and all(type(x) is int for x in step))
        linked, eligible, same, continuous = step
        require(0 <= continuous <= same <= eligible <= linked <= n)
        require(max(0, same + prior - n) <= continuous <= prior)
        require(same in (0, eligible))
        require(lag < remaining or same == 0)
        prior = continuous


def check(doc):
    prior = f.load()
    require(doc["sources"] == sources() and doc["license"] == prior["license"])
    require(doc["fields"] == list(FIELDS) and doc["follow"] == list(FOLLOW))
    require(
        doc["counts"] == ["groups", "candidates"]
        and doc["outcomes"] == ["all_members", "any_member", "candidates"]
    )
    sellers = doc["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    last = date.fromisoformat(doc["last"])
    for seller, days in sellers.items():
        old = prior["sellers"][seller]["1"]
        require(doc["last"] == max(old))
        expected = {}
        for stamp, previous in old.items():
            groups = sorted(
                [status, daily[0]]
                for row in previous
                for status, daily in row[-1]
                if 2 <= daily[0] <= 4
            )
            if groups:
                expected[stamp] = groups
        require(days.keys() == expected.keys())
        for stamp, rows in days.items():
            for row in rows:
                verify_row(row, (last - date.fromisoformat(stamp)).days)
            require(rows == sorted(rows))
            require([row[:2] for row in rows] == expected[stamp])
    require(doc["summary"] == combine(sellers, last))
    return doc


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = load()
    if args.replay:
        require(check(gather()) == doc)
    total = doc["summary"]["combined"]
    print("groups and candidates", total["cohort"])
    for lag, block in total["delays"].items():
        print(
            "day",
            lag,
            "past stated deadline",
            block["deadline_all"],
            "observed",
            block["observed"],
            "same conditions (all, any, items)",
            block["same"],
        )


if __name__ == "__main__":
    main()

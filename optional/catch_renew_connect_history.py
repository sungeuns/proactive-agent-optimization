"""Measure expiry-aware polling when only already-published snapshots are readable."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from heapq import heappop, heappush
from itertools import pairwise
from typing import NamedTuple

from . import catch_renew_firstlook as pc
from . import catch_renew_firstlook_grocery as grocery

PLAN = pc.ROOT / "research/catch-renew-connect-history-plan.ko.md"
OUT = pc.ROOT / "results/catch-renew-connect-history.json"
PIN = "cabcbe891e1bb38f4023d607a95eb9ac16d7f505281d74cb93143d8711fe106c"

MINUTE, HOUR, DAY = pc.LAG, pc.HOUR, pc.DAY
RETRIES = {
    "once": (0,),
    "backoff": (0, 1, 3, 7, 15, 31, 63, 127, 255, 511),
    "quarter12": tuple(range(0, 721, 15)),
    "quarter24": tuple(range(0, 1441, 15)),
    "half24": tuple(range(0, 1441, 30)),
    "nearHour24": (*range(0, 1441, 55), 1440),
}


class Sale(NamedTuple):
    number: int
    start: int
    end: int
    paid: bool


class Issue(NamedTuple):
    stamp: int
    active: list[Sale]
    starts: list[int]


def require(ok):
    if not ok:
        raise ValueError("inconsistent archived Connect replay")


def read_pc():
    market = {}
    for name, commits in pc.source().items():
        numbers = {}
        rows = []
        for posted, active, future in pc.read(name, commits)[0]:
            current = []
            for item in sorted(active, key=lambda x: x.key):
                number = numbers.setdefault(item.key, len(numbers))
                current.append(Sale(number, item.start, item.end, item.paid))
            rows.append(Issue(posted, current, sorted(x.start for x in future)))
        market[name] = rows
    return market


def decode(rows):
    issues = [
        Issue(stamp, [Sale(*item) for item in current], starts)
        for stamp, current, starts in rows
    ]
    prev = -1
    for issue in issues:
        require(prev < issue.stamp < pc.LIMIT)
        prev = issue.stamp
        require(all(v > prev for v in issue.starts))
        require(all(x.start <= prev < x.end for x in issue.active))
    return issues


def opportunities(rows, first, limit):
    eligible = {}
    for row in rows:
        if row.stamp >= limit:
            break
        for sale in row.active:
            if first <= sale.start:
                eligible.setdefault(sale.number, (sale, row.stamp))
    return eligible


def replay(
    rows,
    mode,
    policy="once",
    *,
    guard=False,
    period=0,
    phase=0,
    loss="",
    recover=False,
    residue=0,
    keep_window=False,
    first=pc.FIRST,
    limit=pc.LIMIT,
    trace=None,
):
    """A single catalog per market. Only an actual read can replace appointments."""
    posts = [r.stamp for r in rows]
    due = []
    version = -1
    retained = set()
    calls = errors = lost = 0
    notified = {}

    def add(t, owner=-1, calendar=0):
        if first <= t < limit:
            heappush(due, (t, owner, calendar))

    add(first)
    if period or guard:
        for t in range(first + phase, limit, period or DAY):
            add(t)
    if mode == "signal":
        for i, t in enumerate((t for t in posts if first < t < limit), 1):
            if loss == "signal" and i % 3 == 0:
                lost += 1
            else:
                add(t)
    if mode in ("week", "weekEnd"):
        t = first + pc.thu(first)
        while t < limit:
            for step in RETRIES[policy]:
                add(t + step * MINUTE, calendar=t)
            t = t + 1 + pc.thu(t + 1)

    while due:
        now = due[0][0]
        eligible = False
        while due and due[0][0] == now:
            _, owner, calendar = heappop(due)
            # Old appointments are invalid after a newer issue is actually read.
            if owner >= 0 and owner != version and (owner, calendar) not in retained:
                continue
            if (
                owner < 0
                and calendar
                and version >= 0
                and posts[version] >= calendar
                and not (keep_window and not rows[version].active)
            ):
                continue
            eligible = True
        if not eligible:
            continue
        calls += 1
        if trace is not None:
            trace.append(now)
        if loss == "read" and calls > 1 and (calls - 1) % 3 == residue:
            errors += 1
            if recover:
                add(now + MINUTE)
            continue
        index = bisect_right(posts, now) - 1
        if index <= version:
            continue
        row = rows[index]
        if keep_window and not row.active:
            retained.update(
                (owner, target)
                for _, owner, target in due
                if owner >= 0 and owner == version and target <= now
            )
        else:
            retained.clear()
        version = index
        done = now + MINUTE
        appointments = set()
        if mode in ("preview", "both"):
            appointments.update(row.starts)
        for item in row.active:
            if first <= item.start <= now and done < min(limit, item.end):
                notified.setdefault(item.number, done)
            if mode in ("end", "both", "weekEnd"):
                appointments.add(item.end)
        for when in appointments:
            for step in RETRIES[policy]:
                t = when + step * MINUTE
                if t > now:
                    add(t, index, when)
    scores = {
        k: 0
        for k in (
            "quarter",
            "hour",
            "sixFromStart",
            "beforeEnd",
            "paidHour",
            "paidBeforeEnd",
            "fullFollowup",
            "withdrawnInFlight",
        )
    }
    reference = opportunities(rows, first, limit)
    for key, done in notified.items():
        sale, post = reference[key]
        require(post <= done - MINUTE and done < limit and done < sale.end)
        # Scoring only. The scheduler does not see this check during its replay.
        at_delivery = rows[bisect_right(posts, done) - 1]
        if not any(x.number == key for x in at_delivery.active):
            scores["withdrawnInFlight"] += 1
            continue
        scores["fullFollowup"] += sale.end <= limit
        scores["quarter"] += done - post <= 15 * MINUTE
        scores["hour"] += done - post <= HOUR
        scores["sixFromStart"] += done - sale.start <= 6 * HOUR
        scores["beforeEnd"] += 1
        scores["paidHour"] += sale.paid and done - post <= HOUR
        scores["paidBeforeEnd"] += sale.paid
    return dict(calls=calls, errors=errors, lost=lost, **scores)


def arms(rows, loss):
    runs = {}
    for minutes in (15, 60, 360, 1440):
        runs[f"every{minutes}"] = replay(
            rows, "fixed", period=minutes * MINUTE, loss=loss
        )
    for guard in (False, True):
        suffix = "+daily" if guard else ""
        runs["signal" + suffix] = replay(rows, "signal", guard=guard, loss=loss)
        for mode in ("week", "end", "preview", "both"):
            for policy in RETRIES:
                runs[f"{mode}/{policy}{suffix}"] = replay(
                    rows, mode, policy, guard=guard, loss=loss
                )
    return runs


def gap_test(rows):
    # Counterfactual publication of an empty catalog exactly at expiry.
    stress = []
    for current, next_row in pairwise(rows):
        stress.append(current)
        if current.active:
            expires = max(s.end for s in current.active)
            if pc.FIRST <= expires < next_row.stamp:
                stress.append(Issue(expires, [], []))
    stress.append(rows[-1])
    return {
        "emptyIssues": len(stress) - len(rows),
        "strict": replay(stress, "weekEnd", "nearHour24"),
        "withDaily": replay(stress, "weekEnd", "nearHour24", guard=True),
        "window": replay(stress, "weekEnd", "nearHour24", keep_window=True),
        "signal": replay(stress, "signal"),
    }


def experiment(rows):
    ref = opportunities(rows, pc.FIRST, pc.LIMIT)
    latest = bisect_right([r.stamp for r in rows], pc.FIRST) - 1
    require(latest >= 0)
    before = [t for row in rows[latest:] for t in row.starts if t < pc.LIMIT]
    ends = [s.end for row in rows[latest:] for s in row.active if s.end < pc.LIMIT]
    costs = {
        "initialPlusIssues": len(rows) - latest,
        "previewRows": len(before),
        "previewTimes": len(set(before)),
        "endRows": len(ends),
        "endTimes": len(set(ends)),
        "startsNotEnds": len(set(before) - set(ends)),
        "offers": len(ref),
        "fullFollowup": sum(s.end <= pc.LIMIT for s, _ in ref.values()),
        "paid": sum(s.paid for s, _ in ref.values()),
        "lateOverSixHours": sum(
            post + MINUTE > s.start + 6 * HOUR for s, post in ref.values()
        ),
    }
    summary = {}
    for period in (15, 60, 360, 1440):
        runs = [
            replay(rows, "fixed", period=period * MINUTE, phase=p * MINUTE)
            for p in range(0, period, 15)
        ]
        summary[str(period)] = {}
        for k in ("hour", "quarter", "calls", "beforeEnd", "sixFromStart"):
            vals = [r[k] for r in runs]
            summary[str(period)][k] = [
                min(vals),
                round(sum(vals) / len(vals), 3),
                max(vals),
            ]
    tests = {k: arms(rows, loss) for k, loss in (("base", ""), ("readLoss", "read"))}
    tests["signalLoss"] = {
        k: replay(rows, "signal", guard=guard, loss="signal")
        for k, guard in (("signal", False), ("signal+daily", True))
    }
    exploratory = {}
    for mode, period in (
        ("signal", 0),
        ("week", 0),
        ("end", 0),
        ("weekEnd", 0),
        ("fixed", 15),
        ("fixed", 60),
        ("fixed", 1440),
    ):
        setup = {"mode": mode, "period": period * MINUTE, "policy": "nearHour24"}
        label = f"every{period}" if period else mode
        exploratory[label] = {
            "base": replay(rows, **setup),
            "threeLossPositions": [
                replay(rows, **setup, loss="read", residue=i, recover=True)
                for i in range(3)
            ],
        }
    return {
        "emptyStress": gap_test(rows),
        "exploratory": exploratory,
        "seller": costs,
        "phases": summary,
        **tests,
    }


class Label(NamedTuple):
    name: str
    brand: str
    unit: str
    begin: date
    end: date
    price: int
    old: int | None
    note: str
    link: str

    @property
    def key(self):
        return self.name, self.brand, self.unit

    @property
    def terms(self):
        return self.begin, self.end, self.price, self.old, self.note

    @property
    def simple(self):
        return not self.note and self.old is not None and self.old > self.price


def labels(raw):
    totals = Counter()
    valid = []
    links = defaultdict(set)
    for row in raw:
        totals["rows"] += 1
        links[grocery.clean(row["url"])].add(
            tuple(grocery.clean(row[k]) for k in ("name", "brand", "unit"))
        )
        try:
            start = date.fromisoformat(row["valid_from"])
            end = date.fromisoformat(row["valid_to"])
        except (TypeError, ValueError):
            totals["invalidDates"] += 1
            continue
        if end < start:
            totals["invalidDates"] += 1
            continue
        name = grocery.clean(row["name"])
        if not name:
            totals["blankName"] += 1
            continue
        old = grocery.cents(row["old_price_eur"])
        price = grocery.cents(row["price_eur"])
        if price is None or (row["old_price_eur"] is not None and old is None):
            totals["invalidPrice"] += 1
            continue
        valid.append(
            Label(
                name,
                grocery.clean(row["brand"]),
                grocery.clean(row["unit"]),
                start,
                end,
                price,
                old,
                grocery.clean(row["note"]),
                grocery.clean(row["url"]),
            )
        )
    return valid, links, dict(totals)


def select(rows, day, starts):
    groups = defaultdict(list)
    for item in rows:
        if item.begin == day or (not starts and item.begin < day <= item.end):
            groups[item.key].append(item)
    single = {k: g[0] for k, g in groups.items() if len(g) == 1}
    return single, {
        "unique": len(single),
        "ambiguousRows": sum(len(g) for g in groups.values() if len(g) > 1),
        "missingUnit": sum(not v.unit for v in single.values()),
        "withNote": sum(bool(v.note) for v in single.values()),
        "discountNoNote": sum(v.simple for v in single.values()),
    }


def basket(eve, morning, monday):
    early, links0, n0 = labels(eve)
    late, links1, n1 = labels(morning)
    watch, a = select(early, monday - timedelta(days=1), False)
    planned, b = select(early, monday, True)
    live, c = select(late, monday, True)
    all_active, _ = select(late, monday, False)
    simple = {k: v for k, v in live.items() if v.simple}
    leads = {k: v for k, v in planned.items() if v.simple}
    counts = Counter()
    for k, offer in simple.items():
        prior = watch.get(k)
        lead = leads.get(k)
        exact = lead is not None and offer.terms == lead.terms
        link = bool(offer.link) and links0[offer.link] == links1[offer.link] == {k}
        same_link = bool(exact and link and offer.link == lead.link)
        cheaper = prior is not None and offer.price < prior.price
        # Preserve only the joint counts. A preview never creates an existing watch.
        flags = (
            bool(offer.unit),
            exact,
            same_link,
            prior is not None,
            cheaper,
            k in all_active,
            bool(
                prior
                and cheaper
                and link
                and offer.link == prior.link
                and not prior.note
            ),
        )
        counts["".join(str(int(v)) for v in flags)] += 1
    return {
        "eve": n0,
        "morning": n1,
        "watch": a,
        "preview": b,
        "new": c,
        "plannedWithoutSameTerms": sum(
            k not in simple or v.terms != simple[k].terms for k, v in leads.items()
        ),
        "joint": dict(counts),
    }


def read_shop():
    weeks = []
    for week in grocery.frozen()["weeks"]:
        snapshots = []
        for row in week["snapshots"]:
            raw = (grocery.DATA / (row["revision"] + ".json")).read_bytes()
            require(sha256(raw).hexdigest() == row["sha256"])
            snapshots.append(json.loads(raw, parse_float=Decimal))
        monday = date.fromisoformat(week["day"])
        stores = {}
        require(len(snapshots) == 2)
        for store in sorted(set.union(*(set(s["status"]) for s in snapshots))):
            offers = [
                [r for r in s["offers"] if r["store"] == store] for s in snapshots
            ]
            item = basket(*offers, monday)
            item["collected"] = [
                s["status"][store] == f"ok, {len(data)} offers"
                for s, data in zip(snapshots, offers)
            ]
            stores[store] = item
        weeks.append({"day": week["day"], "stores": stores})
    return weeks


def grocery_summary(stores):
    summary = Counter()
    for shop in stores.values():
        require(
            sum(n for bits, n in shop["joint"].items() if bits[1] == "1")
            + shop["plannedWithoutSameTerms"]
            == shop["preview"]["discountNoNote"]
        )
        summary.update(
            watched=shop["watch"]["unique"],
            announced=shop["preview"]["discountNoNote"],
            unconfirmedPreview=shop["plannedWithoutSameTerms"],
        )
        require(sum(shop["joint"].values()) == shop["new"]["discountNoNote"])
        for flags, number in shop["joint"].items():
            unit, planned, linked, watched, drop, unique, prior_link = map(int, flags)
            require(
                set(flags) <= {"1", "0"}
                and linked <= planned
                and prior_link <= drop <= watched
            )
            summary.update(
                new=number,
                exact=planned * number,
                withUnit=unit * number,
                exactUnit=planned * unit * number,
                exactUniqueURL=linked * number,
                watchedNew=watched * number,
                watchedPlanned=watched * planned * number,
                cheaper=drop * number,
                cheaperPlanned=drop * planned * number,
                unambiguousToday=unique * number,
                strictDrop=prior_link * unit * unique * number,
            )
    return dict(summary)


def extract():
    return {"pc": read_pc(), "markets": read_shop()}


def analyze(data):
    return {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "sources": [pc.SOURCE_PIN, grocery.PIN],
        "pc": {name: experiment(decode(rows)) for name, rows in data["pc"].items()},
        "grocery": {
            week["day"]: grocery_summary(week["stores"]) for week in data["markets"]
        },
    }


def frozen(raw=False):
    body = OUT.read_bytes()
    require(sha256(body).hexdigest() == PIN)
    snapshot = json.loads(body)
    if raw:
        require(json.loads(json.dumps(extract())) == snapshot["data"])
    require(snapshot["results"] == analyze(snapshot["data"]))
    return snapshot["results"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="also verify local source archives"
    )
    results = frozen(parser.parse_args().raw)
    for market, result in results["pc"].items():
        for method in ("every60", "week", "end", "weekEnd", "signal"):
            test = result["exploratory"][method]["base"]
            print(
                market,
                method,
                test["calls"],
                test["hour"],
                "/",
                result["seller"]["offers"],
            )
    print(json.dumps(results["grocery"], sort_keys=True))

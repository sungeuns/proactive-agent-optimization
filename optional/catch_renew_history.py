"""Compare observed PromoFull identifiers on the existing sample. Research only."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from typing import NamedTuple

from . import catch_seen_history as source

ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-renew-history.json"
PLAN_ID = "c232648678e5b3f542e238f342a2206f699026e30491e78d2ef448b2c631c5ab"
PIN = "0addafb179ae9210482246c5631958182927442add434bc9e9576fcdc2128245"
CREDIT = source.CREDIT | {
    "changes": "Aggregate identifier comparisons and group-size counts. No original prices, promotion, branch or product identifiers. Non-commercial research only."
}
encode = source.encode


def need(condition):
    if not condition:
        raise ValueError("Promotion attribution evidence mismatch")


def pinned():
    need(source.clock.digest(PLAN) == PLAN_ID)
    prior = json.loads(source.FILE.read_bytes())
    need(hashlib.sha256(encode(prior)).hexdigest() == source.PIN)
    return prior


class Offer(NamedTuple):
    cost: int
    number: str
    start: int
    end: int


def stamp(value):
    return date.fromisoformat(value).toordinal()


def tracked(label, files, block):
    histories = {}
    anchor = stamp(files[0][1]["day"])
    counts = Counter()
    for t, (path, meta) in enumerate(files):
        need(path.stat().st_size == meta["bytes"])
        stores, all_items = source.clock.snapshot(path, meta)
        today = meta["day"]
        current = {}
        multiple = set()
        for key, options in all_items.items():
            rows = [r for r in options if today < r[-1]]
            if len(rows) > 1:
                multiple.add(key)
            elif rows:
                current[key] = rows[0]
        counts.update(unique=len(current), ambiguous=len(multiple))
        if t == 0:
            groups = source.interests(current)
            histories = {k: [] for keys in groups for k in keys}
            counts.update(enrolled=len(current), branches=len({k[:2] for k in current}))
        for key, pathway in histories.items():
            if key in current:
                amount, number, start, end = current[key]
                need(number and start <= today < end)
                record = Offer(amount, number, stamp(start), stamp(end))
            else:
                record = -3 if key in multiple else -2 if key[:2] in stores else -1
            pathway.append(record)
    rebuilt = []
    for keys in groups:
        pages = []
        for page in zip(*(histories[k] for k in keys), strict=True):
            pages.append(
                [
                    (o.cost, o.start - anchor, o.end - anchor)
                    if isinstance(o, Offer)
                    else (o,)
                    for o in page
                ]
            )
        rebuilt.append(source.normalize(pages))
    need(dict(counts) == block["audit"] and sorted(rebuilt) == block["groups"])
    print("Matched", label, file=sys.stderr, flush=True)
    return histories


def collect():
    prior = pinned()
    return {k: tracked(k, v, prior["blocks"][k]) for k, v in source.sources().items()}


class Signals(NamedTuple):
    day: int
    observed_delay: int
    equal_base: bool
    previous_price: int
    previous_number: str
    same_as_base: bool
    same_as_checked: bool
    previous_was_checked_number: bool
    previous_was_checked_start: bool
    previous_start_change: int
    previous_end_change: int
    new_start_minus_end: int
    first_minus_end: int
    first_minus_checked_end: int
    calendar_gap: int
    missing_store: int
    missing_item: int
    ambiguous: int
    previous_over: bool
    expiry_found: bool
    change_found: bool
    combined_found: bool
    multiple_numbers: bool


class Event(NamedTuple):
    label: str
    key: tuple
    offer: Offer
    signal: Signals


def sign(delta):
    return (delta > 0) - (delta < 0)


def compare(days, path):
    """Unbounded per-edition reads. Decisions use only the previous cache and current price."""
    anchor = days[0]
    base = path[0]
    need(isinstance(base, tuple) and len(base) == 4)
    checked = combined = base
    seen_numbers = {base.number}
    previous = 0
    visible = base.cost
    events = {}
    selected = defaultdict(set)
    numbers = defaultdict(set)
    costs = Counter(all=0, change=0, expiry=0, combined=0)
    for i, current in enumerate(path[1:], 1):
        if isinstance(current, int):
            visible = None
            continue
        now = days[i]
        if current.cost <= base.cost:
            price_change = current.cost != visible
            deadline = checked.end <= now or current.cost != checked.cost
            both = price_change or combined.end <= now or current.cost != combined.cost
            key = (current.cost, current.start, current.end)
            costs.update(
                all=1,
                change=int(price_change),
                expiry=int(deadline),
                combined=int(both),
            )
            if current.start > anchor:
                numbers[key].add(current.number)
                if key not in events:
                    old = path[previous]
                    gaps = path[previous + 1 : i]
                    kind = (
                        "same"
                        if old.number == current.number
                        else "returned"
                        if current.number in seen_numbers
                        else "first"
                    )
                    features = Signals(
                        now - anchor,
                        now - current.start,
                        current.cost == base.cost,
                        sign(current.cost - old.cost),
                        kind,
                        current.number == base.number,
                        current.number == checked.number,
                        old.number == checked.number,
                        old.start == checked.start,
                        sign(current.start - old.start),
                        sign(current.end - old.end),
                        current.start - old.end,
                        now - old.end,
                        now - checked.end,
                        now - days[previous] - (i - previous),
                        gaps.count(-1),
                        gaps.count(-2),
                        gaps.count(-3),
                        old.cost > base.cost,
                        False,
                        False,
                        False,
                        False,
                    )
                    events[key] = (current, features)
                for name, yes in (
                    ("expiry", deadline),
                    ("change", price_change),
                    ("combined", both),
                ):
                    if yes:
                        selected[name].add(key)
            if deadline:
                checked = current
            if both:
                combined = current
            visible = current.cost
        else:
            visible = None
        previous = i
        seen_numbers.add(current.number)
    return costs, [
        (
            offer,
            s._replace(
                expiry_found=k in selected["expiry"],
                change_found=k in selected["change"],
                combined_found=k in selected["combined"],
                multiple_numbers=len(numbers[k]) > 1,
            ),
        )
        for k, (offer, s) in events.items()
    ]


def dimensions(event):
    (chain, branch, sku), offer = event.key, event.offer
    exact = chain, offer.number, offer.start, offer.end
    return {
        "branch": (chain, branch),
        "sku": (chain, sku),
        "number": (chain, offer.number),
        "campaign": exact,
        "product_offer": (*exact, sku, offer.cost),
        "without_number": (chain, sku, offer.start, offer.end, offer.cost),
    }


def cohorts(label, s):
    tags = ["all", label, "equal" if s.equal_base else "lower"]
    tags.append("previous_" + s.previous_number)
    if not s.change_found:
        tags.append("change_missed")
    if not s.expiry_found:
        tags.extend(["missed", label + "_day_" + str(s.day)])
    return tags


def aggregate(traces):
    references = source.sources()
    tallies = Counter()
    counts = {}
    sizes = defaultdict(lambda: defaultdict(Counter))
    for name, block in traces.items():
        days = [stamp(meta["day"]) for _, meta in references[name]]
        audit = Counter()
        for key, path in block.items():
            need(len(path) == len(days))
            calls, records = compare(days, path)
            audit.update(calls)
            for current, s in records:
                tallies[(name, s)] += 1
                projections = dimensions(Event(name, key, current, s))
                for tag in cohorts(name, s):
                    for scope, identity in projections.items():
                        sizes[tag][scope][identity] += 1
        counts[name] = dict(audit)
    return {
        "credit": CREDIT,
        "plan": PLAN_ID,
        "sample": source.PIN,
        "checks": counts,
        "fields": list(Signals._fields),
        "counts": [[name, list(sig), n] for (name, sig), n in sorted(tallies.items())],
        "concentration": {
            tag: {
                scope: [list(v) for v in sorted(Counter(ids.values()).items())]
                for scope, ids in projections.items()
            }
            for tag, projections in sizes.items()
        },
    }


def rows(doc, tag="all"):
    for label, fields, n in doc["counts"]:
        s = Signals(*fields)
        if tag in cohorts(label, s):
            yield label, s, n


def old_metrics(records):
    """Rebuild the eligibility denominator and lag signals without any promotion IDs."""

    def omit(s):
        return s._replace(
            previous_number="same",
            same_as_base=True,
            same_as_checked=True,
            previous_was_checked_number=True,
            multiple_numbers=False,
        )

    expected, actual = Counter(), Counter()
    references = source.sources()
    checks = {}
    for name, block in pinned()["blocks"].items():
        days = [stamp(m["day"]) for _, m in references[name]]
        counts = Counter()
        for codes, series in block["groups"]:
            states = [
                Offer(cost, "anonymous", days[0] + start, days[0] + end)
                for cost, start, end in codes
            ]
            for path in zip(*series, strict=True):
                ops, observations = compare(
                    days, [states[k] if k >= 0 else k for k in path]
                )
                counts.update(ops)
                expected.update((name, omit(s)) for _, s in observations)
        checks[name] = dict(counts)
    for name, s, n in rows(records):
        actual[name, omit(s)] += n
    need(expected == actual and checks == records["checks"])


def relation(delta):
    return ("before", "at", "after")[sign(delta) + 1]


def summary(doc, tag):
    metrics = Counter()
    matrix = defaultdict(Counter)
    for _, s, n in rows(doc, tag):
        measures = {
            "targets": True,
            "same_price_base": s.equal_base,
            "same_id_base": s.same_as_base,
            "same_id_checked": s.same_as_checked,
            "prev_vs_checked_same_id": s.previous_was_checked_number,
            "prev_vs_checked_same_start": s.previous_was_checked_start,
            "prev_vs_checked_same_end": s.first_minus_end == s.first_minus_checked_end,
            "same_id_prev": s.previous_number == "same",
            "first_id": s.previous_number == "first",
            "returned_id": s.previous_number == "returned",
            "missing_store": bool(s.missing_store),
            "missing_item": bool(s.missing_item),
            "ambiguous": bool(s.ambiguous),
            "calendar_gap": bool(s.calendar_gap),
            "skipped_publications": bool(
                s.missing_item or s.missing_store or s.ambiguous
            ),
            "uninterrupted": not (
                s.missing_store or s.missing_item or s.ambiguous or s.calendar_gap
            ),
            "prev_over": s.previous_over,
            "first_on_start": s.observed_delay == 0,
            "found_expiry": s.expiry_found,
            "found_change": s.change_found,
            "found_combined": s.combined_found,
            "multiple_numbers": s.multiple_numbers,
        }
        metrics.update({k: n * int(v) for k, v in measures.items()})
        for field, value in (
            ("price", ("down", "same", "up")[s.previous_price + 1]),
            ("start_vs_prev_end", relation(s.new_start_minus_end)),
            ("first_vs_prev_end", relation(s.first_minus_end)),
            ("first_vs_checked_end", relation(s.first_minus_checked_end)),
            (
                "dates",
                ("start" if s.previous_start_change else "")
                + ("end" if s.previous_end_change else "")
                or "unchanged",
            ),
            ("publication_gap", "yes" if measures["skipped_publications"] else "no"),
            ("calendar_gap", "yes" if s.calendar_gap else "no"),
            ("equal_base", "yes" if s.equal_base else "no"),
        ):
            matrix[field][s.previous_number + "_" + value] += n
    dimensions = {
        k: {"distinct": sum(n for _, n in bins), "maximum": max(c for c, _ in bins)}
        for k, bins in doc["concentration"][tag].items()
    }
    return {"events": dict(metrics), "by_prior_id": dict(matrix), "groups": dimensions}


def verify(doc):
    need(
        set(doc)
        == {"plan", "credit", "sample", "fields", "counts", "checks", "concentration"}
    )
    need(
        doc["plan"] == PLAN_ID
        and doc["credit"] == CREDIT
        and doc["sample"] == source.PIN
    )
    need(doc["fields"] == list(Signals._fields))
    labels = source.sources()
    expected = Counter()
    for name, s, n in rows(doc):
        need(name in labels and type(n) is int and n > 0)
        need(s.previous_number in ("same", "returned", "first"))
        need(s.previous_price in (-1, 0, 1))
        need(s.observed_delay == s.first_minus_end - s.new_start_minus_end)
        need(s.observed_delay >= 0 and s.day > s.observed_delay)
        if not s.expiry_found:
            need(s.first_minus_checked_end < 0)
        expected.update({k: n for k in cohorts(name, s)})
    need(set(expected) == set(doc["concentration"]))
    for label, projections in doc["concentration"].items():
        need(
            set(projections)
            == {
                "branch",
                "sku",
                "number",
                "product_offer",
                "without_number",
                "campaign",
            }
        )
        for bins in projections.values():
            need(
                all(
                    type(k) is int and type(n) is int and min(k, n) > 0 for k, n in bins
                )
            )
            need([k for k, n in bins] == sorted({k for k, n in bins}))
            need(sum(k * n for k, n in bins) == expected[label])
    old_metrics(doc)
    need(hashlib.sha256(encode(doc)).hexdigest() == PIN)
    return {tag: summary(doc, tag) for tag in expected}


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--report"], ["--replay"]))
    stored = json.loads(FILE.read_bytes())
    scores = verify(stored)
    if sys.argv[1:] == ["--replay"]:
        need(encode(aggregate(collect())) == encode(stored))
    if sys.argv[1:] == ["--report"]:
        print(encode(scores).decode())
    else:
        print(
            encode(
                {
                    k: {f: scores[k][f] for f in ("events", "groups")}
                    for k in ("all", "missed")
                }
            ).decode()
        )

"""Causal replay of incomplete seller records and scheduled agent observations."""

import argparse
import json
from collections import Counter
from datetime import date
from itertools import product

from . import catch_renew_clockfit_local as localfit

c = localfit.c
check, sha, encode = c.check, c.sha, c.encode
OUT = c.OUT.with_name("catch-renew-patchy.json")
PLAN = c.PLAN.with_name("catch-renew-patchy-plan.ko.md")
PIN = "3861ab42d5ae30c291935f36f8d2fa80720aca3af9e75cb1aebf0f408be41e21"
RESULT = "4a2fad1f332731d9cf5e5530b9c009ab6bff1545294dab33939a9cdc75889384"
# Delay in panels, count of unavailable SKU buckets, one missing calendar plate in four,
# freeze first observed regular price.
CASES = {
    "full": (0, 0, False, False),
    "none": (0, 4, False, False),
    "lag1": (1, 0, False, False),
    "lag2": (2, 0, False, False),
    "lag4": (4, 0, False, False),
    "stale": (0, 0, False, True),
    "outage": (0, 0, True, False),
    "sku25": (0, 1, False, False),
    "sku50": (0, 2, False, False),
    "sku75": (0, 3, False, False),
    "mixed": (2, 1, True, False),
}
CALENDARS = ("one", "two", "common")
ARMS = ("seller", "direct", "latest", "undated", "highest")
FIELDS = (
    "timely",
    "hit",
    "outside",
    "old",
    "changed",
    "prior",
    "timely_gain",
    "timely_loss",
    "gain",
    "loss",
)
EMPTY = (0, 0)


def frozen():
    fit = c.verify()["groups"]["discount"]
    direct = localfit.verify()
    return {
        "one": fit["slots"]["1"]["weekday"],
        "two": direct["slots"]["weekday"],
        "common": fit["slots"]["2"]["common"],
    }


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "appointments": c.RESULT,
        "direct": localfit.RESULT,
        "data": c.ext.INPUT_SHA,
    }


def rotations(width, outage):
    return tuple(product(range(4 if 0 < width < 4 else 1), range(4 if outage else 1)))


def records(values, prior):
    """Last seller record by its publication plate. Zero is enrollment, not a witness."""
    latest = {}
    stamp = EMPTY
    for t, v in enumerate(prior, -len(prior)):
        if v < 0:
            stamp = (t, -v)
        if not v:
            stamp = EMPTY
        latest[t] = stamp
    latest[0] = stamp
    for t, v in enumerate(values[1:], 1):
        if v < 0:
            stamp = (t, -v)
        latest[t] = stamp
    return latest


def decide(values, visits, delivery):
    """Each arm sees the same current price. Remember only reports received by now."""
    seller = direct = EMPTY
    undated = None
    chosen = [None] * len(ARMS)
    received = available = 0
    previous = 0
    for when, record in zip(visits, delivery, strict=True):
        check(previous < when < len(values))
        previous = when
        if record is not None:
            check(
                record == EMPTY
                or (record[0] != 0 and record[0] <= when and record[1] > 0)
            )
            received += 1
            if record != EMPTY:
                if undated is None or record[0] > undated[0]:
                    undated = record
                if record[0] > 0:
                    available += 1
                    seller = max(seller, record)
        amount = values[when]
        if amount < 0:
            direct = (when, -amount)
            continue
        if not 0 < amount <= values[0]:
            continue
        best = max((seller, direct), key=lambda r: (r[1], r[0]))
        for i, proof in enumerate(
            (seller, direct, max(seller, direct), undated or EMPTY, best)
        ):
            if chosen[i] is None and amount < proof[1]:
                chosen[i] = (when, proof)
    return tuple(chosen), received, available


def grade(chosen, ledger, dates):
    if chosen is None:
        return (0, 0, 0, 0, 0, 0)
    when, proof = chosen
    flag = 1 << (when - 1)
    actual = ledger[when]
    old = actual[0] > proof[0]
    return (
        int(bool(c.timely(dates) & flag)),
        int(bool(dates & flag)),
        int(not dates & flag),
        int(old),
        int(old and actual[1] != proof[1]),
        int(proof[0] <= 0),
    )


def outcome(current, baseline):
    return (
        *current,
        int(current[0] > baseline[0]),
        int(current[0] < baseline[0]),
        int(current[1] > baseline[1]),
        int(current[1] < baseline[1]),
    )


def pack(table, eligible):
    obj = dict.fromkeys(FIELDS, 0)
    for scores, qty in table.items():
        for field, value in zip(FIELDS, scores, strict=True):
            obj[field] += qty * value
    return {**obj, "missed": eligible - obj["hit"]}


def classify(paths, slots, counts):
    report = {}
    for case, (delay, width, outage, stale) in CASES.items():
        phases = rotations(width, outage)
        weight = len(phases)
        eligible = counts["eligible"] * weight
        tables = {k: {name: Counter() for name in ARMS} for k in CALENDARS}
        receipt = Counter()
        available = Counter()
        known, blind = Counter(), Counter()
        for (wd, index, bucket, values, prior), qty in paths.items():
            ledger = records(values, prior)
            dates = c.eligible(values, values[0])
            cache = {}
            for shift, off in phases:
                blocked = (bucket + shift) % 4 < width
                combined = []
                for name in CALENDARS:
                    visits = slots[name][wd]
                    absent = tuple(
                        blocked or (outage and (t + index) % 4 == off) for t in visits
                    )
                    token = name, absent
                    if token not in cache:
                        delivery = []
                        for t, missing in zip(visits, absent, strict=True):
                            if missing:
                                delivery.append(None)
                                continue
                            stamp = t - delay
                            if stale:
                                stamp = next(
                                    (i for i in range(1, t + 1) if values[i] < 0), 0
                                )
                            delivery.append(ledger.get(stamp, EMPTY))
                        selected, seen, useful = decide(values, visits, delivery)
                        scored = tuple(grade(x, ledger, dates) for x in selected)
                        cache[token] = (scored, seen, useful)
                    scores, seen, useful = cache[token]
                    receipt[name] += qty * seen
                    available[name] += qty * useful
                    for arm, s in zip(ARMS, scores, strict=True):
                        tables[name][arm][outcome(s, scores[0])] += qty
                    combined.append(scores[2])
                if 0 < width < 4:
                    # In the four blind rotations each SKU receives exactly width
                    # double bookings. Sum those identical trials with multiplicity.
                    chosen = combined[int(blocked)]
                    for other, repeat in (
                        (combined[0], 4 - width),
                        (combined[1], width),
                    ):
                        known[outcome(chosen, other)] += qty * repeat
                        blind[outcome(other, other)] += qty * repeat
        rates = {}
        for name, table in tables.items():
            reads = counts["enrolled"] * weight * (1 if name == "one" else 2)
            rates[name] = {
                "reads": reads,
                "received": receipt[name],
                "usable": available[name],
                "arms": {arm: pack(v, eligible) for arm, v in table.items()},
            }
        result = {"rotations": weight, "eligible": eligible, "calendars": rates}
        if 0 < width < 4:
            result["allocation"] = {
                "rotations": weight * 4,
                "eligible": eligible * 4,
                "reads": counts["enrolled"] * weight * (4 + width),
                "known": pack(known, eligible * 4),
                "blind": pack(blind, eligible * 4),
            }
        report[case] = result
    return report


def extract(days, panels):
    paths = Counter()
    buckets = {}
    for i in range(len(days) - 7):
        for key, price in panels[i].items():
            if price <= 0:
                continue
            values = tuple(row.get(key, 0) for row in panels[i : i + 8])
            if not all(values):
                continue
            if key not in buckets:
                buckets[key] = int(sha(encode(key)), 16) % 4
            prior = []
            for row in reversed(panels[:i]):
                previous = row.get(key, 0)
                if not previous:
                    break
                prior.append(previous)
            paths[
                days[i].weekday(), i, buckets[key], values, tuple(reversed(prior))
            ] += 1
    return paths


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    slots = frozen()
    manifest, _ = c.ext.read()
    entries = [c.ext.plate(day, 0) for day in c.ext.LATER]
    check(encode([x[2] for x in entries]) == encode(manifest["files"][-len(entries) :]))
    dates = [date.fromisoformat(d) for d in c.ext.LATER]
    panels = [e[0] for e in entries]
    _, stats = c.cohort(dates, panels, "discount")
    counts = {k: stats[k] for k in c.STATS}
    paths = extract(dates, panels)
    check(sum(paths.values()) == counts["complete"])
    return validate(
        {
            "sources": sources(),
            "counts": counts,
            "slots": slots,
            "scenarios": classify(paths, slots, counts),
        }
    )


def audit_arm(row, base, eligible, complete):
    check(set(row) == set(FIELDS) | {"missed"})
    check(all(type(n) is int and n >= 0 for n in row.values()))
    check(row["timely"] <= row["hit"] == eligible - row["missed"])
    choices = row["hit"] + row["outside"]
    check(row["changed"] <= row["old"] <= choices <= complete)
    check(row["prior"] <= choices)
    for metric, prefix in (("hit", ""), ("timely", "timely_")):
        plus, minus = row[prefix + "gain"], row[prefix + "loss"]
        check(row[metric] - base[metric] == plus - minus)
        check(plus <= row[metric] and minus <= base[metric])
        check(base[metric] + plus <= eligible)
        if row is base:
            check(plus == minus == 0)


def validate(doc):
    check(sha(PLAN.read_bytes()) == PIN and doc["sources"] == sources())
    reference = c.verify()["groups"]["discount"]["test"]
    counts = doc["counts"]
    check(counts == {k: reference[k] for k in c.STATS})
    check(doc["slots"] == frozen())
    complete = counts["complete"]
    check(complete + counts["unknown"] == counts["enrolled"])
    check(complete == counts["eligible"] + counts["no_target"])
    cases = doc["scenarios"]
    check(set(cases) == set(CASES))
    full = cases["full"]["calendars"]
    original = {
        "one": reference["budgets"]["1"]["methods"]["weekday"],
        "two": localfit.verify()["test"]["weekday"],
        "common": reference["budgets"]["2"]["methods"]["common"],
    }
    for name, methods in original.items():
        for now, old in (("seller", "seller"), ("direct", "local")):
            for field in ("timely", "hit", "missed", "outside"):
                check(full[name]["arms"][now][field] == methods[old][field])
    single = FIELDS[:6] + ("missed",)
    for case, (_, width, outage, _) in CASES.items():
        scenario = cases[case]
        scale = len(rotations(width, outage))
        targets = counts["eligible"] * scale
        check(scenario["rotations"] == scale and scenario["eligible"] == targets)
        runs = scenario["calendars"]
        check(set(runs) == set(CALENDARS))
        for name, run in runs.items():
            visits = scale * (1 if name == "one" else 2)
            check(run["reads"] == visits * counts["enrolled"])
            check(0 <= run["usable"] <= run["received"])
            check(
                16 * run["received"]
                == complete * visits * (4 - width) * (3 if outage else 4)
            )
            rows = run["arms"]
            check(set(rows) == set(ARMS))
            for arm, row in rows.items():
                audit_arm(row, rows["seller"], targets, complete * scale)
                if arm != "undated":
                    check(row["prior"] == 0)
            for field in single:
                check(
                    rows["direct"][field] == full[name]["arms"]["direct"][field] * scale
                )
                if width == 4:
                    check(rows["latest"][field] == rows["direct"][field])
        check(("allocation" in scenario) == (0 < width < 4))
        if 0 < width < 4:
            allocation = scenario["allocation"]
            check(
                allocation["rotations"] == 4 * scale
                and allocation["eligible"] == 4 * targets
            )
            check(allocation["reads"] == counts["enrolled"] * scale * (4 + width))
            for arm in ("blind", "known"):
                audit_arm(
                    allocation[arm],
                    allocation["blind"],
                    4 * targets,
                    4 * complete * scale,
                )
                check(allocation[arm]["prior"] == 0)
            for field in single:
                check(
                    allocation["blind"][field]
                    == (4 - width) * runs["one"]["arms"]["latest"][field]
                    + width * runs["two"]["arms"]["latest"][field]
                )
                if field == "missed":
                    continue
                # Unsupported items get their ordinary direct two-visit result.
                check(
                    allocation["known"][field]
                    == 4
                    * (
                        runs["one"]["arms"]["latest"][field]
                        + (scale * width // 4) * full["two"]["arms"]["direct"][field]
                    )
                )
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = verify()
    if args.replay:
        check(encode(data) == encode(replay()))
    for name, scenario in data["scenarios"].items():
        print(
            name,
            scenario["rotations"],
            {
                key: [v["arms"][p]["timely"] for p in ("seller", "direct", "latest")]
                for key, v in scenario["calendars"].items()
            },
        )

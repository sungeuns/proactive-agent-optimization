"""Test support announcements against a price agent with perfect training memory."""

import argparse
import json
from collections import Counter
from datetime import date

from . import catch_renew_patchy as p

c = p.c
check, sha, encode = c.check, c.sha, c.encode
OUT = c.OUT.with_name("catch-renew-patchy-memory.json")
PLAN = c.PLAN.with_name("catch-renew-patchy-memory-plan.ko.md")
PIN = "3ab092820d0f2a6bc1eb0d91a48c11adcbe88f3291706508befa2370302f7b61"
RESULT = "c9e7fba3f505f575f822c2f6504eec0b6c5b3778fbf3af90f491a5f66c4a51a1"
STRATA = ("seen", "unknown")
CASES = ("stable", "partial", "swap")
ARMS = ("memory", "known", "blind")


def assignments(seen, shifted, bucket):
    """Each SKU crosses all positions of test support and independent allocation."""
    rows = Counter()
    for shift in range(4):
        trained = (bucket + shift) % 4 == 0
        blocked = (bucket + shift + int(shifted)) % 4 == 0
        for independent in range(4):
            blind = (bucket + independent) % 4 == 0
            rows[blocked, trained if seen else blind, blind] += 1
    return rows


def extract(days, panels, memory):
    census = {
        k: Counter(
            dict.fromkeys(
                ("enrolled", "complete", "unknown", "eligible", "no_target"), 0
            )
        )
        for k in STRATA
    }
    paths = Counter()
    groups = {}
    for i in range(len(days) - 7):
        for key, price in panels[i].items():
            if price <= 0:
                continue
            state = "seen" if key in memory else "unknown"
            group = census[state]
            group["enrolled"] += 1
            values = tuple(row.get(key, 0) for row in panels[i : i + 8])
            if not all(values):
                group["unknown"] += 1
                continue
            group["complete"] += 1
            group["eligible" if c.eligible(values, price) else "no_target"] += 1
            if key not in groups:
                groups[key] = (
                    int(sha(encode(key)), 16) % 4,
                    int(sha(encode(("shift", key))), 16) % 10 == 0,
                )
            paths[state, groups[key], days[i].weekday(), values] += 1
    return census, paths


def score(paths, slots, eligible):
    tallies = {case: {arm: Counter() for arm in ARMS} for case in CASES}
    cache = {}
    for (state, (bucket, partial), wd, values), qty in paths.items():
        ledger = p.records(values, ())
        dates = c.eligible(values, values[0])
        scores = {}
        for blocked in (False, True):
            for twice in (False, True):
                visits = slots["two" if twice else "one"][wd]
                delivery = [None if blocked else ledger[t] for t in visits]
                decisions, _, _ = p.decide(values, visits, delivery)
                scores[blocked, twice] = p.grade(decisions[2], ledger, dates)
        for case in CASES:
            token = (
                state == "seen",
                case == "swap" or (case == "partial" and partial),
                bucket,
            )
            if token not in cache:
                cache[token] = assignments(*token)
            for (blocked, remember, blind), weight in cache[token].items():
                baseline = scores[blocked, remember]
                for arm, twice in zip(ARMS, (remember, blocked, blind), strict=True):
                    tallies[case][arm][p.outcome(scores[blocked, twice], baseline)] += (
                        qty * weight
                    )
    return {
        case: {arm: p.pack(counts, eligible * 16) for arm, counts in row.items()}
        for case, row in tallies.items()
    }


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "earlier": p.RESULT,
        "training": c.pins()["training"],
        "test": c.ext.INPUT_SHA,
    }


def replay():
    check(sources()["plan"] == PIN)
    slots = p.frozen()
    c.notice.verify()
    meta, training = c.notice.load("supplement")
    stored = json.loads(c.notice.OUT.read_bytes())["groups"]["supplement"]
    check(all(meta[k] == stored[k] for k in meta))
    memory = {key for row in training for key, v in row.items() if v < 0}
    check(max(meta["schedule"]) < min(c.ext.LATER))
    manifest, _ = c.ext.read()
    entries = [c.ext.plate(day, 0) for day in c.ext.LATER]
    check(encode([x[2] for x in entries]) == encode(manifest["files"][-len(entries) :]))
    census, paths = extract(
        [date.fromisoformat(d) for d in c.ext.LATER], [r[0] for r in entries], memory
    )
    n = sum(r["eligible"] for r in census.values())
    return validate(
        {
            "sources": sources(),
            "strata": census,
            "rotations": 16,
            "reads": sum(r["enrolled"] for r in census.values()) * 20,
            "eligible": n * 16,
            "scenarios": score(paths, slots, n),
        }
    )


def validate(doc):
    check(doc["sources"] == sources() and sources()["plan"] == PIN)
    earlier = p.verify()
    base = earlier["scenarios"]["sku25"]["allocation"]
    for k in ("reads", "eligible", "rotations"):
        check(doc[k] == base[k])
    check(set(doc["strata"]) == set(STRATA))
    for r in doc["strata"].values():
        check(all(type(n) is int and n >= 0 for n in r.values()))
        check(r["enrolled"] == r["unknown"] + r["complete"])
        check(r["complete"] == r["eligible"] + r["no_target"])
    for k in ("enrolled", "complete", "unknown", "eligible", "no_target"):
        check(sum(r[k] for r in doc["strata"].values()) == earlier["counts"][k])
    check(set(doc["scenarios"]) == set(CASES))
    for arms in doc["scenarios"].values():
        check(set(arms) == set(ARMS))
        for name, row in arms.items():
            p.audit_arm(
                row, arms["memory"], doc["eligible"], earlier["counts"]["complete"] * 16
            )
            if name != "memory":
                for field in (*p.FIELDS[:6], "missed"):
                    check(row[field] == base[name][field])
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
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for case, row in doc["scenarios"].items():
        print(case, {arm: values["timely"] for arm, values in row.items()})

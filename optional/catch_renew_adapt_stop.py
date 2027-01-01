"""Replay merchant-wide, bucket, and vintage stops after paid contradictions."""

import argparse
import json

from . import catch_renew_adapt_priority as b

a = b.a
check, sha, encode = b.check, b.sha, b.encode
OUT = a.OUT.with_name("catch-renew-adapt-stop.json")
PLAN = a.PLAN.with_name("catch-renew-adapt-stop-plan.ko.md")
PIN = "5d393f79336e60033cef336cceb16df6dcd016535a63c1a0ee552e9651bd4708"
RESULT = "351d3a1c615fb26962e39da5b63c964694f6496b32a3df24f00c60cc424f1db1"
MODES = ("shop", "bucket", "vintage")


def guarded(rows, order, env, bad, mode, cycle):
    check(mode in MODES)
    selected = bytearray(len(rows))
    updates = {}
    disabled = set()
    last_conflict = -1
    skipped = 0
    announced = env["wrong" if bad else "known"]
    for t, indices in order.items():
        buckets = [[] for _ in range(10)]
        for i in indices:
            r = rows[i]
            stamp, hint = updates.get(r.key, (-1, None))
            prior = hint if stamp > r.prior else env["learn"][i]
            paused = (
                (mode == "shop" and last_conflict >= 0)
                or (mode == "bucket" and r.bucket in disabled)
                or (mode == "vintage" and r.joined <= last_conflict)
            )
            if paused:
                skipped += 1
                lower = prior > 2
            else:
                lower = (
                    prior if max(stamp, r.prior) >= r.joined else announced[i]
                ) == 4
            buckets[prior + 5 * int(lower)].append(i)
        allowance = (len(indices) + cycle) // 4
        chosen = [i for bucket in buckets for i in bucket][:allowance]
        check(len(chosen) == allowance)
        for i in chosen:
            selected[i] = 1
            r = rows[i]
            if not r.early_price:
                continue
            actual = env["actual"][i]
            updates[r.key] = (t, actual)
            if announced[i] != actual:
                disabled.add(r.bucket)
                last_conflict = t
    return a.bits(selected), skipped, int(bool(disabled))


def score(rows, orders):
    report = {}
    for name, switch in b.CASES.items():
        scenario = {k: {mode: {} for mode in MODES} for k in ("retain", "wrong")}
        for shift in range(4):
            env, _, truth = a.state(rows, "mid" if switch else name, shift, switch)

            def evaluate(picks, truth=truth):
                return tuple(
                    (truth[i] & ~picks) | (truth[i + 3] & picks) for i in range(3)
                )

            for j, order in enumerate(orders):
                for quality, arms in scenario.items():
                    base = evaluate(b.ranked(rows, order, env, quality, j)[0])
                    for mode, row in arms.items():
                        chosen, skipped, triggered = guarded(
                            rows, order, env, quality == "wrong", mode, j
                        )
                        scores = evaluate(chosen)
                        a.add(
                            row,
                            {
                                "extras": chosen.bit_count(),
                                "skipped": skipped,
                                "triggered": triggered,
                                **dict(
                                    zip(
                                        a.METRICS,
                                        map(int.bit_count, scores),
                                        strict=True,
                                    )
                                ),
                                **a.paired(scores, base),
                            },
                        )
        report[name] = scenario
    return report


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    rows, orders = a.load(b.SEED)
    return validate(
        {
            "plan": PIN,
            "earlier": b.RESULT,
            "reads": len(rows) * 20,
            "eligible": 16 * sum(r.scores[1] for r in rows),
            "scenarios": score(rows, orders),
        }
    )


def validate(doc):
    base = b.verify()
    check(sha(PLAN.read_bytes()) == doc["plan"] == PIN and doc["earlier"] == b.RESULT)
    check(doc["reads"] == base["reads"] and doc["eligible"] == base["eligible"])
    check(set(doc["scenarios"]) == set(b.CASES))
    for case, scenario in doc["scenarios"].items():
        check(set(scenario) == {"retain", "wrong"})
        for quality, arms in scenario.items():
            initial = base["scenarios"][case][quality]
            check(set(arms) == set(MODES))
            for row in arms.values():
                check(all(type(x) is int and x >= 0 for x in row.values()))
                check(row["extras"] == initial["extras"])
                check(row["triggered"] <= 16 and row["skipped"] <= initial["consult"])
                check(row["timely"] <= row["hit"] <= doc["eligible"])
                check(row["hit"] + row["outside"] <= initial["consult"])
                if quality == "retain" and case in ("stable", "partial"):
                    check(row["triggered"] == row["skipped"] == 0)
                if row["skipped"] == 0:
                    check(row["plus"] == row["minus"] == 0)
                a.audit_pair(row, row, initial, doc["eligible"])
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
    for case, scenario in doc["scenarios"].items():
        for quality, arms in scenario.items():
            print(case, quality, {k: row["timely"] for k, row in arms.items()})

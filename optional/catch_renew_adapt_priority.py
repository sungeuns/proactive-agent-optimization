"""Alternative tie ranks under an identical day-specific spending cap."""

import argparse
import json

from . import catch_renew_adapt as a

check, sha, encode = a.check, a.sha, a.encode
OUT = a.OUT.with_name("catch-renew-adapt-priority.json")
PLAN = a.PLAN.with_name("catch-renew-adapt-priority-plan.ko.md")
PIN = "55f283059cbdb31d69c4e17208f390ff0d4e101f9e06c263a3ab9da63d7fd2fc"
RESULT = "60cf8e30c27033a50698a4f2fd7bd9de81454292d6208d2eb0a110203a3997ca"
SEED = "priority-v1"
CASES = {
    "stable": None,
    "partial": None,
    "day7": 7,
    "day9": 9,
    "day11": 11,
    "day13": 13,
}
ARMS = ("learn", "known", "retain", "wrong", "cold", "refresh")


def ranked(rows, order, env, arm, cycle):
    if arm in ("learn", "known"):
        return a.quota(rows, order, env, arm, cycle)
    selected = bytearray(len(rows))
    updates = {}
    consult = len(rows) if arm in ("retain", "wrong") else 0
    announced = env["wrong" if arm == "wrong" else "known"]
    for t, indices in order.items():
        buckets = [[] for _ in range(10)]
        for i in indices:
            r = rows[i]
            stamp, hint = updates.get(r.key, (-1, None))
            prior = hint if stamp > r.prior else env["learn"][i]
            last = max(stamp, r.prior)
            if arm == "cold":
                rank = prior
                if prior == 2:
                    consult += 1
                    if env["cold"][i] == 4:
                        rank = 4
            else:
                if arm == "refresh":
                    if last < max(0, t - 2):
                        consult += 1
                        primary = env["refresh"][i]
                    else:
                        primary = prior
                else:
                    primary = prior if last >= r.joined else announced[i]
                rank = prior + (5 if primary == 4 else 0)
            buckets[rank].append(i)
        allowance = (len(indices) + cycle) // 4
        chosen = [i for bucket in buckets for i in bucket][:allowance]
        check(len(chosen) == allowance)
        for i in chosen:
            selected[i] = 1
            r = rows[i]
            if r.early_price:
                updates[r.key] = (t, env["actual"][i])
    return a.bits(selected), consult


def score(rows, orders):
    report = {}
    for name, switch in CASES.items():
        arms = {k: {} for k in ARMS}
        for shift in range(4):
            env, _, truth = a.state(rows, "mid" if switch else name, shift, switch)
            for j, order in enumerate(orders):
                scores = {}
                for arm in ARMS:
                    chosen, consult = ranked(rows, order, env, arm, j)
                    scores[arm] = tuple(
                        (truth[i] & ~chosen) | (truth[i + 3] & chosen) for i in range(3)
                    )
                    a.add(
                        arms[arm],
                        {
                            "extras": chosen.bit_count(),
                            "consult": consult,
                            **dict(
                                zip(
                                    a.METRICS,
                                    map(int.bit_count, scores[arm]),
                                    strict=True,
                                )
                            ),
                        },
                    )
                    a.add(arms[arm], a.paired(scores[arm], scores["learn"]))
        report[name] = arms
    return report


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    rows, orders = a.load(SEED)
    return validate(
        {
            "plan": PIN,
            "earlier": a.RESULT,
            "seed": SEED,
            "reads": len(rows) * 20,
            "eligible": 16 * sum(r.scores[1] for r in rows),
            "scenarios": score(rows, orders),
        }
    )


def validate(doc):
    base = a.verify()
    check(sha(PLAN.read_bytes()) == doc["plan"] == PIN)
    check(doc["earlier"] == a.RESULT and doc["seed"] == SEED)
    check(
        doc["reads"] == base["reads"]
        and doc["eligible"] == base["counts"]["eligible"] * 16
    )
    check(set(doc["scenarios"]) == set(CASES))
    for arms in doc["scenarios"].values():
        check(set(arms) == set(ARMS))
        for name, row in arms.items():
            check(all(type(x) is int and x >= 0 for x in row.values()))
            check(row["extras"] == base["counts"]["enrolled"] * 4)
            check(row["timely"] <= row["hit"] <= doc["eligible"])
            check(row["hit"] + row["outside"] <= base["counts"]["complete"] * 16)
            if name not in ("cold", "refresh"):
                check(
                    row["consult"]
                    == (0 if name == "learn" else base["counts"]["enrolled"] * 16)
                )
            check(0 <= row["consult"] <= base["counts"]["enrolled"] * 16)
            a.audit_pair(row, row, arms["learn"], doc["eligible"])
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
    for case, arms in doc["scenarios"].items():
        print(case, {k: row["timely"] for k, row in arms.items()})

"""Train two self-observation dates for a local-only agent, then test unchanged."""

import argparse
import json
from datetime import date
from itertools import combinations

from . import catch_renew_clockfit as c

check, sha, encode = c.check, c.sha, c.encode
OUT = c.OUT.with_name("catch-renew-clockfit-local.json")
PLAN = c.PLAN.with_name("catch-renew-clockfit-local-plan.ko.md")
PIN = "6bbce4c630e2cf3aca9b374462cc412ba41930ae37f2753d93c06359d76b3728"
RESULT = "667307b9272be32cd8378ec0de1042b80b94c246f7fb84f64a11c0949e676181"
NAMES = ("common", "weekday", "common_reach", "weekday_reach")


def train(traces):
    table = {pair: [[0, 0, 0] for _ in c.WEEK] for pair in combinations(c.EVERY, 2)}
    available = [0] * 7
    for (weekday, cap, values, dates, _), quantity in traces.items():
        if dates:
            available[weekday] += quantity
        # An agent that starts discounted needs an actual first regular observation.
        for (first, second), columns in table.items():
            if 0 < values[second] <= cap and values[second] < -values[first]:
                flag = 1 << (second - 1)
                scores = columns[weekday]
                scores[0] += quantity * bool(c.timely(dates) & flag)
                scores[1] += quantity * bool(dates & flag)
                scores[2] += quantity * int(not dates & flag)
    for entries in table.values():
        entries.append([sum(cell[k] for cell in entries) for k in range(3)])

    def winning(weekday, reach):
        key = weekday if available[weekday] and weekday >= 0 else -1

        def ranking(when):
            soon, hit, wrong = table[when][key]
            return (-hit, -soon, wrong, when) if reach else (-soon, -hit, wrong, when)

        return min(table, key=ranking)

    return {
        name: [
            winning(i if name.startswith("weekday") else -1, name.endswith("_reach"))
            for i in c.WEEK
        ]
        for name in NAMES
    }


def replay():
    meta, train_rows = c.notice.load("supplement")
    dates = [date.fromisoformat(d) for d in sorted(meta["schedule"])]
    train_paths, training = c.cohort(dates, train_rows, "discount")
    plans = train(train_paths)
    prior = c.verify()["groups"]["discount"]
    manifest, _ = c.ext.read()
    entries = [c.ext.plate(day, 0) for day in c.ext.LATER]
    check(encode([e[2] for e in entries]) == encode(manifest["files"][-len(entries) :]))
    after = [date.fromisoformat(d) for d in c.ext.LATER]
    check(dates[-1] < after[0])
    test_paths, testing = c.cohort(after, [e[0] for e in entries], "discount")
    for key, summary in (("train", training), ("test", testing)):
        check(all(prior[key][k] == v for k, v in summary.items()))
    return validate(
        {
            "primary": c.RESULT,
            "plan": sha(PLAN.read_bytes()),
            "slots": json.loads(json.dumps(plans)),
            "train": c.evaluate(train_paths, training, plans),
            "test": c.evaluate(test_paths, testing, plans),
        }
    )


def validate(doc):
    primary = c.verify()["groups"]["discount"]
    check(doc["primary"] == c.RESULT and doc["plan"] == PIN == sha(PLAN.read_bytes()))
    check(set(doc["slots"]) == set(NAMES))
    for name, slots in doc["slots"].items():
        check(len(slots) == 7 and all(1 <= x < y <= 7 for x, y in slots))
        if name.startswith("common"):
            check(all(pair == slots[0] for pair in slots))
        for key in ("train", "test"):
            check(set(doc[key]) == set(NAMES))
            check(set(doc[key][name]) == set(c.EVIDENCE))
            for e in c.EVIDENCE:
                c.validate_metrics(
                    doc[key][name][e], doc[key]["common"][e], primary[key]
                )
    for criterion in ("timely", "hit"):
        opt = "" if criterion == "timely" else "_reach"
        table = doc["train"]
        check(
            table["weekday" + opt]["local"][criterion]
            >= table["common" + opt]["local"][criterion]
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
    saved = verify()
    if args.replay:
        check(encode(replay()) == encode(saved))
    for key, row in saved["test"].items():
        print(
            key,
            saved["slots"][key],
            row["local"]["timely"],
            row["local"]["hit"],
            row["local"]["outside"],
        )

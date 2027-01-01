"""Compare cart checks on anonymized, already observed one-item KRW histories."""

import json
import re
import sys
from collections import Counter

HEADER = "watch,reads,step,limit_krw,unit_krw,shipping_krw,verified_total_krw"
EXAMPLE = (
    HEADER
    + """
sample1,2,0,100000,111000,0,111000
sample1,2,1,100000,97500,4000,101500
sample1,2,2,100000,97500,2500,100000
sample2,1,0,100000,111000,0,111000
sample2,1,1,100000,97500,2500,100000
sample3,1,0,100000,111000,0,111000
sample3,1,1,100000,97500,2500,102200
"""
)
MAX_BYTES = 2 * 1024 * 1024
POLICIES = (
    "first",
    "second",
    "last_known",
    "current",
    "one_read_old",
    "one_won_high",
    "retry",
)


def score(history, policy, limit):
    """Score offline selection. Only last_known can use the future read count."""
    prior, *offers = history
    eligible = [i for i, r in enumerate(offers) if r["total"] <= limit]
    if policy not in POLICIES:
        raise ValueError("Unknown policy")
    counts = Counter(eligible=int(bool(eligible)), checks=0, hits=0, first_hit=0)
    for index, row in enumerate(offers):
        if policy == "second" and index == 0:
            continue
        if policy == "last_known" and index != len(offers) - 1:
            continue
        rate = 0
        if policy == "one_read_old":
            rate = prior["shipping"]
        if policy in ("current", "one_won_high"):
            rate = row["shipping"] + int(policy == "one_won_high")
        prior = row
        if row["unit"] + rate > limit:
            continue
        counts["checks"] += 1
        if index in eligible:
            counts["hits"] = 1
            counts["first_hit"] = int(index == eligible[0])
            break
        if policy != "retry":
            break
    return counts


def require(ok):
    if not ok:
        raise ValueError("Check the watch history")


def parse(data):
    require(0 < len(data) <= MAX_BYTES)
    lines = (
        data.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    require(3 <= len(lines) <= 10001 and lines[0] == HEADER)
    watches = {}
    for line in lines[1:]:
        watch, *fields = line.split(",")
        require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", watch))
        require(
            len(fields) == 6
            and all(re.fullmatch(r"0|[1-9][0-9]{0,11}", x) for x in fields)
        )
        reads, step, limit, unit, shipping, total = map(int, fields)
        require(reads in (1, 2) and step <= reads and limit > 0 and 0 < unit <= total)
        n, budget, rows = watches.setdefault(watch, (reads, limit, []))
        require(n == reads and budget == limit and step == len(rows))
        require(step != 0 or total > limit)
        rows.append({"unit": unit, "shipping": shipping, "total": total})
    require(all(n + 1 == len(rows) for n, _, rows in watches.values()))
    return watches.values()


def analyze(data):
    histories = parse(data)
    policies = {k: Counter() for k in POLICIES}
    gains = losses = disagreements = 0
    for _, limit, history in histories:
        runs = {k: score(history, k, limit) for k in POLICIES}
        for key, outcome in runs.items():
            policies[key].update(outcome)
        delta = runs["current"]["hits"] - runs["first"]["hits"]
        gains += int(delta > 0)
        losses += int(delta < 0)
        disagreements += sum(
            r["unit"] + r["shipping"] != r["total"] for r in history[1:]
        )
    return {
        "scope": "offline cart selection only",
        "watches": len(histories),
        "eligible": policies["first"]["eligible"],
        "quote_mismatches": disagreements,
        "current_vs_first": {"gained": gains, "lost": losses},
        "policies": policies,
    }


def main():
    args = sys.argv[1:]
    if args == ["--example-csv"]:
        sys.stdout.buffer.write(EXAMPLE.encode("ascii"))
        return 0
    if args and args != ["--demo"]:
        print("Use --demo, --example-csv or a CSV on stdin", file=sys.stderr)
        return 2
    try:
        data = EXAMPLE.encode("ascii") if args else sys.stdin.buffer.read(MAX_BYTES + 1)
        print(json.dumps(analyze(data), separators=(",", ":")))
    except (ValueError, OSError):
        print(
            "Invalid history. Check --example-csv, one or two reads, and fixed limits.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

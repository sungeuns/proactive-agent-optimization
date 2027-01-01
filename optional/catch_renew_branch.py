"""Offline transfer of a price witness across stores at a fixed endpoint."""

import argparse
import json

from . import catch_renew_deeper as d

check, encode, sha = d.check, d.encode, d.sha
OUT = d.out.with_name("catch-renew-branch.json")
PLAN = d.plan.with_name("catch-renew-branch-plan.ko.md")
PIN = "0be29999cc07c57df932df69899cd501a343e8af00659eb9fab9460f16cf0ef8"
RESULT = "c76c554f80e11d098158fceb6fbe905f5e0f26f5775bdfa6d309503592061f35"
ARMS = ("away", "recheck", "borrow", "confirm", "gated", "mid", "home")
GAPS = ("no_b", "no_a", "complete", "gap_a", "gap_b", "gap_both")
ENTRY = ("absent", "same", "different")
FIELDS = (
    "issued",
    "hit",
    "miss",
    "outside",
    "unknown",
    "wrong_price",
    "other_proof",
    "a_checks",
    "b_checks",
    "b_history",
)
BASE = ("n", "known", "target", "away_known", "same_current", "different_current")


def blank():
    return {
        **dict.fromkeys(BASE, 0),
        "arms": {arm: dict.fromkeys(FIELDS, 0) for arm in ARMS},
    }


def combine(records):
    result = blank()
    for row in records:
        for k in BASE:
            result[k] += row[k]
        for name in ARMS:
            for k in FIELDS:
                result["arms"][name][k] += row["arms"][name][k]
    return result


def last(values):
    return next((i for i in range(9, 0, -1) if values[i] < 0), 0)


def layout(a, b):
    if not b[10]:
        return "no_b"
    if not a[10]:
        return "no_a"
    return ("complete", "gap_a", "gap_b", "gap_both")[
        int(0 in a[1:10]) + 2 * int(0 in b[1:10])
    ]


def grade(a, b, *rows):
    """Compute decisions first, then grade against the home endpoint."""
    check(len(a) == len(b) == 11 and b[0] > 0)
    p, q = a[10], b[10]
    i, j = last(a), last(b)
    away = bool(i and 0 < p < -a[i])
    borrow = bool(i and 0 < q < -a[i])
    confirm = bool(i and 0 < q < -b[i])
    target = bool(j and 0 < q < -b[j])
    # Flag, quoted price, proof date and source, A reads, B reads, B history reads.
    decisions = (
        (away, p, i, a, 1, 0, 0),
        (away and borrow, q, i, a, 1, int(away), 0),
        (borrow, q, i, a, 1, 1, 0),
        (confirm, q, i, b, 1, 1, int(i > 0 and q > 0)),
        (away and target, q, j, b, 1, int(away), int(away)),
        (0 < q < -b[5], q, 5, b, 0, 1, 1),
        (target, q, j, b, 0, 1, 1),
    )
    for row in rows:
        row["n"] += 1
        row["known"] += int(q != 0)
        row["target"] += target
        row["away_known"] += int(p != 0)
        if p and q:
            row["same_current" if p == q else "different_current"] += 1
        for arm, (issued, price, w, history, ar, br, hr) in zip(
            ARMS, decisions, strict=True
        ):
            counts = row["arms"][arm]
            counts["a_checks"] += ar
            counts["b_checks"] += br
            counts["b_history"] += hr
            if not issued:
                counts["miss"] += target
                continue
            counts["issued"] += 1
            if not q:
                counts["unknown"] += 1
            elif not target:
                counts["outside"] += 1
            else:
                counts["hit"] += 1
                if price != q:
                    counts["wrong_price"] += 1
                elif w != j or history[w] != b[j]:
                    counts["other_proof"] += 1


def score(a, b):
    gaps = {k: blank() for k in GAPS}
    entry = {k: blank() for k in ENTRY}
    days = []
    tail = 0
    for start, panel in enumerate(b[:-10]):
        groups, remainder = d.week.baskets.groups(start, panel)
        tail += remainder
        daily = blank()
        for keys in groups:
            for key in keys:
                x, y = (
                    [r.get(key, (0, None))[0] for r in shop[start : start + 11]]
                    for shop in (a, b)
                )
                match = (
                    "absent" if not x[0] else "same" if x[0] == y[0] else "different"
                )
                grade(x, y, daily, gaps[layout(x, y)], entry[match])
        days.append(daily)
    return {
        "tail": tail,
        "total": combine(days),
        "gaps": gaps,
        "entry": entry,
        "days": days,
    }


def replay():
    source = d.verify()
    check(sha(PLAN.read_bytes()) == PIN)
    records = d.week.m.inputs()["wool22"][1]
    panels = []
    for record, expected in zip(records, source["inputs"], strict=True):
        meta, prices = d.load(record)
        check(meta == expected)
        panels.append(prices)
    result = {}
    main = [x[1002] for x in panels]
    for place, sample in source["samples"].items():
        other = [x[int(place)] for x in panels]
        check(d.overlap(other, main) == sample["overlap"])
        result["1002_" + place] = score(main, other)
        result[place + "_1002"] = score(other, main)
    return {"plan": PIN, "deeper": d.RESULT, "samples": result}


def audit(row):
    check(set(row) == set(BASE) | {"arms"} and set(row["arms"]) == set(ARMS))
    n, known, target = row["n"], row["known"], row["target"]
    check(all(type(row[k]) is int and row[k] >= 0 for k in BASE))
    check(0 <= target <= known <= n and row["away_known"] <= n)
    overlap = row["same_current"] + row["different_current"]
    check(known + row["away_known"] - n <= overlap <= min(known, row["away_known"]))
    arms = row["arms"]
    offered = arms["away"]["issued"]
    for name, z in arms.items():
        check(
            set(z) == set(FIELDS) and all(type(v) is int and v >= 0 for v in z.values())
        )
        check(z["issued"] == z["hit"] + z["outside"] + z["unknown"])
        check(z["hit"] + z["miss"] == target)
        check(z["wrong_price"] + z["other_proof"] <= z["hit"])
        check(z["outside"] <= known - target and z["unknown"] <= n - known)
        if name != "away":
            check(z["wrong_price"] == z["unknown"] == 0)
        check(z["a_checks"] == (0 if name in ("mid", "home") else n))
        check(
            z["b_checks"]
            == (0 if name == "away" else offered if name in ("recheck", "gated") else n)
        )
        if name == "confirm":
            check(z["issued"] <= z["b_history"] <= n)
        else:
            check(
                z["b_history"]
                == (offered if name == "gated" else n if name in ("mid", "home") else 0)
            )
    check(arms["gated"]["hit"] == arms["away"]["hit"])
    check(arms["gated"]["issued"] == arms["gated"]["hit"])
    check(arms["home"]["issued"] == arms["home"]["hit"] == target)
    for k in ("hit", "outside", "issued"):
        check(arms["recheck"][k] <= min(arms["away"][k], arms["borrow"][k]))


def validate(doc):
    check(
        sha(PLAN.read_bytes()) == PIN
        and doc["plan"] == PIN
        and doc["deeper"] == d.RESULT
    )
    source = d.verify()["samples"]
    expected = {p: v["counts"] for p, v in source.items()}
    expected["1002"] = d.week.verify()["samples"]["wool22"]["counts"]
    check(
        set(doc["samples"])
        == {prefix for p in source for prefix in ("1002_" + p, p + "_1002")}
    )
    for key, s in doc["samples"].items():
        ref = expected[key.split("_")[1]]
        total = s["total"]
        check(total["target"] == ref["final"] and total["n"] == 16 * ref["lists"])
        check(s["tail"] == ref["tail"] and len(s["days"]) == 12)
        check(set(s["gaps"]) == set(GAPS) and set(s["entry"]) == set(ENTRY))
        check(all(not day["n"] % 16 for day in s["days"]))
        audit(total)
        for rows in (s["days"], s["gaps"].values(), s["entry"].values()):
            for row in rows:
                audit(row)
            check(combine(rows) == total)
        for gap, row in s["gaps"].items():
            check(row["known"] == (0 if gap == "no_b" else row["n"]))
            if gap != "no_b":
                check(row["away_known"] == (0 if gap == "no_a" else row["n"]))
    return doc


def rescue(sample):
    """Exploratory, after seeing the results. Always verify at B if A is missing."""
    t = sample["total"]
    probes = t["n"] - t["away_known"] + t["arms"]["away"]["issued"]
    hits = t["arms"]["gated"]["hit"] + sample["gaps"]["no_a"]["target"]
    check(0 <= hits <= probes <= t["n"] and hits <= t["target"])
    return {"b_checks": probes, "hit": hits, "miss": t["target"] - hits}


def verify():
    data = OUT.read_bytes()
    doc = json.loads(data)
    check(sha(data) == RESULT and encode(doc) == data)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for pair, sample in doc["samples"].items():
        row = sample["total"]
        print(
            pair,
            row["target"],
            {k: (v["hit"], v["outside"]) for k, v in row["arms"].items()},
        )

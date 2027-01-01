"""Matched late correction vs a shared upstream mistake on a private shop."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_bridge_woo as w

PLAN = w.PLAN.with_name("catch-bridge-woo-recheck-plan.ko.md")
FILE = w.FILE.with_name("catch-bridge-woo-recheck.json")
WAVE = "c15839d43302d86d0f1d0ff180f8624dacfd568409d77d8c2e811a88e6b917d0"
GROUPS = {
    "sound": ("steady", "pause", "no_break", "unchanged"),
    "repaired": ("stale_id", "missing_id", "wrong_id", "quiet", "swapped"),
    "unrepaired": ("stale_id", "missing_id", "wrong_id"),
}
POLICIES = ("cached", "absent", "conflict", "capacity", "all", "abstain")
SPECIAL = {
    "unchanged": (w.ORDINARY, w.ORDINARY, False, False),
    "quiet": (w.ORDINARY, w.ORDINARY, False, False),
    "swapped": (w.ORDINARY, w.FRESH, False, True),
}


def case(group, name, flip):
    x, y, o, p = SPECIAL[name] if name in SPECIAL else w.CASES[name]
    step = -1 if flip else 1
    first = [x, y][::step]
    gap = [w.REGULAR if flag else None for flag in [o, p][::step]]
    # Controlled seller update happens before any policy is evaluated.
    later = [w.FRESH, w.ORDINARY][::step] if group == "repaired" else first
    return gap, first, later


def sources():
    return {
        **w.sources(),
        "extra": w.digest(Path(__file__).read_bytes()),
        "extra_plan": w.digest(PLAN.read_bytes()),
        "reference": w.digest(w.FILE.read_bytes()),
    }


def design():
    return [
        (group, name, flip)
        for group, names in GROUPS.items()
        for name in names
        for flip in (0, 1)
    ]


def measure():
    with w.store() as s:
        rows = []
        for group, name, flip in design():
            gap, first, later = case(group, name, flip)
            s.write(w.BASE)
            old = w.collect(s)
            if any(gap):
                s.write(gap)
            s.write(first)
            held = w.collect(s)
            if later != first:
                s.write(later)
            origin = w.collect(s)
            rows.append([group, name, flip, old, held, origin])
    return {
        "rows": rows,
        "sources": sources(),
        "anchor": s.anchor,
        "before": s.before,
        "after": s.after,
        "versions": s.versions,
    }


def view(old, current):
    # Return no label, case name, ordering of writes, clock or experiment counter.
    changed = []
    missing = False
    conflict = False
    for i, (a, b) in enumerate(zip(old["items"], current["items"], strict=True)):
        token = b["field"]["episode"]
        missing |= not token
        new = bool(token and token != a["field"]["episode"])
        if new:
            changed.append(i)
        conflict |= new != (b["auto"][1] > a["auto"][1])
    return changed, missing, conflict


def decide(policy, current, read_batch):
    changed, missing, conflict = current
    refresh = {
        "cached": False,
        "absent": missing,
        "conflict": missing or conflict,
        "capacity": missing or conflict or len(changed) > 1,
        "all": True,
        "abstain": missing or conflict or len(changed) > 1,
    }[policy]
    if refresh:
        changed, missing, conflict = read_batch()
    if policy == "abstain" and (conflict or missing or len(changed) > 1):
        return refresh, None
    return refresh, next(iter(changed), None)


def stats(rows, policy):
    result = {"eligible": 0, "extra": 0, "hits": 0, "old": 0}
    for _, name, flip, old, held, origin in rows:
        used, selected = decide(
            policy, view(old, held), lambda a=old, b=origin: view(a, b)
        )
        result["extra"] += int(used)
        correct = flip if name != "unchanged" else None
        result["eligible"] += int(correct is not None)
        if selected is not None:
            result["hits" if selected == correct else "old"] += 1
    return result


def ceiling(wave):
    # Stronger than a real predictor: forgive any daily fit error that doesn't
    # cause contradictory targets under an identical pair of observations.
    groups = defaultdict(lambda: defaultdict(Counter))
    for name, flip, a, b in wave["trials"]:
        if name in w.FAULTS or not w.tally([(name, flip, a, b)], "always", 2)["known"]:
            continue
        seen = []
        for snapshot in (a, b):
            seen.append(
                [
                    snapshot["hash"][0],
                    [
                        [v["html"], v["ld_hash"], v["cart"]["total"]]
                        for v in snapshot["items"]
                    ],
                ]
            )
        transitions = [
            new["auto"][1] - prior["auto"][1]
            for prior, new in zip(a["items"], b["items"], strict=True)
        ]
        for key, extra in [
            ("native", []),
            ("counter", transitions),
            ("seller", [a["hash"][1], b["hash"][1]]),
        ]:
            groups[key][w.digest(w.encode([seen, extra]))][flip] += 1
    return {
        key: {
            "groups": len(c),
            "best": sum(max(pair.values()) for pair in c.values()),
            "conflicts": sum(len(pair) > 1 for pair in c.values()),
            "eligible": sum(pair.total() for pair in c.values()),
        }
        for key, c in groups.items()
    }


def analyze(r):
    w.exact(r["sources"], sources())
    w.need(r["sources"]["reference"] == WAVE)
    w.exact(r["before"], r["after"])
    w.need(r["after"]["orders"] == 0)
    wave = json.loads(w.FILE.read_bytes())
    w.verify(wave)
    w.exact(wave["versions"], r["versions"])
    rows = r["rows"]
    w.exact([row[:3] for row in rows], design())
    for group, name, flip, a, b, c in rows:
        gap, first, later = case(group, name, flip)
        for data, expected in [(a, w.BASE), (b, first), (c, later)]:
            w.check_read(data, expected, 4000, r["anchor"])
            w.need(data["hash"][0] == a["hash"][0])
            for i, item in enumerate(data["items"]):
                w.need(item["ld_hash"] == a["items"][i]["ld_hash"])
                w.exact(
                    item["auto"],
                    [
                        True,
                        a["items"][i]["auto"][1] + int(data is not a and bool(gap[i])),
                    ],
                )
        w.need((b["hash"][1] != c["hash"][1]) == (group == "repaired"))
    return {
        "ceilings": ceiling(wave),
        "policies": {
            policy: {
                g: stats([row for row in rows if row[0] == g or g == "all"], policy)
                for g in (*GROUPS, "all")
            }
            for policy in POLICIES
        },
    }


def verify(r):
    measured = analyze(r)
    w.exact(measured, r["summary"])
    return measured


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure or args.replay:
        report = measure()
        report["summary"] = analyze(report)
        if args.measure:
            FILE.write_bytes(w.encode(report) + b"\n")
        else:
            w.exact(verify(json.loads(FILE.read_bytes())), report["summary"])
    else:
        report = json.loads(FILE.read_bytes())
    print(json.dumps(verify(report)))


if __name__ == "__main__":
    main()

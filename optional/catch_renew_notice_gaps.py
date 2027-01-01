"""Recover only when the latest regular observation is known despite an earlier gap."""

import json
import sys
from collections import Counter

from . import catch_renew_notice as n

OUT = n.OUT.with_name("catch-renew-notice-gaps.json")
PLAN = n.ext.ROOT / "research/catch-renew-notice-gaps-plan.ko.md"
PIN = "4cb90efc1cba853a71a5948efbff69ceb56da0a1e0ac4ad5a2d06fc7f4a995c9"
RESULT = "c24ecc00a7a52578244b2086455b045844e7bde0bc8ea9a618f3a5159ce1477b"


def classify(path):
    n.check(len(path) >= 2 and path[0] > 0)
    if path[-1] == 0:
        return "missing_end"
    if path[-1] < 0 or path[-1] > path[0]:
        return "outside_price"
    for v in reversed(path[1:-1]):
        if v == 0:
            return "missing_proof"
        if v < 0:
            return "eligible" if path[-1] < -v else "outside_proof"
    return "outside_proof"


def analyze(panels, gap):
    cols = (
        "eligible",
        "outside_price",
        "outside_proof",
        "missing_end",
        "missing_proof",
    )
    stats = {k: dict.fromkeys(cols, 0) for k in ("complete", "broken")}
    totals = Counter(lists=0, known=0, possible=0, primary=0, ambiguous=0)
    for start in range(len(panels) - gap):
        items = sorted(
            (k for k, v in panels[start].items() if v > 0),
            key=lambda k: n.sha(n.encode(k)),
        )[:512]
        for j in range(0, len(items), 32):
            primary = known = missing = False
            for key in items[j : j + 32]:
                path = [p.get(key, 0) for p in panels[start : start + gap + 1]]
                label = classify(path)
                complete = all(path)
                if complete:
                    n.check((label == "eligible") == n.oracle(path))
                stats["complete" if complete else "broken"][label] += 1
                primary |= complete and label == "eligible"
                known |= label == "eligible"
                missing |= label in ("missing_end", "missing_proof")
            totals.update(
                lists=1,
                known=int(known),
                possible=int(known or missing),
                primary=int(primary),
                ambiguous=int(missing),
            )
    return {**stats, "totals": dict(totals)}


def replay():
    result = {}
    for name in n.DATA:
        _, rows = n.load(name)
        result[name] = {str(gap): analyze(rows, gap) for gap in n.GAPS}
    return validate({"plan": PIN, "raw": n.RESULT, "groups": result})


def validate(doc):
    baseline = n.verify()
    n.check(doc["plan"] == PIN == n.sha(PLAN.read_bytes()) and doc["raw"] == n.RESULT)
    n.check(doc["groups"].keys() == baseline.keys())
    for name, group in doc["groups"].items():
        n.check(group.keys() == baseline[name].keys())
        for gap, summary in group.items():
            prior = baseline[name][gap]["denominators"]
            a, b, t = summary["complete"], summary["broken"], summary["totals"]
            for r in (a, b, t):
                n.check(all(type(v) is int and v >= 0 for v in r.values()))
            n.check(
                a.keys() == b.keys() and a["missing_end"] == a["missing_proof"] == 0
            )
            n.check(
                sum(a.values()) == prior["complete"]
                and a["eligible"] == prior["eligible"]
            )
            n.check(sum(b.values()) + sum(a.values()) == prior["enrolled"])
            n.check(t["lists"] == prior["lists"] + prior["empty"])
            n.check(
                prior["target_lists"]
                == t["primary"]
                <= t["known"]
                <= t["possible"]
                <= t["lists"]
            )
            n.check(t["known"] - t["primary"] <= b["eligible"])
            n.check(t["possible"] - t["known"] <= t["ambiguous"] <= t["possible"])
            n.check(t["ambiguous"] <= b["missing_end"] + b["missing_proof"])
    return doc


def verify():
    raw = OUT.read_bytes()
    n.check(n.sha(raw) == RESULT)
    return validate(json.loads(raw))


if __name__ == "__main__":
    n.check(sys.argv[1:] in ([], ["--replay"]))
    saved = verify()
    if sys.argv[1:]:
        n.check(n.encode(replay()) == n.encode(saved))
    print(json.dumps(saved["groups"]["supplement"]["7"]))

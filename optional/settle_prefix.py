"""Compare fee-blind waiting rules. No historical or hidden selection enters routing."""

import argparse
import hashlib
import json
from collections import Counter
from functools import lru_cache

from optional import settle_prefix_input as panel

REPORT = panel.REPORT.with_name("settle-prefix.json")
ARMS = (
    "all",
    "prefix",
    "first",
    "candidates",
    "bounded",
    "through_last",
    "through_sure",
    "adaptive",
    "guard_only",
)
DENOM = 1000
MAX = 1500


def first(mask):
    return mask & -mask


def prefix(mask):
    return first(mask) * 2 - 1 if mask else 7


def route(arm, public, sure, slack=1200):
    """Bits ordered A to C. 'sure' is public only with a binding maximum fee."""
    last = (1 << public.bit_length()) - 1
    return {
        "through_last": last,
        "through_sure": last & prefix(sure),
        "adaptive": last if slack >= 1000 else prefix(public),
        "all": 7,
        "prefix": prefix(public),
        "first": first(public),
        "candidates": public,
        "bounded": public & prefix(sure),
        "guard_only": 0,
    }[arm]


def pick(public, safe, charged):
    return first(public & (safe | ~charged))


def attempt(ideal, selected, changed, busy, wait, slack, guard):
    # One address update, one item and at most one final confirmation.
    if wait > min(MAX, slack):
        return "declined", 0, False
    item = ideal if wait else selected
    if not item:
        return "empty", 1, False
    unfinished = not wait and bool(prefix(item) & busy)
    if guard and unfinished:
        return "held", 3, True
    accurate = item == ideal and (wait > 0 or not changed & item)
    return ("right" if accurate else "wrong"), 3, unfinished


@lru_cache
def weights(rate):
    panel.check(0 <= rate <= 10)
    return tuple(
        (i, rate ** i.bit_count() * (10 - rate) ** (3 - i.bit_count()))
        for i in range(8)
    )


def simulate(
    counts,
    rate=5,
    fee="small",
    cancel=False,
    guard=True,
    missing=False,
    understate=False,
):
    rows = {s: {m: Counter() for m in ARMS} for s in (600, 1200)}
    cohort = Counter()
    for line, n in counts.items():
        e, small, big, active = map(int, line)
        sure = small if fee == "small" else big
        limit = small if understate else sure
        hint = 0 if missing else active
        changes = 0 if cancel else active
        waits = {
            s: {a: 1000 if route(a, e, limit, s) & hint else 0 for a in ARMS}
            for s in rows
        }
        for paid, mass in weights(rate):
            if not mass:
                continue
            w = n * mass
            current = pick(e, sure, paid)
            after = paid ^ changes
            target = pick(e, sure, after)
            stable = bool(current and current == target and not current & changes)
            cohort["stable"] += w * stable
            cohort["single_unit"] += w * (e.bit_count() == 1)
            cohort["n"] += w
            cohort["can"] += w * bool(target)
            cohort["no_pick"] += w * (not current)
            cohort["shift"] += w * bool(current and current != first(e))
            cohort["later_relevant"] += w * bool(
                current and active & prefix(current) and not active & prefix(e)
            )
            for slack, arms in rows.items():
                for arm, metrics in arms.items():
                    wait = waits[slack][arm]
                    metrics["paused"] += w * (0 < wait <= slack)
                    state, private, unfinished = attempt(
                        target, current, changes, active, wait, slack, guard
                    )
                    metrics[state] += w
                    metrics["stable_right"] += w * (stable and state == "right")
                    metrics["http"] += w * (2 + private)
                    metrics["late_guard_needed"] += w * unfinished
                    if target and state != "right":
                        metrics["loss_" + state] += w

    def normalize(row):
        return {k: v / DENOM for k, v in row.items()}

    return {
        "cohort": normalize(cohort),
        "by_slack": {
            str(s): {arm: normalize(m) for arm, m in arms.items()}
            for s, arms in rows.items()
        },
    }


def check_scores(report):
    for key, value in report.items():
        n = value["cohort"]["n"]
        can = value["cohort"]["can"]
        for slack, arms in value["by_slack"].items():
            for metrics in arms.values():
                m = Counter(metrics)
                panel.check(
                    abs(
                        sum(
                            m[k]
                            for k in ("declined", "empty", "held", "right", "wrong")
                        )
                        - n
                    )
                    < 1e-5
                )
                panel.check(
                    abs(
                        sum(v for k, v in m.items() if k.startswith("loss_"))
                        + m["right"]
                        - can
                    )
                    < 1e-5
                )
                panel.check(2 * n <= m["http"] <= 5 * n)
                panel.check(
                    0 <= m["stable_right"] <= min(m["right"], value["cohort"]["stable"])
                )
                if slack == "600":
                    panel.check(m["stable_right"] == m["right"])
                if "unguarded" not in key:
                    panel.check(m["wrong"] == 0)
            if slack == "1200":
                panel.check(arms["all"].get("declined", 0) == 0)
                if "missing" not in key:
                    panel.check(arms["all"]["right"] == can)
            if slack == "600" and "unguarded" not in key:
                panel.check(arms["prefix"]["right"] == arms["guard_only"]["right"])
            if slack == "1200" and "missing" not in key:
                panel.check(arms["through_last"]["right"] == can)
                if key != "understated":
                    panel.check(arms["through_sure"]["right"] == can)


def bounds(counts):
    """Unknown fee allocation, shared across all six orders of each triple."""
    types = Counter()
    for code, weight in counts.items():
        e, safe, _, active = map(int, code)
        key = tuple(
            sorted((bool(e & b), bool(safe & b), bool(active & b)) for b in (1, 2, 4))
        )
        types[key] += weight
    totals = Counter()
    for group, n in types.items():
        panel.check(n % 6 == 0)
        public, safe, active = (
            sum(1 << j for j, flags in enumerate(group) if flags[k]) for k in range(3)
        )
        gains = []
        losses = []
        # Every editing item can be charged or waived afterwards, including no change.
        for paid in range(8):
            for after in range(8):
                if (paid ^ after) & ~active:
                    continue
                gain = loss = 0
                for order in panel.INDEX:
                    indices = [1 << i for i in order]
                    allowed = [b for b in indices if b & public]
                    old = next((b for b in allowed if b & (safe | ~paid)), 0)
                    available = bool(public & (safe | ~after))

                    def blocked(index_bits, active=active, indices=indices):
                        return any(
                            b & active for b in indices[: indices.index(index_bits) + 1]
                        )

                    if not active or blocked(allowed[0]):
                        continue
                    early_ok = old and not blocked(old)
                    gain += int(early_ok)
                    loss += int(available and not early_ok)
                gains.append(gain)
                losses.append(loss)
        for name, values in (("short_gain", gains), ("long_loss", losses)):
            totals[name + "_min"] += n // 6 * min(values)
            totals[name + "_max"] += n // 6 * max(values)
    return dict(totals)


def build(data):
    c = panel.combine(data, panel.source.OLD)
    test = panel.combine(data, [panel.source.NEW])
    tied = Counter()
    for line, n in c.items():
        tied["700" + line[-1]] += n
    result = {
        "tied": simulate(tied),
        "all_pass": simulate({k: v for k, v in c.items() if k[0] == "7"}),
        "base": simulate(c),
        "complete": simulate(panel.combine(data, panel.source.OLD, True)),
        "additional": simulate(test),
        "all_free_initial": simulate(c, rate=0),
        "frequent": simulate(c, rate=9),
        "large": simulate(c, fee="large"),
        "understated": simulate(c, fee="large", understate=True),
        "cancelled": simulate(c, cancel=True),
        "missing": simulate(c, missing=True),
        "unguarded": simulate(c, guard=False),
        "unguarded_missing": simulate(c, missing=True, guard=False),
    }
    for key, profiles in (("base", c), ("additional", test), ("tied", tied)):
        result[key]["bounds"] = bounds(profiles)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    raw = panel.REPORT.read_bytes()
    panel.check(hashlib.sha256(raw).hexdigest() == panel.EXPECTED)
    data = json.loads(raw)
    panel.verify(data)
    result = build(data)
    check_scores(result)
    if args.save:
        REPORT.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    panel.check(result == json.loads(REPORT.read_bytes()))
    for key, group in result.items():
        print(key, group["cohort"])
        for slack, arms in group["by_slack"].items():
            print(" ", slack, {arm: v.get("right", 0) for arm, v in arms.items()})


if __name__ == "__main__":
    main()

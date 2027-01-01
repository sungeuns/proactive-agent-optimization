"""Exploratory use of an already-requested price as a signal for other markets."""

import argparse
import hashlib
import json
from pathlib import Path

from optional.store_prices import (
    EVENTS,
    MANIFEST,
    ROOT,
    aggregate,
    comparisons,
    outcome,
    prioritize,
    qualifies,
    remember,
    scan,
    validate_files,
)

REPORT = ROOT / "results/store-followup.json"


def badge(base, first, second, old, new, threshold):
    known = base.keys() & first.keys()
    exact = {k for k in known if qualifies(base[k], first[k], threshold)}
    tagged = {k for k in known if new.get(k) is not None and new[k] >= threshold}
    lowered = {k for k in tagged if first[k] < base[k]}
    crossed = {k for k in tagged if old.get(k) is not None and old[k] < threshold}
    wrong = tagged - exact
    rules = {
        "label": tagged,
        "label_and_lower": lowered,
        "new_label": crossed,
        "observed": exact,
    }
    result = {
        "known": len(known),
        "missing_price": len(base) - len(known),
        "missing_badge": sum(new.get(k) is None or old.get(k) is None for k in known),
        "qualifying": len(exact),
        "no_baseline": len(first) - len(known),
        "false_label_detail": {
            "increased": sum(first[k] > base[k] for k in wrong),
            "unchanged": sum(first[k] == base[k] for k in wrong),
            "lowered": sum(first[k] < base[k] for k in wrong),
        },
        "next_observation": {
            "raised": sum(k in second and second[k] > first[k] for k in exact),
            "lowered": sum(k in second and second[k] < first[k] for k in exact),
            "lost": sum(
                k in second and not qualifies(base[k], second[k], threshold)
                for k in exact
            ),
        },
        "rules": {},
    }
    for name, selected in rules.items():
        good = selected & exact
        result["rules"][name] = {
            "candidates": len(selected),
            "qualified": len(good),
            "false": len(selected - exact),
            "missed": len(exact - selected),
            "same_later": sum(first[k] == second.get(k) for k in good),
            "missing_later": sum(k not in second for k in good),
        }
    return result


def enrollment(apps):
    return [
        sorted(
            range(k + 1, k + 8),
            key=lambda v: hashlib.sha256(f"enrolled-v1/{v}".encode()).digest(),
        )
        for k in apps
    ]


def cohorts(groups, history_order, base, first, second, third, size):
    probes = {group[0] for group in groups}
    chosen = {k for group in groups for k in group[:size]}
    history = [k for k in history_order if k in chosen]
    other = [k for k in history if k not in probes]
    signals = {k // 8 for k in probes if qualifies(base[k], first.get(k))}
    prioritized = sorted(other, key=lambda k: k // 8 not in signals)
    early = {k: outcome(base[k], first.get(k), second.get(k)) for k in history}
    late = {k: outcome(base[k], second.get(k), third.get(k)) for k in history}
    joint = {k: (early if k in probes else late)[k] for k in history}
    limits = {
        "plus10": min(len(history), len(probes) + len(history) // 10),
        "quarter": len(history) // 4,
        "half": len(history) // 2,
    }
    budgets = {}
    for key, cap in limits.items():
        if cap < len(probes):
            continue
        extra = cap - len(probes)
        with_signals = probes.union(prioritized[:extra])
        no_signals = probes.union(other[:extra])
        budgets[key] = {
            "history_early": aggregate(history[:cap], early, 0),
            "history_late": aggregate(history[:cap], late, 0),
            "same_clock": aggregate(no_signals, joint, 0),
            "shared": aggregate(with_signals, joint, 0),
            "shared_minus_same_clock": comparisons(with_signals, no_signals, joint),
        }
    return {
        "products": len(probes),
        "eligible_market_pairs": len(history),
        "signals": len(signals),
        "budgets": budgets,
    }


def run(folder):
    files = validate_files(json.loads(MANIFEST.read_bytes()))
    best = {}
    events = {}
    for i, name in enumerate(EVENTS):
        scans = []
        old, new = {}, {}
        for j, r in enumerate(files[i * 9 : i * 9 + 9]):
            data, _ = scan(folder, r, {3: old, 4: new}.get(j))
            scans.append(data)
        remember(best, scans[:3])
        base, first, second, third = scans[3:7]
        apps, _, orders = prioritize(base, best, {})
        groups = enrollment(apps)
        events[name] = {
            "badge": {
                str(t): badge(base, first, second, old, new, t) for t in (10, 20, 50)
            },
            "overlap": {
                str(size): cohorts(
                    groups, orders["local_history"], base, first, second, third, size
                )
                for size in (1, 2, 4, 7)
            },
        }
        remember(best, scans[3:])
    return events


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(args.folder), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif args.check:
        if REPORT.read_text(encoding="utf8") != output:
            raise SystemExit("Reproduction differs")
    else:
        print(output, end="")

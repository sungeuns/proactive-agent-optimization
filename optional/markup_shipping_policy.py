"""Post-hoc selection policies over the same observed checkout histories."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import product

from docs.downloads import offerwatch_rate as checker

from . import markup_shipping as lab

OUT = lab.OUT.with_name("markup-shipping-policy.json")
POLICIES = checker.POLICIES


def score(history, policy):
    return checker.score(history, policy, lab.LIMIT)


def compare(histories):
    # Histories contain one or two chances. At the first read a policy conditioned
    # only on this tuple must make the same decision for every member of the group.
    groups = defaultdict(list)
    counts = {policy: Counter() for policy in POLICIES}
    for rows in histories:
        before, current, *_ = rows
        lab.need(2 <= len(rows) <= 3 and before["total"] > lab.LIMIT)
        lab.need(len({r["sku"] for r in rows}) == 1)
        lab.need(all(r["unit"] <= lab.LIMIT for r in rows[1:]))
        observed = (
            before["sku"],
            before["unit"],
            before["shipping"],
            before["total"],
            current["unit"],
        )
        outcomes = {k: score(rows, k) for k in POLICIES}
        for k, v in outcomes.items():
            counts[k].update(v)
        groups[observed].append((outcomes["first"]["hits"], outcomes["second"]["hits"]))
    splits = []
    for features, outcomes in sorted(groups.items()):
        first, second = map(sum, zip(*outcomes, strict=True))
        splits.append(
            {
                "observed": features,
                "watches": len(outcomes),
                "first": first,
                "second": second,
            }
        )
    return {
        "policies": counts,
        "first_read_groups": splits,
        "best_without_fee_or_horizon": sum(
            max(r["first"], r["second"]) for r in splits
        ),
    }


def report():
    verified = lab.report()
    histories = []
    for name in lab.RUNS:
        pages = lab.pages(json.loads(lab.measured(name).read_bytes())["pages"])
        histories.extend(
            [pages[phase, key] for phase in phases]
            for phases, key in product(lab.ROUNDS, lab.KEYS)
        )
    return {
        "kind": "post-hoc quote selection only, no delivery or display model",
        "sources": verified["measured_sha256"],
        "watches": len(histories),
        **compare(histories),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = json.dumps(report(), indent=2) + "\n"
    if args.write:
        OUT.write_text(doc, encoding="utf8")
    if OUT.read_text(encoding="utf8") != doc:
        raise SystemExit("Recheck shipping policies")
    print("Checked selection policies over recorded histories")


if __name__ == "__main__":
    main()

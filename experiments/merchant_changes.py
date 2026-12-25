"""Exploratory merchant changes on the previously examined synthetic follow-up."""

import argparse
import json
from collections import defaultdict

if __package__:
    from . import field, field_followup
else:
    import field
    import field_followup


REPORT = field.REPORT.with_name("merchant-changes.json")
ARMS = {
    "baseline": (False, False),
    "disclose": (True, False),
    "current": (False, True),
    "both": (True, True),
}
PAIRS = (
    ("disclose", "baseline"),
    ("current", "baseline"),
    ("both", "baseline"),
    ("both", "current"),
    ("both", "disclose"),
)
CAP = 4


def apply(case, disclose, current):
    revisions = case.revisions
    if disclose:
        revisions = tuple(r._replace(known=True) for r in revisions)
    return case._replace(
        revisions=revisions, quote_lag=0 if current else case.quote_lag
    )


class Panel:
    def __init__(self):
        self.arms = {name: field.Totals() for name in ARMS}
        self.pairs = {
            a + "_vs_" + b: dict.fromkeys(
                (
                    "gained",
                    "lost",
                    "timely_gained",
                    "timely_lost",
                    "invalid_created",
                    "invalid_prevented",
                ),
                0,
            )
            for a, b in PAIRS
        }

    def add(self, eligible, sent, received, outcomes):
        for name, (trace, score) in outcomes.items():
            self.arms[name].add(eligible, sent, received, trace, score)
        for a, b in PAIRS:
            left, right = outcomes[a][1], outcomes[b][1]
            d = self.pairs[a + "_vs_" + b]
            for gain, loss, x, y in (
                ("gained", "lost", left.delay is not None, right.delay is not None),
                (
                    "timely_gained",
                    "timely_lost",
                    left.delay is not None and left.delay <= 900,
                    right.delay is not None and right.delay <= 900,
                ),
                (
                    "invalid_created",
                    "invalid_prevented",
                    left.invalid > 0,
                    right.invalid > 0,
                ),
            ):
                if x != y:
                    d[gain if x else loss] += 1

    def result(self):
        arms = {k: v.result() for k, v in self.arms.items()}
        for arm in arms.values():
            arm["coverage_pct"] = (
                round(100 * arm["hits"] / arm["eligible"], 4)
                if arm["eligible"]
                else None
            )
        return {"arms": arms, "pairs": self.pairs}


def generate(count=field.CASES, merchants=None):
    all_cases = Panel()
    scenarios = defaultdict(Panel)
    unknown = lagged = overlap = n = 0
    for seed in field_followup.SEEDS:
        for case in field.histories("holdout", seed, count, merchants):
            n += 1
            hidden = any(not r.known for r in case.revisions)
            unknown += hidden
            lagged += case.quote_lag > 0
            overlap += hidden and case.quote_lag > 0
            truth = field.oracle(case)
            outcomes = {}
            for name, switches in ARMS.items():
                altered = apply(case, *switches)
                trace = field.play(altered, "adaptive", CAP)
                # Only the observation path changes. Grade against the original ledger.
                outcomes[name] = trace, field.grade(case, truth, trace)
            arrived = sum(at >= 0 for _, _, at in case.packets)
            for panel in (all_cases, scenarios[case.scenario]):
                panel.add(bool(truth), len(case.packets), arrived, outcomes)
    return {
        "exploratory_reuse": True,
        "synthetic": True,
        "seeds": field_followup.SEEDS,
        "n": n,
        "policy": "adaptive",
        "read_cap": CAP,
        "checkout_bypass": False,
        "timely_limit_inclusive_s": 900,
        "histories_hidden": unknown,
        "histories_lagged": lagged,
        "histories_both": overlap,
        "overall": all_cases.result(),
        "scenarios": {k: v.result() for k, v in sorted(scenarios.items())},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    prior = json.loads(field_followup.REPORT.read_text(encoding="utf-8"))
    baseline = report["overall"]["arms"]["baseline"]
    if any(
        prior["caps"]["4"]["policies"]["adaptive"][k] != v
        for k, v in baseline.items()
        if k != "coverage_pct"
    ):
        raise SystemExit("Baseline differs from the original four-read follow-up")
    data = (
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()
    if args.check:
        if REPORT.read_bytes() != data:
            raise SystemExit("Merchant comparison differs from saved replay")
    else:
        REPORT.write_bytes(data)
    print(
        report["n"], "reused synthetic histories", len(report["scenarios"]), "scenarios"
    )


if __name__ == "__main__":
    main()

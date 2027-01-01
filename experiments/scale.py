"""Fresh synthetic holdouts for the merchant repair and final display check."""

import argparse
import json
from collections import Counter, defaultdict
from typing import NamedTuple

from . import field, merchant_changes

SEEDS = (81173, 82183, 83189, 84191, 85193, 86197, 87199)
RECOVERY_SEEDS = (88307, 89317, 90329)
CAP = 4
REPORT = field.REPORT.with_name("scale.json")
PRIMARY = "repaired_1s"
BASELINE = "adaptive"


class Arm(NamedTuple):
    policy: str = "adaptive"
    merchant: str = "original"
    final_gap: int | None = None
    stock_wakes: bool = False


ARMS = {
    "fixed": Arm("fixed"),
    "fixed_repaired": Arm("fixed", "repaired"),
    BASELINE: Arm(),
    "disclosed": Arm(merchant="disclosed"),
    "repaired": Arm(merchant="repaired"),
    "original_1s": Arm(final_gap=1),
    PRIMARY: Arm(merchant="repaired", final_gap=1),
    "repaired_15s": Arm(merchant="repaired", final_gap=15),
}
RECOVERY = {
    PRIMARY: ARMS[PRIMARY],
    "in_stock": ARMS[PRIMARY]._replace(stock_wakes=True),
}


class Outcome(NamedTuple):
    trace: field.Trace
    score: field.Score
    finals: int
    callbacks: int
    received: int

    @property
    def timely(self):
        return self.score.delay is not None and self.score.delay <= 900


def stock_wakes(case):
    # Only the publisher's candidate notifications change. A revision can
    # invalidate a pending quote even when it generates no wake-up.
    packets = tuple(p for p in case.packets if case.revisions[p[1]].stock)
    return case._replace(packets=packets)


def observe(case, truth, arms=ARMS):
    merchants = {
        "original": case,
        "disclosed": merchant_changes.apply(case, disclose=True, current=False),
        "repaired": merchant_changes.apply(case, disclose=True, current=True),
    }
    outcomes = {}
    for name, arm in arms.items():
        source = merchants[arm.merchant]
        if arm.stock_wakes:
            source = stock_wakes(source)
        packets = () if arm.policy == "fixed" else source.packets
        finals = []
        trace = field.play(
            source,
            arm.policy,
            CAP,
            backoff=300,
            final="checkout" if arm.final_gap is not None else None,
            gap=arm.final_gap or 0,
            final_reads=finals,
        )
        if len(trace.queries) > CAP:
            raise ValueError(f"Read cap exceeded for {case.id} in {name}")
        outcomes[name] = Outcome(
            trace,
            field.grade(case, truth, trace),
            len(finals),
            len(packets),
            sum(at >= 0 for _, _, at in packets),
        )
    return outcomes


def compare(counts, left, right):
    a, b = left.score, right.score
    for gain, loss, first, second in (
        ("gained", "lost", a.delay is not None, b.delay is not None),
        ("timely_gained", "timely_lost", left.timely, right.timely),
        ("invalid_created", "invalid_prevented", a.invalid > 0, b.invalid > 0),
    ):
        counts[gain] += first and not second
        counts[loss] += second and not first


class Panel:
    def __init__(self, arms, primary, references):
        self.primary = primary
        self.arms = {name: field.Totals() for name in arms}
        self.finals = Counter()
        self.pairs = {ref: Counter() for ref in references}

    def add(self, eligible, outcomes):
        for name, obs in outcomes.items():
            self.arms[name].add(
                eligible,
                obs.callbacks,
                obs.received,
                obs.trace,
                obs.score,
            )
            self.finals[name] += obs.finals
        for ref, counts in self.pairs.items():
            compare(counts, outcomes[self.primary], outcomes[ref])

    def result(self, compact=False):
        arms = {}
        for name, totals in self.arms.items():
            values = totals.result()
            if compact:
                keys = ("hits", "timely", "misses", "invalid", "reads", "requests")
                values = {key: values[key] for key in keys}
            arms[name] = values | {"final_reads": self.finals[name]}
        base = self.arms[self.primary].values
        return {
            "n": base["n"],
            "eligible": base["eligible"],
            "arms": arms,
            "primary_vs": self.pairs,
        }


def study(seeds, arms, primary, baseline, count, merchants):
    overall = Panel(arms, primary, (name for name in arms if name != primary))
    by_scenario = defaultdict(lambda: Panel(arms, primary, (baseline,)))
    by_seed = {}
    clusters = {"timely": {}, "invalid": {}}
    for seed in seeds:
        panel = Panel(arms, primary, (baseline,))
        shops = defaultdict(Counter)
        for case in field.histories("holdout", seed, count, merchants):
            truth = field.oracle(case)
            outcomes = observe(case, truth, arms)
            for group in (overall, panel, by_scenario[case.scenario]):
                group.add(bool(truth), outcomes)
            new, old = outcomes[primary], outcomes[baseline]
            shop = shops[case.merchant]
            shop["n"] += 1
            shop["eligible"] += bool(truth)
            shop["timely"] += new.timely - old.timely
            shop["invalid"] += new.score.invalid - old.score.invalid
        by_seed[str(seed)] = panel.result(compact=True)
        for metric, denominator in (("timely", "eligible"), ("invalid", "n")):
            clusters[metric][seed] = [(s[metric], s[denominator]) for s in shops.values()]
    return {
        "synthetic": True,
        "seeds": seeds,
        "read_cap": CAP,
        "timely_limit_inclusive_s": 900,
        "primary": primary,
        "baseline": baseline,
        "merchants": sum(len(group) for group in clusters["timely"].values()),
        "primary_minus_baseline_pp_95": {
            metric: field.paired_range(groups) for metric, groups in clusters.items()
        },
        "overall": overall.result(),
        "by_seed": by_seed,
        "by_scenario": {key: panel.result(compact=True) for key, panel in by_scenario.items()},
    }


def generate(count=field.CASES, merchants=None):
    report = study(SEEDS, ARMS, PRIMARY, BASELINE, count, merchants)
    report["recovery"] = study(RECOVERY_SEEDS, RECOVERY, "in_stock", PRIMARY, count, merchants)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Reproduce without writing")
    args = parser.parse_args()
    report = generate()
    data = (json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != data:
            raise SystemExit("Stored holdout results missing or inconsistent")
    else:
        REPORT.write_bytes(data)
    print(
        report["overall"]["n"],
        "synthetic histories plus",
        report["recovery"]["overall"]["n"],
        "in a separate recovery study",
    )

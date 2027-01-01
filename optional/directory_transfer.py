"""Two new monthly panels. Public drops are shortlist hints only, no real alerts."""

import argparse
import gzip
import json
import random
from collections import Counter, defaultdict

from . import directory_history as lab

REPORT = lab.ROOT / "results/directory-transfer.json"
PIN = {
    "2025-10": "261981d625594d4543b03d2c66ce7c58b914a33ef4def67e09aaad45099d9c05",
    "2026-10": "a2b9e0ef33f9e70f4d237dbab04839cadb6addc0398d8cc20e2882e599c830e6",
}
MODES = ("direct", "down", "large", "counts", "prices", "late", "only", "delta")
SPLIT = 14


def compressed(rows):
    raw = json.dumps(rows, separators=(",", ":")).encode()
    return len(gzip.compress(raw, compresslevel=6, mtime=0))


def public(before, current):
    """The publisher gets no watch set or target. Zero means an observation disappeared."""
    full, delta, lower = [], [], []
    down, large = Counter(), Counter()
    for s in sorted(before.keys() | current.keys()):
        old, new = before.get(s, {}), current.get(s, {})
        for i in sorted(old.keys() | new.keys()):
            p, q = old.get(i, 0), new.get(i, 0)
            if q:
                full.append((s, i, q))
            if p != q:
                delta.append((s, i, q))
            if 0 < q < p:
                lower.append((s, i, q))
                down[s] += 1
                large[s] += 10 * q <= 9 * p
    rows = {
        "all": full,
        "delta": delta,
        "prices": lower,
        "down": sorted(down),
        "large": [(s, int(large[s] > 0)) for s in sorted(down)],
        "counts": [(s, large[s], down[s]) for s in sorted(down)],
    }
    return rows


def rank(reader, local, mode, cycle, cap, bulletin, past):
    """Re-read a shop even for a candidate with an exact public price."""
    if mode in ("down", "large", "direct"):
        return reader.select(
            cycle,
            cap,
            set(bulletin["down"]) if mode != "direct" else None,
            {s for s, flag in bulletin["large"] if flag} if mode == "large" else None,
        )
    if mode == "counts":
        score = {s: (-big, -all_) for s, big, all_ in bulletin["counts"]}
    else:
        counts = Counter()
        rows = (
            past
            if mode == "late"
            else bulletin["delta" if mode == "delta" else "prices"]
        )
        for s, i, q in rows:
            if i in reader.pending.get(s, ()) and 0 < 10 * q <= 9 * local[s][i]:
                counts[s] += 1
        score = {s: (-n, 0) for s, n in counts.items()}
    ranked = sorted(
        (s for s in cycle if mode != "only" or s in score),
        key=lambda s: (score.get(s, (0, 0)), -reader.rate[s] * len(reader.pending[s])),
    )
    return set(ranked[: cap - 1])


def test_cohort(local, prior, frames):
    n = len(local)
    cap = max(1, n // 10)
    truth = {s: set(items) for s, items in local.items()}
    meta = Counter()
    trials = []
    for seed in lab.SEEDS:
        cycle = sorted(local)
        random.Random(seed).shuffle(cycle)
        trials.append(
            (
                cycle,
                {k: lab.ActiveReader(local, prior) for k in MODES},
                defaultdict(Counter),
            )
        )
    prior_drops = []
    for t, (prev, now, bulletin) in enumerate(frames):
        eligible = {}
        hits, gaps = Counter(), Counter()
        for s in local.keys() & now.keys():
            eligible[s] = {
                i
                for i in now[s].keys() & local[s].keys()
                if 10 * now[s][i] <= 9 * local[s][i]
            }
            first = eligible[s] & truth[s]
            truth[s].difference_update(first)
            hits[s] = len(first & prev.get(s, {}).keys())
            gaps[s] = len(first) - hits[s]
        meta.update(events=hits.total(), gaps=gaps.total())
        for cycle, agents, results in trials:
            offset = t * cap % n
            rotated = cycle[offset:] + cycle[:offset]
            for mode, reader in agents.items():
                selected = rank(
                    reader, local, mode, rotated, cap, bulletin, prior_drops
                )
                reader.observe(selected, eligible)
                if mode == "direct":
                    base = selected
                results[mode].update(
                    hits=sum(hits[s] for s in selected),
                    gaps=sum(gaps[s] for s in selected),
                    gained=sum(hits[s] for s in selected - base),
                    lost=sum(hits[s] for s in base - selected),
                    reads=len(selected) + (mode != "direct"),
                )
        prior_drops = bulletin["prices"]
    return {
        "sellers": n,
        "watches": sum(map(len, local.values())),
        "cap": cap,
        **meta,
        "arms": {
            k: {
                metric: [r[k][metric] for _, _, r in trials]
                for metric in trials[0][2][k]
            }
            for k in MODES
        },
    }


def replay(month):
    source = list(lab.daily(month, PIN[month]))
    original = lab.evaluate(source, SPLIT)
    lab.verify_panel(original)
    active = lab.explore(source, SPLIT)
    local, _, prior, _, _, _ = lab.training(iter(source), SPLIT)
    sizes = Counter()
    frames = []
    for before, after in zip(source[SPLIT - 1 : -1], source[SPLIT:], strict=True):
        rows = public(before, after)
        sizes.update({k: compressed(v) for k, v in rows.items()})
        del rows["all"]
        frames.append((before, after, rows))
    subset = defaultdict(dict)
    items = sorted((s, i) for s, L in local.items() for i in L)
    for s, i in random.Random(2727).sample(items, len(items) // 20):
        subset[s][i] = local[s][i]
    subprior = {s: prior[s] / len(local[s]) * len(L) for s, L in subset.items()}
    counts = [sum(map(len, L.values())) for L in source]
    return {
        "sha256": PIN[month],
        "daily_rows": counts,
        "bytes": dict(sizes),
        "full": test_cohort(local, prior, frames),
        "subset": test_cohort(subset, subprior, frames),
        "original": original,
        "reference": active["targets"]["10"],
    }


def verify(data):
    if data.keys() != PIN.keys():
        raise ValueError("Missing month")
    for month, report in data.items():
        lab.verify_panel(report["original"])
        if (
            report["sha256"] != PIN[month]
            or len(report["daily_rows"]) != 31
            or set(report["bytes"])
            != {"down", "large", "counts", "prices", "delta", "all"}
            or min(report["bytes"].values()) <= 0
        ):
            raise ValueError("Unexpected inputs")
        for field in ("events", "gaps", "sellers", "watches"):
            if report["full"][field] != report["original"]["population"][field]:
                raise ValueError("Mismatched population")
        for arm, proof in report["reference"]["arms"].items():
            if report["full"]["arms"][arm] != proof:
                raise ValueError("History replay changed")
        if report["subset"]["watches"] != report["full"]["watches"] // 20:
            raise ValueError("Invalid sample size")
        for key in ("full", "subset"):
            cohort = report[key]
            days = 31 - SPLIT
            cap = max(1, cohort["sellers"] // 10)
            if (
                cohort["cap"] != cap
                or set(cohort["arms"]) != set(MODES)
                or not 0 <= cohort["events"] + cohort["gaps"] <= cohort["watches"]
            ):
                raise ValueError("Invalid population")
            for name, arm in cohort["arms"].items():
                if set(arm) != {"hits", "gaps", "gained", "lost", "reads"} or any(
                    len(v) != len(lab.SEEDS)
                    or not all(type(x) is int and x >= 0 for x in v)
                    for v in arm.values()
                ):
                    raise ValueError("Missing counters")
                for j, h in enumerate(arm["hits"]):
                    base = cohort["arms"]["direct"]["hits"][j]
                    if not (
                        h == base + arm["gained"][j] - arm["lost"][j]
                        and arm["gained"][j] <= h
                        and h + arm["lost"][j] <= cohort["events"]
                        and arm["gaps"][j] <= cohort["gaps"]
                        and days <= arm["reads"][j] <= days * cap
                        and (name == "only" or arm["reads"][j] == days * cap)
                    ):
                        raise ValueError("Invalid paired results")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = (
        {m: replay(m) for m in PIN}
        if args.replay or args.save
        else json.loads(REPORT.read_bytes())
    )
    verify(data)
    raw = (json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n").encode()
    if args.save:
        REPORT.write_bytes(raw)
    elif raw != REPORT.read_bytes():
        raise ValueError("New panels differ")
    for month, report in data.items():
        print(month, report["bytes"])
        for name in ("full", "subset"):
            cohort = report[name]
            print(name, {k: v for k, v in cohort.items() if k != "arms"})
            print(
                {
                    k: [
                        sum(a[m]) / 4
                        for m in ("hits", "gaps", "gained", "lost", "reads")
                    ]
                    for k, a in cohort["arms"].items()
                }
            )


if __name__ == "__main__":
    main()

"""Counterfactual lookup budgets on verified synthetic sale times. No network or sends."""

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.merchant_cases import generate

SOURCE = Path(__file__).resolve().parents[2] / "results/woo-merchant-rehearsal.json"
OUTPUT = SOURCE.with_name("woo-watch-budget.json")
SPAN = 8 * 86400
STEP = 14 * 60
HANDOFF = 5
# seconds after the anchor. 14 min spacing leaves 60 s for display.
POLICIES = {
    "periodic": None,
    "plan_once": (30,),
    "saved_once": (30,),
    "plan_three": (30, 870, 1710),
    "saved_three": (30, 870, 1710),
    "plan_guard": (30, 810, 1590, 2370),
    "saved_guard": (30, 810, 1590, 2370),
    "saved_early": (-720, 60, 840, 1620, 2400),
    "day": None,
    "perfect_signal": (),
}
LAGS = (
    -1800,
    -900,
    0,
    30,
    31,
    300,
    870,
    871,
    900,
    1710,
    1711,
    1800,
    2370,
    2371,
    2400,
    2401,
)
SIZES = (1, 10, 98)


def rows(path):
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def panels():
    """Recover dates from the very inputs verified against actual Woo reads."""
    data = json.loads(SOURCE.read_bytes())
    if data["summary"]["drafts"] != 1470 or len(data["batches"]) != 15:
        raise ValueError("Incomplete rehearsal")
    with TemporaryDirectory() as parent:
        root = Path(parent) / "data"
        generate(root, data["seed"])
        if rows(root / "private/assignments.csv") != [
            {k: batch[k] for k in ("team", "campaign", "method", "sequence", "batch")}
            for batch in data["batches"]
        ]:
            raise ValueError("Rehearsal assignments changed")
        for batch in data["batches"]:
            packet = batch["batch"]
            plan = root / "merchant" / packet / "plan.csv"
            saved = root / "private" / packet / "import.csv"
            for path, name in ((plan, "plan"), (saved, "drafts")):
                if (
                    hashlib.sha256(path.read_bytes()).hexdigest()
                    != batch[name + "_sha256"]
                ):
                    raise ValueError("Unverified data")
            month = 4 + int(batch["campaign"])
            origin = datetime(2032, month, 1, 12, tzinfo=timezone.utc)

            def bounds(row, origin=origin):
                return tuple(
                    int(
                        (
                            datetime.strptime(
                                row["Date sale price " + col], "%Y-%m-%dT%H:%M:%SZ"
                            ).replace(tzinfo=timezone.utc)
                            - origin
                        ).total_seconds()
                    )
                    for col in ("starts", "ends")
                )

            drafts = {r["SKU"]: bounds(r) for r in rows(saved)}
            result, changed, absent = [], [], []
            for i, row in enumerate(rows(plan), 1):
                if row["SKU"] not in drafts:
                    absent.append(i)
                    continue
                p, q = bounds(row)
                a, b = drafts[row["SKU"]]
                if (p, q) != (a, b):
                    changed.append(i)
                if not (0 < a and a + max(LAGS) + 900 < min(b, SPAN)):
                    raise ValueError("Observation period cannot cover the target")
                result.append((p, a, b))
            if (len(result), changed, absent) != (
                98,
                batch["different"],
                batch["unavailable"],
            ):
                raise ValueError("Evidence disagreement")
            yield result


def trace(terms, lag, policy, phase=0, handoff=HANDOFF):
    """Return consumed checks, on-time indicator, and first positive delay if seen."""
    plan, saved, last = terms
    live = saved + lag
    offsets = POLICIES[policy]
    if policy == "day":
        # Observation starts at noon UTC. A date hint permits starting at midnight.
        midnight = (saved + 43200) // 86400 * 86400 - 43200
        phase = max(STEP, ((midnight + STEP - 1) // STEP) * STEP)
    if offsets is None:
        # The same query period regardless of current-price rendering or markup.
        if phase == 0:
            phase = STEP  # Enrollment at t=0 already includes the first read.
        count = max(0, (live - phase + STEP - 1) // STEP)
        checks = range(phase, min(phase + (count + 1) * STEP, SPAN), STEP)
    elif policy == "perfect_signal":
        # A free, lossless notice of activation. Count just the follow-up lookup.
        checks = (live,)
    else:
        anchor = saved if policy.startswith("saved_") else plan
        checks = tuple(anchor + d for d in offsets if 0 <= anchor + d < SPAN)
    if offsets is None:
        # First post-activation poll ends the run, even when too late.
        if checks and live <= checks[-1] <= last:
            delay = checks[-1] + handoff - live
            return checks, delay < 900 and live + delay <= last, delay
    else:
        for i, t in enumerate(checks):
            if live <= t <= last:
                delay = t + handoff - live
                return checks[: i + 1], delay < 900 and live + delay <= last, delay
    return checks, False, None


def evaluate(groups, lag, policy, handoff=HANDOFF):
    per_size = {str(s): 0 for s in SIZES}
    hits = reads = late = 0
    delays = []
    for group in groups:
        activity = []
        for terms in group:
            times, hit, delay = trace(terms, lag, policy, handoff=handoff)
            hits += hit
            reads += len(times)
            late += int(not hit and delay is not None)
            if hit:
                delays.append(delay)
            activity.append(times)
        for size in SIZES:
            for k in range(0, len(group), size):
                chunk = activity[k : k + size]
                # Include one initial listing per group under every policy.
                if size == 1:
                    count = len(chunk[0])
                elif policy == "periodic":
                    count = max(map(len, chunk))
                else:
                    count = len({t for series in chunk for t in series})
                per_size[str(size)] += 1 + count
    return {
        "timely": hits,
        "late": late,
        "no_positive": sum(map(len, groups)) - hits - late,
        "checks_excluding_enrollment": reads,
        "requests_with_enrollment": per_size,
        "max_timely_delay_s": max(delays, default=None),
    }


def run():
    groups = list(panels())
    phases = [
        sum((phase - a) % STEP + 90 < 900 for group in groups for _, a, _ in group)
        for phase in range(STEP)
    ]
    return {
        "basis": "hypothetical active offers, complete UTC knowledge where specified, no devices",
        "verified_draft_times": sum(map(len, groups)),
        "excluded_missing": 30,
        "period_s": STEP,
        "watch_horizon_s": SPAN,
        "handoff_s": HANDOFF,
        "periodic_phase_sweep_90s": {
            "phases": len(phases),
            "worst": min(phases),
            "best": max(phases),
            "mean": sum(phases) / len(phases),
        },
        "seconds_after_anchor": POLICIES,
        "lag_s": {
            str(lag): {p: evaluate(groups, lag, p) for p in POLICIES} for lag in LAGS
        },
        "slow_handoff_90s": {
            str(lag): {p: evaluate(groups, lag, p, 90) for p in POLICIES}
            for lag in (0, 31, 871, 1800)
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    report = run()
    if parser.parse_args().check:
        if json.loads(OUTPUT.read_bytes()) != json.loads(json.dumps(report)):
            raise SystemExit("Stale watch budgets")
    else:
        OUTPUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")

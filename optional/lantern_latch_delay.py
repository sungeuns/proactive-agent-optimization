"""Sensitivity of post-save screen time to lost and delayed revocations."""

from itertools import product

from .lantern_latch_recall import ROOT, canonical, load, need, verify

OUT = ROOT / "results/lantern-latch-delay.json"
DELAYS = (0, 10, 25, 50, 60, 65, 66, 67, 68, 75, 100, 200, 500, 1000)
RETRY = 40


def exposure(base, fast, delay, missing, retry=None):
    need(
        type(delay) is int
        and delay >= 0
        and (retry is None or type(retry) is int and retry > 0)
    )
    return sum(
        b if lost and retry is None else min(b, v + delay + (retry if lost else 0))
        for b, v, lost in zip(base, fast, missing, strict=True)
    )


def assess(base, fast, retry):
    n = len(base)
    whole = sum(base)
    masks = list(product((0, 1), repeat=n))
    first = masks[0]
    scenarios = {}
    for d in DELAYS:
        by_count = []
        for k in range(n + 1):
            totals = [exposure(base, fast, d, m, retry) for m in masks if sum(m) == k]
            by_count.append(
                {
                    "masks": len(totals),
                    "min_ms": min(totals),
                    "max_ms": max(totals),
                    "tenfold": sum(10 * x <= whole for x in totals),
                }
            )
        scenarios[str(d)] = by_count
    maximum = max(
        d for d in range(max(base) + 1) if 10 * exposure(base, fast, d, first) <= whole
    )
    return {"sum_ms": whole, "max_extra_ms_no_loss": maximum, "scenarios": scenarios}


def report():
    points = verify(load(True), True)["costs"]
    baseline = points["timeout"]
    fast = points["scope"]
    return {
        "repeat_delay_ms": RETRY,
        "no_retry": assess(baseline["blank"], fast["blank"], None),
        "retry_if_latest": assess(baseline["blank"], fast["blank"], RETRY),
        # One millisecond guard for rounded save and integer frame stamps.
        "lower_ratio": assess(
            [n - 1 for n in baseline["lower"]], [n + 1 for n in fast["blank"]], None
        ),
    }


if __name__ == "__main__":
    view = report()
    need(canonical(view) == OUT.read_bytes())
    print({k: v["max_extra_ms_no_loss"] for k, v in view.items() if type(v) is dict})

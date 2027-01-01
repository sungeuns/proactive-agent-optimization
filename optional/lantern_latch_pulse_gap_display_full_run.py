"""A second isolated pixel sampler straddles both Woo price edits and cart checks."""

import sys
from threading import Event
from unittest.mock import patch

from . import lantern_latch_pulse_gap_display_shop_run as original
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old = original.base, original.old
ARMS, CASES = original.ARMS, original.CASES[:8]
STEM = "lantern-latch-pulse-gap-display-full"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "81fadd6ff1d8246ec950b129b38ca53d6b2ccb4abf7e07bd5f7f56801f7f8a42"


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return original.sources() | {
        n: digest((ROOT / n).read_bytes())
        for n in (
            PLAN,
            "optional/lantern_latch_pulse_gap_display_full_run.py",
        )
    }


def trial(site, workers, screens, index, *case):
    # The long sampler sees the same private Xvfb screens as the short sampler.
    positions = {arm: (index + j) % 4 for j, arm in enumerate(ARMS)}
    devices = {arm: (None, screens[k], k) for arm, k in positions.items()}
    samples = {arm: [] for arm in ARMS}
    started, done = Event(), Event()
    task = workers.submit(old.prior.monitor, devices, samples, started, done)
    try:
        need(started.wait(2))
        row = original.trial(site, workers, screens, index, *case)
        row["rise"] = original.rec(
            base.call, site, "edit", "new", *base.H, *base.NORMAL
        )
        row["rise_carts"] = base.quotes(site, workers)
        need(old.now() < row["final"][1]["until"])
    finally:
        done.set()
        task.result(timeout=3)
    row["monitors"] = {
        arm: {"screen": positions[arm], "samples": samples[arm]} for arm in ARMS
    }
    return row


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, run_case=trial, sources=sources):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

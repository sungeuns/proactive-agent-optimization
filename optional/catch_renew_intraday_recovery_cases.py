"""Local sync schedule after observing the delayed-publication misses."""

from contextlib import contextmanager
from itertools import product
from unittest.mock import patch

from . import catch_renew_intraday_cases as plan

PERIODS = {"queue": None, "100ms": 100, "1200ms": 1200, "3000ms": 3000, "watch": 0}
ORIGIN = {"slow_file": 1650, "no_file": 2750}
HIGH = [plan.H]
POSITIVE = {
    "fast": HIGH,
    "queued": HIGH,
    "joined_high": [],
    "two_drops": plan.STEPS["another"],
    "split_save": plan.STEPS["resave"],
    "slow_file": HIGH,
    "no_file": HIGH,
}
TRIALS = {**POSITIVE, **{k: plan.STEPS[k] for k in ("flash", "withdraw", "fee")}}


def queue(scene):
    return 0 if scene == "fast" else 2750


@contextmanager
def configure():
    with patch.multiple(
        plan,
        METHODS=dict.fromkeys(PERIODS, plan.D),
        LANES=list(product(("html", "json"), PERIODS)),
        CAUSES=tuple(POSITIVE),
        STEPS=TRIALS,
        LAG={},
    ):
        yield

"""Double the committed cap after the initial run, with two longer stress paths."""

import sys
from contextlib import contextmanager
from unittest.mock import patch

from . import lantern_latch_pulse_pool_screen_run as run

A = (99000, 102000, 100000, 99800, 99600, 99400, 99200, 99000, 98900, 98000)
B = (98000, 102000, 100000, 99900, 99800, 99700, 99600, 99500, 99400, 99000)
EXTRA = (
    ("long_one", tuple([n, 102000] for n in A), "none"),
    ("long_both", tuple([x, y] for x, y in zip(A, B, strict=True)), "none"),
)


@contextmanager
def expanded():
    previous = run.sources

    def sources():
        return previous() | {
            name: run.old.base.digest((run.old.ROOT / name).read_bytes())
            for name in (
                "research/lantern-latch-pulse-pool-repeat-plan.ko.md",
                "optional/lantern_latch_pulse_pool_repeat.py",
            )
        }

    pair = list(zip(run.SKUS, (A[-1], B[-1]), strict=True))
    extra = {
        run.old.panel(pair): (
            "OfferWatch  /  배송비 포함",
            "   ·   ".join(f"{k}  {v:,}원" for k, v in pair),
        )
    }
    run.need(run.PANELS is run.old.PANELS)
    with (
        patch.dict(run.PANELS, extra),
        patch.object(run, "CASES", run.CASES + EXTRA),
        patch.object(run, "SLOTS", 8),
        patch.object(run, "sources", sources),
    ):
        yield


if __name__ == "__main__":
    run.need(sys.argv[1:] == ["--measure"])
    with expanded():
        run.old.sprint.save(run.measure())

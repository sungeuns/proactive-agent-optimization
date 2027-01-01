"""Record only fresh stores in the private lab."""

import sys
from unittest.mock import patch

from . import catch_renew_reprice_capture as base

SCRIPT = "optional/catch_renew_usual_guard_run.sh"
FILES = base.FILES + [
    SCRIPT,
    "tools/offerwatch_renew_usual_dates.py",
    "optional/catch_renew_usual_guard_cases.py",
    "research/catch-renew-usual-guard-plan.ko.md",
    "optional/catch_renew_usual_cases.py",
    "optional/catch_renew_usual_guard_live.py",
    "optional/catch_renew_usual_guard_capture.py",
    "tools/offerwatch_renew_usual.py",
    "tools/offerwatch_renew_reprice_duration.py",
    "tools/offerwatch_renew_roster.py",
]


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Invalid run")
    return base.ROOT / f"results/measured/catch-renew-usual-guard-{mode}.json"


def sources():
    with patch.object(base, "FILES", FILES):
        return base.sources()


if __name__ == "__main__":
    with patch.multiple(base, FILES=FILES, SCRIPT=SCRIPT, path=path):
        base.capture(*sys.argv[1:])

"""Capture only new, isolated runs under the adjusted display rule."""

import sys
from unittest.mock import patch

from . import catch_renew_reprice_capture as base

SCRIPT = "optional/catch_renew_reprice_duration_run.sh"
FILES = base.FILES + [
    SCRIPT,
    "research/catch-renew-reprice-duration-plan.ko.md",
    "optional/catch_renew_reprice_duration_capture.py",
    "optional/catch_renew_reprice_duration_live.py",
    "tools/offerwatch_renew_reprice_duration.py",
]


def path(mode):
    if mode not in ("first", "repeat"):
        raise ValueError("Invalid run")
    return base.ROOT / f"results/measured/catch-renew-reprice-duration-{mode}.json"


def sources():
    with patch.object(base, "FILES", FILES):
        return base.sources()


if __name__ == "__main__":
    with patch.multiple(base, FILES=FILES, SCRIPT=SCRIPT, path=path):
        base.capture(*sys.argv[1:])

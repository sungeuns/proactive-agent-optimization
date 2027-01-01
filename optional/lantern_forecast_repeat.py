"""Repeat the six real lanes with stronger timers and four additional edits."""

import json
import tempfile
from unittest.mock import patch

from . import lantern_forecast_run as lab
from .lantern_forecast_run import need

ORIGINAL = lab.CASES.copy()
CASES = ORIGINAL | {
    "after_probe": (10, 6, 3800),
    "just_before": (10, 4, 1000),
    "postpone": (6, 8, 4600),
    "between": (8, 5, 4000),
}


def schedule(epoch, observed, due, used, *, policy, allowed=True):
    need(allowed is True and 0 <= used <= 2)
    if used == 2:
        return None
    if policy in ("plain", "early"):
        offset = (6250, 10250) if policy == "plain" else (4250, 8250)
        target = epoch + offset[used]
    else:
        first = 4500 if policy == "refresh" else 3350
        if due and observed < due < epoch + 13500:
            target = due + 500 if used else min(epoch + first, due + 500)
        else:
            target = epoch + (10500 if used else first)
    return target if target > observed else None


def sources():
    return lab.sources() | {
        name: lab.digest((lab.ROOT / name).read_bytes())
        for name in (
            "research/lantern-forecast-repeat-plan.ko.md",
            "optional/lantern_forecast_repeat.py",
        )
    }


def run():
    signature = sources()
    with (
        patch.object(lab, "CASES", CASES),
        patch.object(lab, "policy", lambda key: key),
        patch.object(lab.host, "schedule", schedule),
    ):
        doc = lab.run()
    need(sources() == signature)
    return doc | {"writer": "forecast-repeat", "sources": signature}


if __name__ == "__main__":
    with tempfile.NamedTemporaryFile(
        prefix="ow-forecast-repeat-", suffix=".json", delete=False
    ) as f:
        doc = run()
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name, flush=True)

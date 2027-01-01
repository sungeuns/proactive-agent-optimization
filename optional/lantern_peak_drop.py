"""Run the full local guest path on each decrease, with a final audit at revision 82."""

import sys
import tempfile
from unittest.mock import patch

from . import lantern_peak_final as final
from .lantern_peak_run import ROOT, base, canonical, need

lab = final.lab
ORIGINAL = lab.VISITS
SEQUENCE = tuple(v for visit in ORIGINAL for v in visit)
AMOUNTS = lab.amounts


def visits():
    starts = [0]
    for index in range(1, len(SEQUENCE)):
        if SEQUENCE[index] < SEQUENCE[index - 1]:
            starts.append(index)
    need(starts[15] == 29 and len(starts) == 46 and starts[-1] == 80)
    starts.append(len(SEQUENCE) - 1)
    return tuple(SEQUENCE[a + 1 : b + 1] for a, b in zip([-1] + starts, starts))


def pricing(i, total):
    return AMOUNTS(0 if i <= 15 else 13, total)


def sources():
    return final.sources() | {
        path: base.digest((ROOT / path).read_bytes())
        for path in (
            "research/lantern-peak-drop-plan.ko.md",
            "optional/lantern_peak_drop.py",
        )
    }


def measure():
    signature = sources()
    with (
        patch.object(lab, "VISITS", visits()),
        patch.object(lab, "amounts", pricing),
    ):
        result = final.measure()
    need(sources() == signature)
    return dict(result, sources=signature)


if __name__ == "__main__":
    need(not sys.argv[1:])
    data = measure()
    with tempfile.NamedTemporaryFile(
        prefix="ow-peak-drop-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)

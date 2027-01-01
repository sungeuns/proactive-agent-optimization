"""Cross seller-provided deadlines and formats under the same split scheduler."""

from unittest.mock import patch

from . import catch_renew_phase_overlap as prior
from . import catch_renew_phase_run as lab
from .catch_renew_dispatch import ROOT, need, sha

EXTRA = [
    *prior.EXTRA,
    "research/catch-renew-phase-factor-plan.ko.md",
    "optional/catch_renew_phase_factor.py",
]


def sources():
    return {
        **prior.sources("overlap"),
        **{name: sha((ROOT / name).read_bytes()) for name in EXTRA},
    }


def acquire():
    pins = sources()
    with patch.object(lab, "worker_file", lambda: prior.build("overlap")):
        doc = lab.acquire("terms")
    need(doc["sources"] == {k: v for k, v in pins.items() if k not in EXTRA})
    need(pins == sources())
    return {**doc, "sources": pins, "mode": "factor"}

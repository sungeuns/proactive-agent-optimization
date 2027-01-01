"""Two sandbox replications. Change only local scheduling and device assignment."""

from unittest.mock import patch

from . import catch_renew_phase_run as lab
from .catch_renew_dispatch import ROOT, need, sha

MODES = ("overlap", "swap")
EXTRA = [
    "optional/catch_renew_phase_overlap.py",
    "tools/offerwatch_renew_phase_overlap.js",
    "research/catch-renew-phase-overlap-plan.ko.md",
]
ORIGINAL = lab.worker_file


def build(mode):
    need(mode in MODES)
    body = (ROOT / "optional/catch_renew_phase.cjs").read_text()
    pairs = [
        ("module.exports =", "const connectPhase ="),
        ("offerwatch_renew_phase.js", "offerwatch_renew_phase_overlap.js"),
        ("i % 2 === 0", "i % 2 === " + str(int(mode == "swap"))),
        (
            "plan = { ...plan, next: Math.max(plan.next, stamp + 1400) };",
            "plan = phase.submitted(plan, stamp);",
        ),
        ("r.deferred = stamp;", "r.deferred = stamp; plan = {...plan,release:null};"),
    ]
    for key, value in pairs:
        need(body.count(key) == 1)
        body = body.replace(key, value)
    base = ORIGINAL()
    source = 'require("/lab/optional/catch_renew_phase.cjs")'
    need(base.count(source) == 1)
    return body + "\n" + base.replace(source, "connectPhase")


def sources(mode):
    return {
        **lab.sources(),
        "worker": sha(build(mode).encode()),
        **{name: sha((ROOT / name).read_bytes()) for name in EXTRA},
    }


def acquire(mode):
    fingerprints = sources(mode)
    with patch.object(lab, "worker_file", lambda: build(mode)):
        doc = lab.acquire("time")
    need(doc["sources"] == {k: v for k, v in fingerprints.items() if k not in EXTRA})
    need(sources(mode) == fingerprints)
    return {**doc, "sources": fingerprints, "mode": mode}

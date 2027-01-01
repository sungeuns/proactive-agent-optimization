"""Frozen artificial schedules. Start time means beginning of the store write in ms."""

from .perk_panel import ROOT, doc, value

RESULT = ROOT / "results/sub-woo.json"
STEP = ROOT / "artifacts/sub-progress.json"
KEYS = ("html", "typed", "late", "repeat", "header", "embedded", "sync", "guard")
PUSH = KEYS[4:]
RESCUE = KEYS[6:]
POLL = {
    "html": [1250],
    "typed": [1250],
    "late": [2900],
    "repeat": [300, 1300, 2300, 3050],
    "guard": [2900],
}
PAIRS = (
    (("normal", 200), ("normal", 1750)),
    (("normal", 1550), ("normal", 2350)),
    (("gap", 150), ("normal", 2050)),
    (("gap", 500), ("duplicate", 1450)),
    (("retry", 200), ("lost", 1700)),
    (("lost", 450), ("retry", 1300)),
    (("short", 300), ("expired", 1700)),
    (("short", 1600), ("expired", 450)),
    (("denied", 1450), ("spent", 550)),
    (("unchanged", 0), ("revoked", 1500)),
)
CASES = tuple(case for pair in PAIRS for case in pair)
WINDOW = 4000
GROUP = "STORE"
SKU = "LAMP"
CODE = "perk01"


def offer_doc(until, eligible=False):
    return doc([value(15000, free=eligible) | {"code": CODE}], until)


def eligible(kind):
    return kind not in ("unchanged", "spent", "revoked")


TAIL = (
    ("normal", 2150),
    ("normal", 2540),
    ("normal", 2810),
    ("normal", 2880),
    ("normal", 2940),
    ("normal", 3000),
    ("normal", 3050),
    ("normal", 3100),
    ("lost", 2350),
    ("lost", 2930),
    ("retry", 2420),
    ("retry", 2760),
)
TRESULT = RESULT.with_name("sub-tail.json")
TSTEP = STEP.with_name("sub-tail-progress.json")

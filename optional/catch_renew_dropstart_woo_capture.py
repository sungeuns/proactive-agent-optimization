"""Measured boundary cases. Only capture() starts a disposable local shop."""

import time
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropstart_woo as lab

ROOT = lab.ROOT
PLAN = ROOT / "research/catch-renew-dropstart-woo-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-dropstart-woo.json"
BASKETS = ((95000, 1, 0), (105000, 1, 5000), (105000, 1, 5001), (105000, 0, 0))


def sources():
    return lab.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, Path(__file__).resolve())
    }


def wait(ms):
    while (remaining := ms - time.time_ns() // 1000000) > 0:
        time.sleep(remaining / 1000)


def design():
    for lead in (0, 5):
        for args in BASKETS:
            yield (
                "arm",
                (*args, 90, 160),
                ("now", "open", "mid", "close", "after"),
                lead,
            )
    yield "arm", (96000, 1, 0, 0, 1200), ("now",), 0
    yield "replace", (99000, 1, 500), ("now",), 0
    yield "replace", (99000, 0, 0), ("now",), 0
    yield "arm", (99000, 1, 1000, 90, 160), ("now", "open", "mid", "close", "after"), 0


def targets(p, labels, lead):
    values = {
        "now": p["armed"],
        "open": p["open"] - lead,
        "mid": p["open"] + 50,
        "close": p["close"] - lead,
        "after": p["close"] + 30,
    }
    return [values[k] for k in labels]


def capture():
    doc = {"sources": sources(), "steps": []}
    with lab.shop() as merchant:
        doc["initial"] = merchant.quote()
        for method, args, labels, lead in design():
            if method == "arm":
                p = merchant.arm(*args)
            else:
                p = merchant.replace(*args, p["open"], p["close"])
            entries = []
            for target in targets(p, labels, lead):
                wait(target)
                entries.append(merchant.quote())
            doc["steps"].append({"method": method, "period": p, "quotes": entries})
    if doc["sources"] != sources():
        raise ValueError("changed while measuring")
    return doc

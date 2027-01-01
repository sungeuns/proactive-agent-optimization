"""Repeat the 25-edit experiment with one isolated foreground command."""

import json
import tempfile
from statistics import median
from unittest.mock import patch

from . import lantern_flash_run as run
from . import lantern_flash_trial as trial
from .lantern_flash_loss import DELAYS
from .lantern_flash_trial import ROOT, base, canonical, exact, need

FILE = ROOT / "results/measured/lantern-flash-warm.json"
PIN = "7b649cf0d31e98080c80ec28a8365fc3054cebd3f99a05c8ee85fcd82a8860c9"
EXTRA = (
    "tools/lantern_flash_stream.py",
    "optional/lantern_flash_warm.py",
    "optional/lantern_flash_warm.cjs",
    "research/lantern-flash-warm-plan.ko.md",
)


def sources():
    return {p: base.digest((ROOT / p).read_bytes()) for p in EXTRA}


def measure():
    from . import lantern_flash_warm as warm

    before = sources()
    with patch.object(run, "runner", warm):
        data = run.measure(True)
    exact(sources(), before)
    return {"sources": before, "record": data}


def load():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    doc = json.loads(raw)
    exact(canonical(doc) == raw, True)
    return doc


def score(data):
    exact(data["sources"], sources())
    first = trial.load(True)
    second = data["record"]
    both = [trial.verify(rec, True) for rec in (first, second)]
    exact(both[0]["counts"], both[1]["counts"])
    out = {}
    for lab, doc, summary in zip(
        ("separate", "shared"), (first, second), both, strict=True
    ):
        panels = [p for line in summary["trace"] for p in line["panels"]]
        ready = [e for e in summary["trace"] if "host_ms" in e]
        values = [x["host_ms"] for x in ready]
        need(len(values) == 14 and len(panels) == 15)

        def elapsed(stamp):
            return stamp[2] - stamp[0]

        ms = [elapsed(doc["rows"][0]["init"]), elapsed(doc["rows"][0]["initial"])]
        for row in doc["rows"]:
            ms.extend(
                elapsed(row[key])
                for key in ("accept", "host", "ack", "duplicate", "silence")
                if key in row
            )
        exact(len(ms), summary["counts"]["calls"])
        out[lab] = {
            "range": summary["range"],
            "pair_ms": values,
            "sum_ms": sum(values),
            "median_ms": median(values),
            "commands_ms": sum(ms),
            "first_init_ms": ms[0],
            "withdraw_ms": elapsed(doc["withdrawal"][0]),
            "edit_sum_ms": sum(x["end_to_end_ms"] for x in ready),
            "delayed": {str(d): sum(p[-1] > d for p in panels) for d in DELAYS},
        }
    return out


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--measure"]:
        data = measure()
        print(score(data))
        with tempfile.NamedTemporaryFile(
            prefix="ow-warm-", suffix=".json", delete=False
        ) as f:
            f.write(canonical(data))
            print(f.name)
    else:
        need(not sys.argv[1:])
        print(score(load()))

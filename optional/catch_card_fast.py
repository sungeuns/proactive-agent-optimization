"""Compare the two launch paths without starting an agent or a browser."""

import inspect
import json
from statistics import median

from tools.sale_times import unique

from . import catch_card as cold
from . import catch_card_fast_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "591a3631fe5a12c6e3ba361a39fa4c9d9010b1e3f5f99eed80294dc0827aea2c"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def launch():
    """Allow only the startup string to change in the renderer and capture harness."""
    baseline = cold.run.SCRIPT.read_text()
    prefix, suffix = baseline.split(json.dumps(run.FULL))
    script = run.script().decode()
    boot = run.bootstrap()
    exact(script, prefix + json.dumps(boot) + suffix)
    # Read the routines independently of the generator. The light process uses
    # the inbox's assertion helper, whose failure message differs from the lab's.
    expected = [
        "import os, sys, time",
        "from pathlib import Path",
        "sys.path.insert(0,sys.argv[1])",
        "from tools import offerwatch_catch_inbox as inbox",
        "from tools import offerwatch_catch_preview as preview",
        "from tools.offerwatch_catch_inbox import need",
        f"ARMS = {cold.ARMS!r}",
        inspect.getsource(cold.run.emit),
        inspect.getsource(cold.run.caller),
        "caller()",
    ]
    exact(boot, "\n".join(expected))


def comparable(original, fast):
    """Match observations, renderer templates, all directives and process exits."""
    exact(fast["version"], original["version"])
    exact(fast["templates"], original["templates"])
    for a, b in zip(original["rows"], fast["rows"], strict=True):
        for field in ("name", "source", "requests"):
            exact(b[field], a[field])
        for prev, next_ in zip(a["attempts"], b["attempts"], strict=True):
            exact(next_["code"], prev["code"])


def compare(original, fast, before, after):
    timings = []
    for a, b in zip(original["rows"], fast["rows"], strict=True):
        for i, (prev, next_) in enumerate(
            zip(a["attempts"], b["attempts"], strict=True)
        ):
            timings.append(
                {
                    "name": a["name"],
                    "attempt": i + 1,
                    "prepare_ms": [k["ready"] - k["start"] for k in (prev, next_)],
                    "at_ms": [k["at"] for k in (prev, next_)],
                }
            )
    launches = []
    for i in (0, 1):
        delays = [row["prepare_ms"][i] for row in timings]
        launches.append(
            {
                "min": min(delays),
                "median": median(delays),
                "max": max(delays),
                "sum": sum(delays),
            }
        )
    changes = {}
    for arm in cold.ARMS:
        counts = [result["methods"][arm] for result in (before, after)]
        exact(counts[0]["eligible"], counts[1]["eligible"])
        changed = {
            "gained": [],
            "lost": [],
            "more_duplicates": [],
            "fewer_duplicates": [],
        }
        for name in cold.CASES:
            left = before["cases"][name][arm]
            right = after["cases"][name][arm]
            if left["timely"] != right["timely"]:
                changed["gained" if right["timely"] else "lost"].append(name)
            if (left["cards"] > 1) != (right["cards"] > 1):
                changed[
                    "more_duplicates" if right["cards"] > 1 else "fewer_duplicates"
                ].append(name)
        for field in ("timely", "duplicates", "late", "short", "shown"):
            changed[field] = [counts[0][field], counts[1][field]]
        changes[arm] = changed
    return {"timings": timings, "launches": launches, "changes": changes}


def grade(doc):
    launch()
    original = cold.read()
    comparable(original, doc)
    before = cold.grade(original)
    after = cold.grade(doc, signatures=run.sources())
    return after | {"comparison": compare(original, doc, before, after)}


if __name__ == "__main__":
    comparison = grade(read())["comparison"]
    print("Baseline then lightweight caller, milliseconds")
    for line in comparison["timings"]:
        print(
            line["name"],
            line["attempt"],
            "preparation",
            line["prepare_ms"],
            "handoff",
            line["at_ms"],
        )
    print("Preparation", comparison["launches"])
    for key, values in comparison["changes"].items():
        print(key, values)

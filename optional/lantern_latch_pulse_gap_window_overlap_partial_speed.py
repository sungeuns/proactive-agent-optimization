"""Check the synthetic publication, review sets and successful paired timings offline."""

import json
from statistics import median

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_partial_speed_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_gap_window_overlap_batch import ENVIRONMENT
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "e4a6949f7030203f3ef659b9d65d37e807a5be4dea0c38a4de44d18ef03669af"
OMIT = {
    "none": (),
    "other": (1999,),
    "one": (99,),
    "ten": range(90, 100),
    "all": range(100),
}


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc))
    return doc


def sheet(end, omit, first=False):
    """Reconstruct the seller's surviving peaks directly from the planned prices."""
    ticks = list(range(end - 32 * 3600, end + 1, 3600))
    # Initial window ends with 120000, 99000. Two hours later, 120000
    # has moved back two slots, and only even indices rose to 101000.
    initial = [[31, 120000], [32, 99000]]
    even = [[29, 120000], [31, 101000], [32, 99000]]
    odd = [[29, 120000], [32, 99000]]
    rows = [
        [f"SKU{i:04d}", initial if first else odd if i % 2 else even]
        for i in range(2000)
        if i not in omit
    ]
    raw = canonical(["OfferWatch-Trail-1", "Example", ticks, rows]).removesuffix(b"\n")
    return [len(raw), digest(raw)]


def method(data, arm, end, omit):
    missing = len(set(range(100)).intersection(omit))
    if arm == "batch" and missing:
        exact(data, {"status": "hold", "reviews": 0})
        return
    ticket = {
        "status": "review",
        "may_display": False,
        "scheduled": False,
        "sent": False,
        "observed": end,
        "over_at": end - 3600,
        "total": 99000,
    }
    truth = {f"a{i:04d}": ticket for i in range(0, 100, 2) if i not in omit}
    need(type(data) is dict)
    times = data.get("visit")
    need(type(times) is list and len(times) == 2)
    need(all(type(t) is int and t > 0 for t in times))
    exact(
        data,
        {
            "status": "ok",
            "visit": times,
            "reviews": len(truth),
            "missing": missing,
            "digest": digest(canonical(truth)),
            "repeat": 0,
        },
    )


def groups(doc):
    need(type(doc) is dict and set(doc) == {"sources", "environment", "cases"})
    exact(doc["sources"], run.sources())
    exact(doc["environment"], ENVIRONMENT)
    need(type(doc["cases"]) is list and len(doc["cases"]) == 30)
    cases = iter(doc["cases"])
    out = {k: [] for k in OMIT}
    for rep in range(6):
        end = 1747040400 + rep * 7 * 86400
        first = sheet(end - 7200, (), first=True)
        order = ["batch", "partial"] if rep % 2 == 0 else ["partial", "batch"]
        for label, omit in OMIT.items():
            row = next(cases)
            need(type(row) is dict)
            methods = row.get("methods")
            need(type(methods) is dict and set(methods) == set(order))
            exact(
                row,
                {
                    "round": rep,
                    "case": label,
                    "end": end,
                    "price_sheets": [first, sheet(end, omit)],
                    "order": order,
                    "methods": methods,
                },
            )
            for arm in order:
                method(methods[arm], arm, end, omit)
            out[label].append(methods)
    return out


def statistics(rows):
    stats = {}
    for arm in ("batch", "partial"):
        completed = [r[arm] for r in rows if r[arm]["status"] == "ok"]
        stats[arm] = {
            "completed": len(completed),
            "held": len(rows) - len(completed),
            "reviews": sum(d["reviews"] for d in completed),
        }
        if completed:
            stats[arm].update(
                wall_ms=median(d["visit"][0] for d in completed) / 1e6,
                cpu_ms=median(d["visit"][1] for d in completed) / 1e6,
            )
    ratios = [
        r["batch"]["visit"][0] / r["partial"]["visit"][0]
        for r in rows
        if r["batch"]["status"] == r["partial"]["status"] == "ok"
    ]
    if ratios:
        stats["batch_over_partial"] = {
            "pairs": len(ratios),
            "median": median(ratios),
            "min": min(ratios),
            "max": max(ratios),
        }
    return stats


def summarize(doc):
    return {label: statistics(rows) for label, rows in groups(doc).items()}


if __name__ == "__main__":
    print(json.dumps(summarize(read()), sort_keys=True))

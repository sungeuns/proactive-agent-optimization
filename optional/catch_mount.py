"""Check the keyed DOM run independently of the browser and compare all three runs."""

import json
from statistics import median

from tools.sale_times import unique

from . import catch_card as cold
from . import catch_card_fast as fast
from . import catch_mount_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "3fae1c5a2749c15951b1c8ba20fcc1c989d8c4d100333dd61dfd643c16684e4d"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def grade(doc):
    baseline = fast.read()
    fast.comparable(baseline, doc)
    study = cold.grade(doc, run.sources(), mounted=True)
    for case in study["cases"].values():
        for a, b in (("html", "json"), ("table", "run")):
            for policy in cold.POLICIES:
                left = case[policy + "_" + a]
                right = case[policy + "_" + b]
                for attr in ("cards", "peak", "timely", "eligible"):
                    exact(left[attr], right[attr])
    return study


def report():
    docs = [cold.read(), fast.read(), read()]
    reports = [cold.grade(docs[0]), fast.grade(docs[1]), grade(docs[2])]
    series = []
    for doc, audit in zip(docs, reports, strict=True):
        timing = [
            a["ready"] - a["start"] for row in doc["rows"] for a in row["attempts"]
        ]
        methods = [audit["methods"][arm] for arm in cold.ARMS]
        cases = {
            name: [
                [
                    row[arm]["cards"],
                    row[arm]["ms"],
                    row[arm]["peak"],
                    row[arm]["timely"],
                ]
                for arm in cold.ARMS
            ]
            for name, row in audit["cases"].items()
        }
        series.append(
            {
                "median": median(timing),
                "total": sum(len(r["frames"]) for r in doc["rows"]),
                "counts": [[m["timely"], m["duplicates"]] for m in methods],
                "rows": cases,
            }
        )
    return series


if __name__ == "__main__":
    for item in report():
        print(item["median"], item["total"], item["counts"])

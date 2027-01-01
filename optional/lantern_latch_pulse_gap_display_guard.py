"""Reconcile local pre-edit closes, cart changes and simultaneous private panels."""

import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_adaptive as baseline
from . import lantern_latch_pulse_gap_display_guard_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "e8979846e20278f10e140dfaffd44cf37d334f1253a609c72b6a66f127f71a93"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def receipt(row):
    variant = row["variant"]
    exact("guard" in row, variant == "guard")
    exact("prepare" in row, variant != "control")
    if variant == "control":
        return {"ack": False}
    start = row["prepare"]
    before, change, _ = row["early"]
    retry = max(p["retry"][2] for p in row["screens"].values())
    baseline.s.clock(retry + 599, start, before, change["at"])
    answer = {"ack": False, "prepare_to_edit_ms": before - start}
    if variant == "lost":
        return answer
    first, proof, last = row["guard"]
    panel = row["screens"]["B"]
    baseline.s.clock(start, first, last, before)
    exact(proof["id"], panel["notify"][0]["id"])
    previous = first
    for i, (at, label, end) in enumerate(proof["samples"]):
        baseline.s.clock(previous + (5 if i else 0), at, end, last)
        need(label in ("unknown", "blank", panel["notify"][0]["key"]))
        previous = end
    answer.update(ack=proof["ack"], wait_ms=last - first)
    if proof["ack"]:
        exact([s[1] for s in proof["samples"][-3:]], ["blank"] * 3)
        need(last - first <= 150)
        seen = [
            at
            for at, label, _ in panel["samples"]
            if label == panel["notify"][0]["key"]
        ]
        need(seen and max(seen) < last)
        answer["ack_to_price_ms"] = change["at"] - last
    return answer


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 2)
    for t in doc["templates"]:
        exact(sorted(t.values()), sorted([*run.lab.old.PANELS, "blank"]))
    cases = {}
    ids = set()
    prior = 0
    queue = []
    for i, (row, (variant, name)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["variant"], variant)
        result, prior = baseline.inspect(row, i, name, prior, ids)
        exact([c[-1] for c in row["choices"]], [3500] * 4)
        result.update(receipt(row))
        cases[variant] = result
        queue.extend((*baseline.csvs(row), ms) for ms in (420, 3000))
    reports = iter(baseline.dwell.trace.compare(queue))
    for case in cases.values():
        for ms in (420, 3000):
            report = next(reports)
            exact(report["episodes"], 1)
            for arm, side in report["arms"].items():
                exact(side["flags"]["duplicate"], 0)
                exact(side["flags"]["stale"], int(case[arm]["stale_ms"] > 0))
                case[arm][str(ms)] = next(
                    key for key, n in side["primary"].items() if n
                )
    return {"panels": len(ids), "cases": cases}


def inputs(doc, case="guard"):
    need(digest(canonical(doc)) == PIN and case in dict(run.CASES))
    return baseline.csvs(next(row for row in doc["cases"] if row["variant"] == case))


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))

"""Repeat the same isolated screens after fixing the mixed-deadline reservation."""

import json
import sys

from . import catch_renew_delivery as run
from . import catch_renew_delivery_review as grade
from . import catch_renew_requote as extra
from . import catch_renew_requote_review as audit

FILE = run.OUTPUT.with_name("catch-renew-repeat.json")
PLAN = run.PLAN.with_name("catch-renew-repeat-plan.ko.md")
CONFIRM = FILE.with_name("catch-renew-confirm.json")
FOLLOWUP = PLAN.with_name("catch-renew-confirm-plan.ko.md")
GUARD = FILE.with_name("catch-renew-guard.json")
FINAL = PLAN.with_name("catch-renew-guard-plan.ko.md")


def measure(binary):
    run.need(not FILE.exists())
    target = run.OUTPUT.parents[2] / "artifacts"
    reports = []
    for case in (*run.CASES, "requote"):
        path = target / ("renew-repeat-" + case + ".json")
        run.need(not path.exists())
        row = extra.take(binary) if case == "requote" else run.take(binary, case)
        with path.open("xb") as f:
            f.write(run.w.encode(row).encode())
        reports.append(row)
        print(case, row["completed"], flush=True)
    result = {
        "trials": reports[:3],
        "retry": reports[-1],
        "plan": run.live.trial.digest(PLAN),
    }
    with FILE.open("xb") as f:
        f.write((run.w.encode(result) + "\n").encode())


def verify(doc):
    run.exact(doc["plan"], run.live.trial.digest(PLAN))
    first = json.loads(run.OUTPUT.read_bytes())
    prior = grade.verify(first)
    rows = doc["trials"]
    for row, old in zip(rows, first, strict=True):
        run.exact(row["sources"], run.sources())
        run.exact(row["selected"], old["selected"])
    run.need(
        json.loads(extra.FILE.read_bytes())["t"]
        < rows[0]["t"]
        < rows[-1]["t"]
        < doc["retry"]["t"]
    )
    guarded = doc["retry"]["sources"] == extra.sources()
    reports = grade.verify(rows, original=False, report_unknown=True)
    differences = []
    for case in run.CASES:
        for mode in run.MODES:
            score = reports[case][mode]
            for key in ("selected", "hit", "missed", "outside", "held"):
                if score[key] != prior[case][mode][key]:
                    differences.append(
                        [case, mode, key, score[key], prior[case][mode][key]]
                    )
            if "unconfirmed" in score:
                differences.append([case, mode, "unconfirmed", score["unconfirmed"]])
    return {k: v["packet"] for k, v in reports.items()} | {
        "retry": audit.verify(
            doc["retry"], original=False, guarded=guarded, report_unknown=True
        ),
        "replay": audit.verify(
            doc["retry"],
            original=False,
            guarded=guarded,
            report_unknown=True,
            replay_guard=True,
        )["ledger"],
        "differences": differences,
    }


def confirm(doc, earlier):
    run.exact(doc["plan"], run.live.trial.digest(FOLLOWUP))
    row = doc["trial"]
    run.need(earlier["retry"]["t"] < row["t"] and row["case"] == "B")
    run.exact(row["selected"], earlier["trials"][1]["selected"])
    return grade.verify_one(row, original=False, report_unknown=True)


def verify_guard(doc, before):
    run.exact(doc["plan"], run.live.trial.digest(FINAL))
    run.need(before["trial"]["t"] < doc["trial"]["t"])
    return audit.verify(doc["trial"], guarded=True, report_unknown=True)


if __name__ == "__main__":
    if sys.argv[1:]:
        run.need(len(sys.argv) == 3)
        if sys.argv[1] == "--guard":
            run.need(CONFIRM.exists() and not GUARD.exists())
            result = {
                "plan": run.live.trial.digest(FINAL),
                "trial": extra.take(sys.argv[2]),
            }
            with GUARD.open("xb") as f:
                f.write((run.w.encode(result) + "\n").encode())
        elif sys.argv[1] == "--confirm":
            run.need(FILE.exists() and not CONFIRM.exists())
            result = {
                "plan": run.live.trial.digest(FOLLOWUP),
                "trial": run.take(sys.argv[2], "B"),
            }
            with CONFIRM.open("xb") as f:
                f.write((run.w.encode(result) + "\n").encode())
        else:
            run.need(sys.argv[1] == "--measure")
            measure(sys.argv[2])
    data = json.loads(FILE.read_bytes())
    print(verify(data))
    if CONFIRM.exists():
        print(confirm(json.loads(CONFIRM.read_bytes()), data))
    if GUARD.exists():
        print(
            verify_guard(
                json.loads(GUARD.read_bytes()), json.loads(CONFIRM.read_bytes())
            )
        )

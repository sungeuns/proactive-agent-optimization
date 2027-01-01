"""Cross-check dormant control, in-place rescheduling, MCP replies and display evidence."""

import json
import sys

from . import catch_renew_alarm_review as common
from . import catch_renew_overdue as lab

run, need, exact, num, grade = (
    common.run,
    common.need,
    common.exact,
    common.num,
    common.grade,
)
TAGS = common.TAGS[:7] + ("expired",) + common.TAGS[7:]


def timer(doc):
    exact(doc["host_sources"], lab.pins() + common.pins())
    t = doc["t"]
    original = t - 7500
    until = t + 10000
    body = doc["timer"]
    received, data, events = common.timeline(body, TAGS)
    left, right = "ow-late", "ow-recover"
    exact(
        [r[:3] for r in events],
        [
            [left, "added", None],
            [right, "added", None],
            [left, "scheduled", None],
            [right, "scheduled", None],
            [right, "updated", None],
            [right, "started", None],
            [right, "finished", "ok"],
            [right, "removed", None],
            [left, "removed", None],
        ],
    )
    a, b, c, d, change, start, finish, off, cleanup = [num(r[3]) for r in events]
    restored = data["resumed"]
    decision = num(restored["decisionAt"])
    exact(
        restored["approval"],
        {"id": right, "approved": True, "grantedAt": t - 12000, "until": until},
    )
    before = restored["before"]
    for sub, row in zip((left, right), before, strict=True):
        exact(row, {"id": sub, "scheduled": original, "next": num(row["next"])})
        need(row["next"] >= until)
    exact(restored["pending"], [before[0], {"id": right, "scheduled": t, "next": t}])
    need(
        t - 24000
        <= body["begin"]
        <= a
        <= b
        <= data["book"]["at"]
        <= received["book"]
        <= doc["initial"]["start"]
        < original
    )
    need(
        original + 300
        <= c
        <= d
        <= decision
        <= change
        <= restored["at"]
        <= data["ready"]["at"]
        <= received["ready"]
        <= num(body["await"])
        < t
    )
    need(doc["html_ms"][1] <= body["await"])
    wake = data["wake"]
    exact((wake["id"], wake["due"]), (right, t))
    need(t <= start <= wake["at"] <= received["wake"] <= doc["first"]["start"])
    expired = data["expired"]
    need(
        data["reopen"]["at"]
        <= finish
        <= off
        < until
        <= expired["at"]
        <= cleanup
        <= data["run"]["at"]
    )
    exact(expired["remaining"], before[:1])
    exact(expired["fired"], 1)
    need(cleanup < before[0]["next"])
    common.packets(doc, data, received)
    return {
        "resume_after_original_ms": decision - original,
        "next_after_end_ms": [r["next"] - until for r in before],
        "original_to_wake_ms": wake["at"] - original,
        "wake_ms": wake["at"] - t,
        "request_ms": doc["first"]["start"] - t,
        "armed_ms": doc["armed_ms"] - t,
        "control_observed_past_end_ms": expired["at"] - until,
        "fired": [0, 1],
    }


def verify(rows):
    exact([r["case"] for r in rows], ["A", "B"])
    return {
        doc["case"]: timer(doc)
        | {"screens": grade.verify_one(doc, original=False, report_unknown=True)}
        for doc in rows
    }


def main(args):
    if args == ["--assemble"]:
        rows = [
            json.loads((lab.FOLDER / f"renew-overdue-{k}.json").read_bytes())
            for k in ("A", "B")
        ]
        verify(rows)
        with lab.OUTPUT.open("xb") as f:
            f.write(run.w.encode(rows).encode())
    else:
        need(not args)
    print(json.dumps(verify(json.loads(lab.OUTPUT.read_bytes())), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])

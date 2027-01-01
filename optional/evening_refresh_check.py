"""Replay the public-read panel with separately checked opening, receipt and screen data."""

import argparse
import json

from tools.sale_times import require

from . import evening_check as core
from . import evening_live as lab


def score(case, row, m, live):
    epoch = row["epoch"]
    lane = row["lanes"][m]
    require(
        set(lane) <= {"begin", "open", "refresh", "checks", "sent", "closed", "frames"}
    )
    event = lane["refresh"]
    read = core.interval(event, epoch + 7000, epoch + 7999)
    require(
        lane["open"]["completed"] < event["before"]
        and event["completed"] < lane["checks"][0]["at"]
    )
    require(set(read) == {"state", "next", "observation", "traffic"})
    core.prior.traffic(read["traffic"], event["before"], event["completed"], [200])
    first = row["first"]["result"]
    if case == "late":
        require(event["completed"] < row["edit"]["before"])
        known = first
    else:
        require(event["before"] > row["current"]["completed"])
        known = live
    window = known | {"read": epoch // 1000 + 7} if known and m != "bare" else None
    core.same(
        read["observation"],
        {"sale": bool(known), "unit": 97500 if known else 111000, "window": window},
    )
    end = first["end"]
    change = "absent"
    if window:
        if case == "replace":
            change = "unmatched"
        else:
            end = window["end"]
            change = (
                "same"
                if first["end"] == end
                else "earlier"
                if first["end"] > end
                else "later"
            )
    due = min(epoch + 14000, end * 1000 - 8000)
    require(read["state"] == change and read["next"] == due)
    result = core.score(row, case, m, live, mode="first", due=due)
    return result | {"public": 1, "bytes": read["traffic"][0][3], "refresh": change}


def verify(data):
    require(set(data) == {"kit", "cases", "calibration"})
    require(data["kit"] == lab.t.b.base.digest(lab.kit.package()))
    core.calibration(data, len(lab.READERS))
    require(tuple(data["cases"]) == tuple(lab.EXTRA))
    out = {}
    instances = set()
    finish = 0
    for i, (case, row) in enumerate(data["cases"].items()):
        require(
            set(row)
            <= {
                "epoch",
                "initial",
                "lanes",
                "first",
                "notice",
                "active",
                "current",
                "last",
                "after",
                "finish",
                "edit",
                "change",
                "clear",
            }
        )
        require(row["initial"]["before"] > finish)
        finish = row["finish"]
        pos = i % len(lab.READERS)
        require(tuple(row["lanes"]) == lab.READERS[pos:] + lab.READERS[:pos])
        live = core.examine(case, row, spec=lab.EXTRA[case])
        ids = {row["first"]["result"]["instance"]}
        if live:
            ids.add(live["instance"])
        require(not ids.intersection(instances))
        instances.update(ids)
        methods = {m: score(case, row, m, live) for m in lab.READERS}
        require(len({v["bytes"] for v in methods.values()}) == 1)
        out[case] = {
            "eligible": case not in core.NONSALES,
            "methods": methods,
            "opening": row["notice"]["bytes"],
        }
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    cli.add_argument(
        "--repeat",
        action="store_true",
        help="use the full replicate capture for --accept",
    )
    args = cli.parse_args()
    accept = args.accept
    if args.repeat and not accept:
        cli.error("--repeat selects an input for --accept")
    source = (
        lab.REFRESH_RAW.with_name("evening-refresh-repeat.json")
        if args.repeat
        else lab.REFRESH_RAW
    )
    raw = (source if accept else lab.REFRESH_REPORT).read_bytes()
    data = json.loads(raw)
    require(raw == lab.c.compact(data) + b"\n")
    evidence = verify(data)
    print(json.dumps(core.summarize(evidence), indent=2))
    if accept:
        require(lab.REFRESH_REPORT.resolve() == lab.REFRESH_REPORT)
        lab.REFRESH_REPORT.write_bytes(raw)

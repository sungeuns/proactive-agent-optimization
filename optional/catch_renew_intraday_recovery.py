"""Verify sync timing separately from queue arrival and on-screen duration."""

import json
import sys

from . import catch_renew_intraday as primary
from . import catch_renew_intraday_recovery_capture as capture
from . import catch_renew_intraday_recovery_cases as trial
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

MS = primary.MS
PINS = {
    "first": "81033ee2c1c0ef63972f91375aeb5a5ab05e58151d793a41f44bcc60ba078bfc",
    "repeat": "37461b51bb94051f959c3b4aa7e543751ec796e026244afac654420e92e24ab7",
}
OUT = capture.path("first").with_name("catch-renew-intraday-recovery.json")


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    d = json.loads(raw)
    need(d["mode"] == mode and d["sources"] == capture.sources())
    return d["shop"]


def transport(case, r, after):
    p = r["transport"]
    s = case["scene"]
    start = case["start"]
    order = trial.PERIODS[r["method"]]
    queue = (start + trial.queue(s)) * MS
    origin = (start + trial.ORIGIN.get(s, 0)) * MS
    need(p["method"] == r["method"] and p["native"] is (order == 0))
    need(max(after, origin) <= p["save"] <= p["ready"] <= p["chosen"] <= r["published"])
    reads = p["reads"]
    if order is None:
        need(not reads)
    else:
        need(reads and reads[0][0] < case["ready"])
    pending = len(trial.plan.a.PENDING)
    previous = None
    for index, (begin, end, size) in enumerate(reads):
        need(begin <= end and (previous is None or begin >= previous))
        if previous and order and reads[index - 1][2]:
            need(begin - previous >= (order - 1) * MS)
        if size == 0:
            need(begin <= p["ready"] and end >= p["save"] and index + 1 < len(reads))
        elif size == pending:
            need(begin <= p["ready"])
        else:
            need(
                size == r["source"][0] and end >= p["save"] and index == len(reads) - 1
            )
        previous = end
    if p["via"] == "cache":
        need(reads and reads[-1][-1] == r["source"][0] and reads[-1][1] <= p["chosen"])
    else:
        need(p["via"] == "queue" and p["chosen"] >= queue)
    return {
        "via": p["via"],
        "reads": len(reads),
        "readBytes": sum(x[-1] for x in reads),
        "sourceMs": p["ready"] // MS - start,
        "bridgeMs": r["published"] // MS - p["ready"] // MS,
    }


def summary(rows):
    return {
        **primary.summarize(rows),
        "reads": sum(x["reads"] for x in rows),
        "readBytes": sum(x["readBytes"] for x in rows),
        "fromFile": sum(x["via"] == "cache" for x in rows),
    }


def payload():
    rows = []
    with trial.configure():
        for mode in PINS:
            rows.extend(
                {"store": mode, **x}
                for x in primary.audit(
                    read(mode), mode == "repeat", transport=transport
                )
            )
    return {
        "sources": PINS,
        "methods": {
            m: summary([r for r in rows if r["method"] == m]) for m in trial.PERIODS
        },
        "summary": summary(rows),
        "rows": rows,
    }


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "local sync")
    print(
        "recovery", {k: (v["screens"], v["reads"]) for k, v in data["methods"].items()}
    )


if __name__ == "__main__":
    main()

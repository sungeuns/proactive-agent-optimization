"""Re-check each cart's timestamp, the fields that reached each agent and the display."""

import json
import sys
from copy import deepcopy

from . import catch_renew_rival as base
from . import catch_renew_rival_anchor_run as runner
from .catch_renew_rival import need, same, sha, stamps
from .catch_renew_rival_anchor_live import LANES, publication

PIN = "0bd0218e73127d0a893a798b630cd4d2061419d0342296ed8ca7332cdf949ffa"
OUT = base.OUT.with_name("catch-renew-rival-anchor.json")
OFFSETS = (250, -250)


def read():
    raw = runner.RAW.read_bytes()
    need(sha(raw) == PIN)
    doc = json.loads(raw)
    same(doc["sources"], runner.sources(), "protocol change")
    return doc["data"]


def extract(job, j):
    val = job["data"]
    t = {k: val["bill"].pop(k) for k in ("serverMs", "opened", "closed")}
    stamps(
        job["start"], t["opened"], t["serverMs"] - OFFSETS[j], t["closed"], job["end"]
    )
    need((t["closed"] - t["opened"] + 1) * 1000000 >= val["ns"])
    need(t["closed"] - t["opened"] <= 60000)
    return t


def check(runs, cap, after, policy, clocks, extra=0):
    panels = []
    for rows, delta, clock in zip(runs, OFFSETS, clocks, strict=True):
        lower = upper = 0
        if policy != "raw":
            lower, upper = -250, 250
            if policy != "guard":
                need(policy in ("stamp", "drift"))
                drift = (1 if policy == "stamp" else 51) + extra
                lower = max(lower, clock["opened"] - clock["serverMs"] - drift)
                upper = min(upper, clock["closed"] - clock["serverMs"] + drift)
            need(lower <= -delta <= upper)
        panels.append(
            [
                [max(after, l + delta + upper), r + delta + lower, price]
                for l, r, price in rows
                if l + upper < r + lower
            ]
        )
    return base.witness(panels, cap)


class Comparison:
    LANES = LANES
    publication = staticmethod(publication)
    check = staticmethod(check)


def audit(raw):
    d = deepcopy(raw)
    for event in d["events"]:
        for pair in [event["opening"], *(m["check"] for m in event["moves"])]:
            need(len(pair) == 2)
            for j, job in enumerate(pair):
                extract(job, j)
        event["anchors"] = [None] * base.N
        for pos, lane in enumerate(event["order"]):
            event["anchors"][lane] = [
                extract(group[pos], j) for j, group in enumerate(event["work"])
            ]
    ev = base.audit(d, False, Comparison)
    # Re-evaluate the same two stamp paths while widening both bounds symmetrically.
    stress = []
    for extra in (0, 25, 50, 75, 100, 125, 150, 200, 250):
        hits = false = 0
        for e, sample in zip(d["events"], ev, strict=True):
            if e["case"] not in base.ORDER:
                continue
            for i, (_, method, _) in enumerate(LANES):
                if method != "stamp":
                    continue
                got = check(
                    sample["periods"],
                    100000,
                    e["after"],
                    method,
                    e["anchors"][i],
                    extra,
                )
                if got:
                    hits += int(sample["eligible"])
                    false += int(not sample["eligible"])
        need(not false)
        stress.append({"extraMsEachEdge": extra, "hitsOf16": hits, "falseOf8": false})
    rtts = [
        t["closed"] - t["opened"]
        for e in d["events"]
        for pair in e["anchors"]
        for t in pair
    ]
    return {
        "source": PIN,
        "events": ev,
        "totals": base.summarize(ev, LANES, len(base.ORDER)),
        "extraUncertaintyReplay": stress,
        "finalCarts": len(rtts),
        "allCarts": sum(len(s["metrics"]) for s in d["shops"]),
        "roundTripMs": [min(rtts), max(rtts)],
    }


def payload():
    return audit(read())


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "anchored results")
    print(
        len(data["events"]),
        "paired episodes with clock shifts verified",
        sha(OUT.read_bytes()),
    )


if __name__ == "__main__":
    main()

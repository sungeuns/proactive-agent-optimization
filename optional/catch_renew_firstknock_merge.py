"""Audit public marker grouping, frame losses, price fan-out and bounded workers."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstknock_merge_pending as pending
from . import catch_renew_firstknock_merge_replay as lab
from . import catch_renew_firstknock_scale as reference

ROOT = lab.base.ROOT
PLAN = ROOT / "research/catch-renew-firstknock-merge-plan.ko.md"
QUEUE = PLAN.with_name("catch-renew-firstknock-merge-queue.ko.md")
OUT = ROOT / "results/catch-renew-firstknock-merge.json"
PIN = "528f6a38ad9dc3da32721b674b42631661f97e85d9792f655bbffde48cd39345"
need = lab.need


def sources():
    paths = (
        PLAN,
        QUEUE,
        PLAN.with_name("catch-renew-firstknock-merge-pending.ko.md"),
        Path(pending.__file__),
        Path(lab.__file__),
        Path(lab.base.__file__),
    )
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def build(path):
    events, _, audit = lab.base.cosmetics(path)
    return {
        "sources": sources(),
        "trace": lab.base.source.frozen()["sha256"],
        "scale": reference.PIN,
        "changes": audit["up"] + audit["down"],
        "runs": lab.experiments(events),
        "pending": {m: pending.replay(events, m) for m in pending.MODES},
    }


def metrics(row, frames, polls):
    calls = row["priceCalls"] + polls
    payload = 32 * calls + 12 * row["itemReads"] + 516 * frames
    return {
        "requests": calls,
        "full": payload + 516 * polls,
        "conditional": payload + 516 * row["byCheck"],
    }


def check(row, opportunities, changes):
    need(0 <= row["unseen"] <= changes and 0 <= row["omitted"] <= changes)
    need(0 <= row["byCheck"] <= row["scans"] and row["duplicate"] >= 0)
    need(row["priceCalls"] <= row["itemReads"] <= row["priceCalls"] * 100)
    need(len(row["hits"]) == len(lab.DELAYS))
    for short, long in row["hits"]:
        need(0 <= short <= long <= opportunities)
    for seq in zip(*row["hits"], strict=True):
        need(seq == tuple(sorted(seq, reverse=True)))
    if row["queue"]:
        prev = [0, 0]
        need(set(row["queue"]) == set(map(str, lab.RATES)))
        for rate in lab.RATES:
            wait, a, b = row["queue"][str(rate)]
            need(wait >= 1 and a <= b)
            need(
                prev[0] <= a <= row["hits"][1][0] and prev[1] <= b <= row["hits"][1][1]
            )
            prev = [a, b]


def validate(doc):
    prev = reference.frozen()
    need(doc["sources"] == sources() and doc["scale"] == reference.PIN)
    need(doc["trace"] == prev["input"]["cosmetics"])
    before = prev["observations"]["300"]
    expected = before["both"]["opportunities"]
    n = doc["changes"]
    need(n == before["audit"]["up"] + before["audit"]["down"])
    runs = doc["runs"]
    need(set(runs) == set(lab.POLL + lab.SEND))
    for name in lab.POLL:
        k = name[4:]
        cur = runs[name]
        obs = prev["observations"][k]
        need(cur["frames"] == cur["maxBatch"] == 0)
        section = cur["check"]
        clean = section["clean"]
        check(clean, expected, n)
        need(clean["hits"][:2] == obs["both"]["hits"])
        need(
            clean["scans"] == section["activeTicks"] == obs["both"]["traffic"]["rounds"]
        )
        need(clean["itemReads"] == obs["both"]["priceReads"]["mod64"][0])
        need(clean["priceCalls"] == obs["both"]["priceReads"]["mod64"][1])
        costs = prev["model"][k]["both"]["pooled"]["byMethod"]["mod64"]
        need(
            metrics(clean, 0, section["polls"])
            == {
                "requests": costs["markerRequests"] + costs["priceRequests"],
                "full": costs["allBytes"],
                "conditional": costs["conditionalBytes"],
            }
        )
    instant = runs["instant"]
    need(instant["frames"] == n and instant["maxBatch"] == 1)
    need(instant["only"]["clean"]["hits"][0] == [expected, expected])
    for name in lab.SEND:
        run = runs[name]
        frames = run["frames"]
        need(0 < frames <= n and run["maxBatch"] >= 1)
        for part in ("only", "check"):
            section = run[part]
            need(
                section["polls"]
                == (0 if part == "only" else runs["poll150"]["check"]["polls"])
            )
            need(
                section["activeTicks"]
                == (0 if part == "only" else runs["poll150"]["check"]["activeTicks"])
            )
            clean = section["clean"]
            skips = section["skips"]
            need(len(skips) == 10 and clean["omitted"] == 0)
            need(sum(d["omitted"] for d in skips) == n - run["only"]["clean"]["unseen"])
            for index, row in enumerate([*skips, clean]):
                check(row, expected, n)
                need(bool(row["queue"]) == (index == 10))
                losses = (frames + 9 - index) // 10 if index < 10 else 0
                need(
                    row["scans"] + row["duplicate"]
                    == frames - losses + section["activeTicks"]
                )
                if index < 10:
                    need(losses <= row["omitted"] <= losses * run["maxBatch"])
                for i, (short, long) in enumerate(row["hits"]):
                    need(short <= clean["hits"][i][0] and long <= clean["hits"][i][1])
                    if part == "check":
                        other = (
                            run["only"]["skips"][index]
                            if index < 10
                            else run["only"]["clean"]
                        )
                        need(
                            other["hits"][i][0] <= short and other["hits"][i][1] <= long
                        )
                        baseline = runs["poll150"]["check"]["clean"]["hits"][i]
                        need(baseline[0] <= short and baseline[1] <= long)
    need(set(doc["pending"]) == set(pending.MODES))
    for name, row in doc["pending"].items():
        prevrow = runs[name].get("only", runs[name]["check"])["clean"]
        need(
            row["items"] == prevrow["itemReads"]
            and row["calls"] == prevrow["priceCalls"]
        )
        need(set(row["rates"]) == set(map(str, pending.SPEEDS)))
        for speed, c in row["rates"].items():
            wait, *floor = prevrow["queue"][speed]
            need(0 < c["maxWait"] <= wait)
            need(c["itemReads"] + c["held"] == row["items"])
            need(0 < c["priceCalls"] <= row["calls"])
            for j in (0, 1):
                need(
                    floor[j] <= c["fifo"][j] <= c["merged"][j] <= prevrow["hits"][1][j]
                )
    return doc


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local", action="store_true", help="Replay the local pinned 145-day trace."
    )
    parser.add_argument("--trace", type=Path, default=lab.base.source.TRACE)
    args = parser.parse_args()
    doc = frozen()
    if args.local:
        need(build(args.trace) == doc)
    print("Verified", doc["changes"], "changes and", len(doc["runs"]), "schedules.")


if __name__ == "__main__":
    main()

"""Check every pipe message against its deadline, ledger and set of inputs."""

import json
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_firstgrant_queue_live as live

need = live.need
PIN = "813ee8b14160f7fba4455a023c9b644c829363eb126ee4c77f117fe9857a1a1b"
OUT = live.ROOT / "results/catch-renew-firstgrant-queue.json"
RAW = OUT.parent / "measured" / OUT.name


def summarize(data):
    need(live.files() == data["sources"])
    groups = {}
    for (case, arm), trial in zip(live.schedule(), data["trials"], strict=True):
        need(trial["case"] == case and trial["arm"] == arm)
        t = trial["start"]
        step, ttl = live.CASES[case]
        inp = trial["inputs"]
        label = f"{case}/{arm}"
        s = groups.setdefault(
            label,
            {
                "calls": 0,
                "held": 0,
                "usable": 0,
                "late": 0,
                "notUsableAfterHold": 0,
                "roundtrip": [],
            },
        )
        for i, ((sent, r), row) in enumerate(zip(inp, live.ROWS, strict=True)):
            need(sent >= t + i * step * 1000000)
            deadline = (sent if case == "rolling" else t) // 1000000 + ttl
            need(r == [f"C{i}", *row, deadline])
        ledger = trial["ledger"]
        need(
            len(trial["replies"]) == 6
            and sorted(m["line"] for _, m in trial["replies"]) == list(range(2, 8))
        )
        states = Counter()
        remaining = [2, 2, 5000]
        prev = t
        for seen, reply in trial["replies"]:
            sent, (key, a, b, amount, end) = inp[reply["line"] - 2]
            need(
                sent < seen
                and prev <= seen
                and seen // 1000000 <= ledger["at"] < end < ledger["until"]
            )
            prev = seen
            action = reply["action"]
            need(action in ("review", "late", "skip"))
            s["calls"] += 1
            s["roundtrip"].append(seen - sent)
            s["late"] += int(action == "late")
            if "grant" not in reply:
                need(action == "late" and seen // 1000000 + 600 >= end)
                continue
            state = reply["grant"]["state"]
            need(state == ("denied" if action == "skip" else "held"))
            need(
                reply["grant"]
                == {
                    "cart": key,
                    "a": a,
                    "b": b,
                    "amount": amount,
                    "cutoff": end,
                    "expires": end,
                    "state": state,
                    "taken": None,
                }
            )
            states[state] += 1
            if state == "held":
                remaining = [
                    v - n for v, n in zip(remaining, [a, b, amount], strict=True)
                ]
                usable = seen // 1000000 + 600 < end
                need(not usable or action == "review")
                s["held"] += 1
                s["usable"] += int(usable)
                s["notUsableAfterHold"] += int(not usable)
        need(dict(states) == ledger["counts"] and min(remaining) >= 0)
        need(remaining == [ledger["leftA"], ledger["leftB"], ledger["budgetLeft"]])
    for row in groups.values():
        row["medianCallMs"] = round(median(row.pop("roundtrip")) / 1000000, 3)
    return {
        "total": groups,
        "scope": "Time remaining when a local caller reads a tentative grant. No display or purchase.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    summary = summarize(frozen())
    need(summary == json.loads(OUT.read_bytes()))
    return summary


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

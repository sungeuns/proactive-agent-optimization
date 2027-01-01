"""Score paired lab traces from actual pixels. An API reply never proves a hit."""

import json
from itertools import groupby, pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = (
    "open",
    "closed",
    "return",
    "agent_restart",
    "race",
    "offline",
    "resume",
    "blocked",
    "slow",
    "costly",
    "stop",
    "cancel",
    "timeout_only",
)
MODES = ("first", "agent")
END = 2100


def check(condition):
    if not condition:
        raise ValueError("Invalid paired trial")


def score(frames):
    check(
        frames
        and all(
            type(t) is int
            and image in {"blank", "exact", "wrong", "unknown"}
            and all(type(v) is int and v >= 0 for v in (n, q))
            for t, image, n, q in frames
        )
    )
    steps = [b[0] - a[0] for a, b in pairwise(frames)]
    check(min(steps) > 0)
    flags = []
    if max(steps) > 100 or frames[0][0] > -90 or frames[-1][0] < END + 1000:
        flags.append("gap")
    if any(image not in ("blank", "exact") for t, image, n, q in frames):
        flags.append("unverified")
    if any(n > 1 or n + q > 1 for t, image, n, q in frames):
        flags.append("overlap")
    spans = []
    for exact, group in groupby(frames, lambda r: r[1] == "exact"):
        if exact:
            times = [r[0] for r in group]
            spans.append([times[0], times[-1]])
    if len(spans) > 1:
        flags.append("duplicate")
    if any(a < 0 or b >= END for a, b in spans):
        flags.append("outside")
    if spans and not any(n for t, image, n, q in frames if image == "exact"):
        flags.append("unverified")
    if spans and not any(
        t < END and t > spans[-1][1] and image == "blank" and n == 0 and q == 0
        for t, image, n, q in frames
    ):
        flags.append("uncleared")
    queued = [t for t, image, n, q in frames if q]
    return {
        "frames": len(frames),
        "gap": max(steps),
        "flags": flags,
        "spans": spans,
        "queue": [queued[0], queued[-1]] if queued else [],
        "hit": bool(spans) and not flags,
    }


def one(r):
    label = r["case"]
    timing = r["timing"]
    check(label in PLAN and r["due"] == (105000 if label == "costly" else 90000))
    check(set(r["frames"]) == set(MODES) == set(r["final"]) == set(r["versions"]))
    check(all(set(timing[k]) == set(MODES) for k in ("arm", "inspect")))
    check(max(timing["arm"].values()) < timing["ready"] < 0)
    check(
        ("exit" in timing)
        == (label not in ("open", "slow", "stop", "costly", "cancel"))
    )
    check(("stop" in timing) == (label in ("stop", "cancel")))
    check(("unpause" in timing) == (label in ("resume", "blocked", "timeout_only")))
    if "exit" in timing:
        for m in MODES:
            check(
                timing["arm"][m]
                <= timing["exit"][m]
                < 0
                < timing["relaunch"]
                <= timing["open"][m]
                <= timing["inspect"][m]
            )
            check(
                timing["relaunch"] >= END
                if label != "return"
                else timing["open"][m] < END
            )
    if "unpause" in timing:
        check((timing["unpause"] < END) == (label == "resume"))
    if "stop" in timing:
        check(
            max(timing["stop"].values()) < 0
            if label == "stop"
            else 0
            < min(timing["stop"].values())
            <= max(timing["stop"].values())
            <= timing["release"]
            < END
        )
    workers = r["workers"]
    check(len(workers) == (2 if label == "race" else 1))
    check(
        all(w["ready"] < 0 for w in workers)
        if label not in ("offline", "agent_restart")
        else timing["halt"] < 0 < workers[0]["ready"]
        and (workers[0]["ready"] >= END) == (label == "offline")
    )
    check(
        all(
            e["mode"] in MODES and e["phase"] == 0 and 0 <= e["start"] <= e["end"] < END
            for e in r["requests"]
        )
    )
    data = {}
    for m in MODES:
        frames = r["frames"][m]
        check(END < timing["inspect"][m] < frames[-1][0] - 850)
        value = score(frames)
        requests = [e for e in r["requests"] if e["mode"] == m]
        check([e["op"] for e in requests] in ([], ["public"], ["public", "private"]))
        if m == "first" and "exit" in timing and label != "return":
            check(not requests)
        if label == "stop":
            check(not requests)
        if label == "cancel":
            check(len(requests) == 2 and requests[-1]["end"] <= timing["stop"][m])
        if label in ("stop", "cancel"):
            check(r["final"][m] == "stopped")
        q = requests[1] if len(requests) == 2 else None
        if q:
            check(q["due"] == r["due"] and q["callbacks"] == 5 and q["http"] > 0)
            check(not value["spans"] or value["spans"][0][0] >= q["end"])
        if value["spans"]:
            check(q is not None)
        value.update(
            quote=q["start"] if q else None,
            done=q["end"] if q else None,
            final=r["final"][m],
        )
        if m == "agent":
            sending = [w for w in workers if "accepted" in w]
            asking = [w for w in workers if "ask" in w]
            check(len(asking) == int(q is not None) and len(sending) <= 1)
            if asking:
                check(
                    asking[0]["read"]
                    <= asking[0]["ask"]
                    <= q["start"]
                    <= q["end"]
                    <= asking[0]["reply"]
                )
            if sending:
                w = sending[0]
                check(q and w["reply"] <= w["send"] <= w["accepted"] < END)
            check((r["final"][m] == "sent") == bool(sending))
            value["accepted"] = sending[0]["accepted"] if sending else None
            value["reply"] = asking[0]["reply"] if asking else None
        data[m] = value
    return {
        "case": label,
        "due": r["due"],
        "eligible": label in PLAN[:9],
        "timing": timing,
        "out": data,
    }


def analyse(d, reverse):
    check(d["reverse"] is reverse and d["orders"] == 0)
    check(tuple(r["case"] for r in d["rows"]) == (PLAN[::-1] if reverse else PLAN))
    events = [one(r) for r in d["rows"]]
    if reverse:
        events.reverse()
    summary = {}
    for m in MODES:
        live = [r["out"][m] for r in events if r["eligible"]]
        all_rows = [r["out"][m] for r in events]
        summary[m] = {
            "eligible": len(live),
            "hits": sum(v["hit"] for v in live),
            "eligible_checks": sum(v["quote"] is not None for v in live),
            "checks": sum(v["quote"] is not None for v in all_rows),
            "frames": sum(v["frames"] for v in all_rows),
            "gap": max(v["gap"] for v in all_rows),
            "late": sum("outside" in v["flags"] for v in all_rows),
            "unwanted": sum(
                bool(r["out"][m]["spans"])
                for r in events
                if r["case"] in ("costly", "stop", "cancel")
            ),
        }
    check(sum(v["checks"] for v in summary.values()) == d["quotes"])
    return {"events": events, "summary": summary}


def files(read):
    return [
        analyse(json.loads(read("results/closed" + suffix + ".json")), bool(suffix))
        for suffix in ("", "-repeat")
    ]


def derive():
    return files(lambda f: (ROOT / f).read_bytes())


if __name__ == "__main__":
    print(json.dumps([r["summary"] for r in derive()], indent=2))

"""Replay visible text transitions, request counts, timings and actual campaign changes."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_firstrecall_live as live
from . import catch_renew_firstrecall_repair_live as repair

need, host = live.need, live.host
OUT = live.ROOT / "results/catch-renew-firstrecall.json"
RAW = OUT.parent / "measured" / OUT.name
SECOND = RAW.with_name("catch-renew-firstrecall-repair.json")
PINS = [
    "78087b2817c713f20544bd8546c053d8f57e147560a05dd550a022256abb94ff",
    "e51b47139febc8117741611fa6275e756dde105783fc5fed835f3094cb10605b",
]
ARMS = ("static", "slow", "fast", "signal", "html", "json")


def check_frame(card, k, price):
    seq = card["frames"][k]
    need(seq and not card["errors"] and card["largest"] > 0 and card["nFrames"] > 1)
    last = 0
    before = None
    for t, s, label in seq:
        need(
            last < t <= card["last"]
            and before != s
            and before != "revoked"
            and s in ("taken", "revoked", "unknown")
        )
        expected = f"지원 {price:,}원" if s == "taken" else host.STATES[s]
        need(label == k + " · " + expected)
        last, before = t, s
    if "texts" in card:
        need(card["texts"][k] == seq[-1][-1])
    return seq


def summarize(data, extra=False):
    mod = repair if extra else live
    need(data["sources"] == mod.sources() and data["browser"])
    keys = ("fast", "json", "repair") if extra else ARMS
    groups = {}
    restored = 0
    for trial, (case, phase) in zip(data["trials"], mod.SCHEDULE, strict=True):
        need(trial["case"] == case and trial["phase"] == phase)
        ready, commit, begin = trial["ready"], trial["commit"], trial["begin"]
        need(
            len(ready["seen"]) == 4
            and max(ready["seen"]) == ready["start"]
            and ready["start"] + 500 + phase <= begin <= commit
        )
        need(trial["sourceReads"][0] > trial["sourceReads"][1] >= 2)
        response = trial["result"]
        c = response["campaign"]
        need(
            response["revoked"] == ["C5", "C4"]
            and begin <= c["at"] <= commit
            and c["counts"] == {"taken": 2, "denied": 2, "revoked": 2}
            and c["budgetLeft"] == 2800
            and c["leftA"] == c["leftB"] == 0
            and c["revision"] == 1
        )
        if extra or case != "ok":
            need(trial["resume"] >= commit + 850)
        for i, (card, ticket, price) in enumerate(
            zip(trial["cards"], trial["tickets"], [1000, 1200, 1100, 1300], strict=True)
        ):
            need(
                ticket[0] == f"slot{i + 2}"
                and ticket[4] == "taken"
                and ticket[1]
                <= ticket[3]
                <= card["first"]
                == ready["seen"][i]
                < begin
                <= commit + 1000
                <= card["last"]
                < ticket[2]
                == trial["tickets"][0][2]
                <= ticket[1] + c["ttl"]
            )
            need(set(card["frames"]) == set(keys) and card["nFrames"] >= 60)
            revoked = i >= 2
            for k in keys:
                seq = check_frame(card, k, price)
                need(any(t <= card["first"] and s == "taken" for t, s, _ in seq))
                changes = [(t, s) for t, s, _ in seq if t > card["first"]]
                need(
                    all(t >= begin and (revoked or s != "revoked") for t, s in changes)
                )
                key = case + "/" + k
                a = groups.setdefault(
                    key,
                    {
                        "changed": 0,
                        "corrected": 0,
                        "within150": 0,
                        "staleAt1000": 0,
                        "kept": 0,
                        "pausedValid": 0,
                        "readCount": 0,
                        "bodyBytes": 0,
                        "failed": 0,
                        "delay": [],
                        "hide": [],
                        "pausedMs": [],
                    },
                )
                if extra:
                    rows = card["calls"][k]
                    need(not rows or k != "json")
                    for t, status in rows:
                        need(ticket[3] <= t < ticket[2] and status in (0, 503, 200))
                        if status == 503:
                            need(case == "both")
                    a["readCount"] += len(rows)
                    a["failed"] += sum(r[1] != 200 for r in rows)
                else:
                    count, n = card["count"][k]
                    need(count > 0 and n > 0)
                    expected = 0
                    for index in range(count):
                        state = (
                            "revoked"
                            if index + 1 == count and revoked and k != "static"
                            else "taken"
                        )
                        expected += len(
                            host.encode([*ticket[:4], state], k == "html").encode()
                        )
                    need(expected == n)
                    a["readCount"] += count
                    a["bodyBytes"] += n
                if revoked:
                    a["changed"] += 1
                    shown = [t for t, s in changes if s == "revoked"]
                    if shown:
                        need(len(shown) == 1)
                        lag = max(0, shown[0] - commit)
                        a["corrected"] += 1
                        a["within150"] += int(lag <= 150)
                        a["delay"].append(lag)
                    off = [t for t, s in changes if s != "taken"]
                    if off:
                        a["hide"].append(max(0, off[0] - commit))
                    a["staleAt1000"] += int(
                        [s for t, s, _ in seq if t <= commit + 1000][-1] == "taken"
                    )
                    need(seq[-1][1] == ("taken" if k == "static" else "revoked"))
                else:
                    need(seq[-1][1] == "taken")
                    a["kept"] += 1
                    a["pausedValid"] += int(any(s == "unknown" for t, s in changes))
                    for j, (t, s) in enumerate(changes):
                        if s == "unknown":
                            a["pausedMs"].append(changes[j + 1][0] - t)
            if case == "reload":
                new = trial["restored"][i]
                need(new["first"] >= card["last"])
                for k in ("html", "json"):
                    seq = check_frame(new, k, price)
                    need(
                        all(
                            s == "unknown" or s == ("revoked" if revoked else "taken")
                            for _, s, _ in seq
                        )
                        and seq[-1][1] != "unknown"
                    )
                    restored += 1
    for a in groups.values():
        for key in ("delay", "hide", "pausedMs"):
            values = a.pop(key)
            a[key + "Median"] = median(values) if values else None
            a[key + "Max"] = max(values, default=None)
        if extra:
            a.pop("bodyBytes")
    return {"counts": groups, "restored": restored}


def bench(data):
    measures = {}
    for (busy, mode, rows), (b, m) in zip(data["reads"], repair.order(), strict=True):
        need(busy is b and m == mode and len(rows) == 60)
        times = []
        for i, (elapsed, queries, checks, revoked) in enumerate(rows):
            q = (i + 1) * (256 if mode == "single" else 1)
            need(
                checks == q
                and queries
                == (1 + int(i >= 30) if mode == "changes" and not busy else q)
            )
            need(revoked == (128 if i >= 30 else 0) and elapsed > 0)
            times.append(elapsed)
        key = ("busy" if busy else "quiet") + "/" + mode
        measures.setdefault(key, {"queries": queries, "checks": checks, "ms": []})[
            "ms"
        ].append(round(sum(times) / 1e6, 3))
    for row in measures.values():
        row["median"] = median(row["ms"])
    return measures


def frozen():
    packets = []
    for file, pin in zip((RAW, SECOND), PINS, strict=True):
        raw = file.read_bytes()
        need(sha256(raw).hexdigest() == pin)
        packets.append(json.loads(raw))
    return packets


def compute():
    a, b = frozen()
    return {
        "screen": summarize(a),
        "repair": summarize(b, True),
        "seller": bench(b),
        "scope": "Local grants and Chromium frame observations. No stock reservation or checkout.",
    }


def check():
    data = compute()
    need(data == json.loads(OUT.read_bytes()))
    return data


if __name__ == "__main__":
    print(json.dumps(check()["screen"]["counts"]["ok/json"]))

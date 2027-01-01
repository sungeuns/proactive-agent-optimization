"""Audit recorded browser observations against actual volatile store intervals."""

import json
import sys
from collections import Counter
from statistics import median

from . import catch_renew_dropline_capture as live

ROOT = live.ROOT
MAIN = ROOT / "results/measured/catch-renew-dropline.json"
PIN = "dc5a77905dc5ebe7d33e437c606b2da5a0cc71f431577fb5db385a104f644954"
MODES = ("poll", "pollHistory", "html", "notice", "loss", "repair")


def need(test):
    if not test:
        raise ValueError("DropLine observation conflict")


def episodes(frames, cap):
    live_ids = {}
    bounds = {}
    at = None
    for r in frames:
        if r["amount"] > cap:
            if at is not None:
                bounds[at] = [frames[at]["end"], r["begin"]]
            at = None
        elif at is None:
            at = r["rev"]
        if at is not None:
            live_ids[r["rev"]] = at
    need(at is None)
    return live_ids, bounds


def audit(data, schedule):
    fs = data["frames"]
    need(data["cap"] == live.CAP and len(fs) == len(schedule) + 1)
    need(not data["errors"] and data["sources"] == live.sources())
    need(
        fs[0]["end"]
        <= fs[0]["returned"]
        <= data["started"]
        <= data["clock"]
        < data["anchor"]
    )
    need(len(data["events"]) == len(data["sent"]) == len(schedule))
    expected_skip = []
    falls = 0
    for i, row in enumerate(fs):
        need(row["rev"] == i)
        delay, amount = schedule[i - 1] if i else (None, 120000)
        need(row["target"] == (data["anchor"] + delay if i else None))
        need(
            row["amount"] == amount
            and row["start"] <= row["begin"] <= row["end"] <= row["returned"]
        )
        live.woo.verify(
            "save", {k: row[k] for k in ("begin", "end", "amount", "html")}, amount
        )
        if not i:
            continue
        prev = fs[i - 1]
        need(row["begin"] >= prev["returned"] and row["amount"] != prev["amount"])
        sent = data["sent"][i - 1]
        seen = data["events"][i - 1]
        need(
            i == sent["rev"] == seen["rev"]
            and row["returned"] <= sent["at"] <= seen["at"]
        )
        if row["amount"] < prev["amount"]:
            falls += 1
            if falls % data["omit"] == 0:
                expected_skip.append(i)
    need(expected_skip == data["omitted"])
    quotes = {}
    for j, q in enumerate(data["quotes"], 1):
        need(j == q["id"] and 0 < q["rev"] < len(fs))
        need(
            fs[q["rev"]]["end"]
            <= q["asked"]
            <= q["start"]
            <= q["begin"]
            <= q["end"]
            <= q["returned"]
        )
        live.woo.verify("quote", {k: q[k] for k in ("begin", "end", "amount")})
        quotes[j] = q
    for tick in data["timer"]:
        need(tick["at"] <= tick["read"] and fs[tick["rev"]]["end"] <= tick["read"])
    counts = Counter(r["url"] for r in data["requests"])
    checks = data["checks"]
    need(
        counts
        == Counter(
            {"/live": 1, "/current": 1 + len(data["timer"]), "/head": len(checks)}
        )
        + Counter("/quote/" + str(z["rev"]) for z in checks)
    )
    need(set(quotes) == {r["id"] for r in checks})
    for r in checks:
        need(r["mode"] in MODES and r["cause"] in ("timer", "stream"))
        q = quotes[r["id"]]
        rev = r["rev"]
        need(0 < r["entry"] <= rev == q["rev"])
        need(r["amount"] == q["amount"] and fs[rev]["amount"] <= data["cap"])
        need(
            fs[rev]["end"] <= r["at"] <= r["done"] <= r["gate"]
            and q["returned"] <= r["done"]
        )
        if r["cause"] == "timer":
            need(r["mode"] in ("poll", "pollHistory", "repair"))
            need(any(t["rev"] == rev and t["read"] <= r["at"] for t in data["timer"]))
        else:
            need(r["mode"] in ("html", "notice", "loss", "repair"))
            need(data["events"][rev - 1]["at"] <= r["at"])
            need(r["mode"] not in ("loss", "repair") or rev not in expected_skip)
        reason = r["reason"]
        if r["paint"] is not None:
            need(reason == "shown" and r["paint"] >= r["gate"] and r["latest"] == rev)
            need(0 <= r["gate"] - q["end"] <= 1000)
            need(r["amount"] == fs[rev]["amount"])
            need(r["text"] == f"OW-D · {q['amount']:,}원")
        else:
            need(reason in ("superseded", "expired", "changed", "stale", "hidden"))
            if reason == "changed":
                need(r["amount"] != fs[rev]["amount"])
            if reason == "expired":
                need(r["gate"] - q["end"] > 1000)
            if reason == "superseded":
                need(r["latest"] > rev)


def score(data, schedule=None):
    audit(data, schedule if schedule is not None else live.design())
    fs = data["frames"]
    active, bounds = episodes(fs, data["cap"])
    summary = {}
    for mode in MODES:
        rows = [r for r in data["checks"] if r["mode"] == mode]
        seen = set()
        late = duplicate = 0
        elapsed = []
        for x in sorted(rows, key=lambda x: x["paint"] or 0):
            if x["paint"] is None:
                continue
            i = x["rev"]
            entry = active[i]
            if not fs[i]["end"] <= x["paint"] < fs[i + 1]["begin"]:
                late += 1
            elif entry in seen:
                duplicate += 1
            else:
                seen.add(entry)
                elapsed.append(x["paint"] - bounds[entry][0])
        summary[mode] = {
            "hits": len(seen),
            "checks": len(rows),
            "median": median(elapsed) if elapsed else None,
            "suppressed": sum(r["paint"] is None for r in rows),
            "late": late,
            "duplicates": duplicate,
            "missed": sorted(set(bounds) - seen),
        }
    return {
        "entries": len(bounds),
        "ticks": len(data["timer"]),
        "physical": len(data["quotes"]),
        "modes": summary,
    }


def frozen():
    need(live.digest(MAIN) == PIN)
    return json.loads(MAIN.read_bytes())


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    data = live.capture() if sys.argv[1:] else frozen()
    need(data["period"] == live.PERIOD and data["omit"] == live.OMIT)
    print(json.dumps(score(data)))

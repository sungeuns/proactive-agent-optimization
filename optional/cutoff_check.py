"""Check sale IDs, independent cart evidence, queue ownership and full screen coverage."""

import argparse
import itertools
import json
import re

from tools.sale_times import require

from . import cutoff_live as t
from .counter_check import traffic
from .woo.screen import decode

HIGH = {"unit": 111000, "sku": "LEAD-B", "shipping": 2500, "fee": 0, "total": 113500}
LOW = HIGH | {"unit": 97500, "total": 100000}


def schedule(d, case):
    q = d["epoch"]
    require(
        q % 1000 == 0 and d["base"] == HIGH and d["orders"] == 0 and d["case"] == case
    )
    require(d["kit"] == t.b.base.digest(t.kit.package()))
    ids = []
    for row, (sec, start, end, due, kind) in zip(
        d["steps"], t.sequence(case), strict=True
    ):
        require(row["kind"] == kind and 0 <= row["began"] - q - sec * 1000 < 300)
        if kind != "old_cancel":
            require(
                row["began"] <= row["applied"] <= row["confirmed"] < row["began"] + 1250
            )
            require(row["actual"] == (LOW if start else HIGH))
            if start:
                require(
                    (row["start"], row["end"]) == (q // 1000 + start, q // 1000 + end)
                )
                if kind == "extend":
                    require(row["instance"] == ids[0])
                else:
                    require(
                        t.k.UUID.fullmatch(row["instance"])
                        and row["instance"] not in ids
                    )
                    ids.append(row["instance"])
            else:
                require(row["start"] is row["end"] is row["instance"] is None)
        if kind == "gap":
            require("message" not in row)
            continue
        msg = row["message"]
        stamp = msg["ready"]
        require(row.get("confirmed", row["began"]) <= stamp <= row["due"])
        require(
            msg["expires"] == stamp + 60000
            and row["due"] == (q + due if due else stamp)
        )
        t.k.validate(msg, t.policy("json_once", q), "key", row["due"])
        if start:
            require(
                msg["total"] == LOW["total"]
                and all(row[k] == msg[k] for k in t.k.EXTRA)
            )
        else:
            require(msg["cancel"] and msg["instance"] == ids[kind == "stop"])
    by = {row["kind"]: row for row in d["steps"]}
    bounds = []
    for first, last, ref in (
        ("open", "gap", "extend" if "extend" in by else "open"),
        ("new", "stop", "new"),
    ):
        bounds.append(
            [
                by[first]["confirmed"],
                min(by[last]["began"], 1000 * by[ref]["end"]),
                by[last]["applied"],
            ]
        )
    require(d["limit"] == t.sequence(case)[-1][0] * 1000 + 3300)
    return bounds


def device(d, arm):
    label, who = arm.split("_")
    mode = t.MODES[label]
    lane = d["lanes"][arm]
    epoch = d["epoch"]
    require(lane["status"] == 0)
    if who == "held":
        require(epoch + 16000 <= lane["resumed"] < epoch + 16100)
    else:
        require("resumed" not in lane)
    schedule = [-1] + [i for i, r in enumerate(d["steps"]) if "message" in r]
    require(schedule == [a["index"] for a in lane["decisions"]])
    targets = []
    owner = None
    used = calls = size = 0
    shifts = []
    for e in lane["decisions"]:
        idx = e["index"]
        event = d["steps"][idx] if idx >= 0 else None
        m = event and event["message"]
        r = e["reply"]
        start, at, end, arrive = e["start"], r["at"], r["finished"], e["received"]
        due = epoch if not event else event["due"]
        require(
            due <= start <= at <= end <= arrive
            and start - due < 300
            and arrive < due + 5000
        )
        require(e["bytes"] == (len(t.encode(m, arm)) if m else 0))
        size += e["bytes"]
        hide = []
        check = False
        proof = mode in ("cart", "key")
        if (
            m
            and "cancel" not in m
            and mode == "key"
            and owner
            and m["instance"] != owner["id"]
        ):
            hide.append(owner["number"])
            owner = None
        if not m:
            expected = "baseline"
            check = True
        elif "cancel" in m:
            expected = "cancel"
            if owner and (mode != "key" or owner["id"] == m["instance"]):
                hide = [owner["number"]]
                owner = None
        elif who == "quiet":
            expected = "skip"
        elif mode == "key" and any(z["id"] == m["instance"] for z in targets):
            expected = "duplicate"
        elif len(targets) >= (2 if who == "twice" else 1):
            expected = "done"
        elif mode in ("time", "key") and at + 3150 > m["end"] * 1000:
            expected = "short"
        elif owner and (mode == "plain" or (mode == "time" and owner["promised"] > at)):
            expected = "same"
        else:
            check = True
            if proof and any(z["id"] == m["instance"] for z in targets):
                expected = "duplicate"
            elif mode != "plain" and end + 3150 > m["end"] * 1000:
                expected = "short"
            else:
                expected = "checked"
                if owner:
                    hide.append(owner["number"])
        require(r["state"] == expected and r["hide"] == hide)
        if check:
            codes = [200, 200, 201] if not m else [200]
            require(not shifts or at - shifts[-1] >= 1000)
            shifts.append(at)
            traffic(r["traffic"], at, end, codes)
            require(
                r["values"]
                == ([97500, 2500, 0, 100000] if m else [111000, 2500, 0, 113500])
            )
            used += 1
            calls += len(codes)
        else:
            require(not r["traffic"] and "values" not in r)
        if check and proof and m:
            require(r["window"] == {k: m[k] for k in t.k.EXTRA})
        else:
            require("window" not in r)
        require(r["spent"] == used <= 4)
        require(e["sent"] == (expected == "checked"))
        if not e["sent"]:
            require(r["alerts"] == [])
            continue
        (a,) = r["alerts"]
        require(a["sku"] == LOW["sku"] and a["total"] == LOW["total"])
        require(r["traffic"][-1][1] <= a["checked"] <= end)
        deadline = min(at + 30000, m["end"] * 1000 if mode != "plain" else m["expires"])
        require(
            a["expires"] == deadline
            and a["hide_by"] == min(a["checked"] + 9000, deadline - 150)
        )
        n, b, z, ident, timeout = lane["sent"][len(targets)]
        require(n == a["number"] == len(targets) + 1 and arrive <= b <= z < deadline)
        require(0 <= b + timeout - a["hide_by"] < 50 and 0 < timeout <= 9000)
        owner = {
            "id": m["instance"],
            "index": int(event["kind"] == "new"),
            "number": n,
            "promised": m["end"] * 1000,
            "sent": b,
            "notify": ident,
            "hide_by": a["hide_by"],
        }
        targets.append(owner)
    require(len(lane["sent"]) == len(lane["close"]) == len(targets))
    require(len({v["notify"] for v in targets}) == len(targets))
    for target, (ident, start, end) in zip(targets, lane["close"], strict=True):
        require(
            ident == target["notify"]
            and target["sent"] <= start <= end <= target["hide_by"] + 150
        )
        target["closed"] = end
    return targets, {"requests": calls, "bytes": size}


def display(d, i, arm, bounds, targets):
    template = d["calibration"][i]
    require(
        set(template) == {"blank", "exact", "wrong"}
        and len(set(template.values())) == 3
    )
    require(all(re.fullmatch("[0-9a-f]{64}", s) for s in template.values()))
    frames = decode(d["screens"][i])
    gaps = [b[0] - a[0] for a, b in itertools.pairwise(frames)]
    require(
        0 < min(gaps) <= max(gaps) <= 100
        and frames[0][0] < 0
        and frames[-1][0] > d["limit"] - 500
    )
    require(frames[0][1] == frames[-1][1] == "blank")
    require(all(v in ("blank", "exact", "unknown") for _, v in frames))
    epoch = d["epoch"]
    require(
        all(
            v == "blank"
            for tt, v in frames
            if not targets or tt + epoch < targets[0]["sent"]
        )
    )
    episodes = []
    for pos, target in enumerate(targets):
        start = target["sent"]
        end = targets[pos + 1]["sent"] if pos + 1 < len(targets) else epoch + d["limit"]
        left, right, applied = bounds[target["index"]]
        current = [(tt + epoch, v) for tt, v in frames if start <= tt + epoch < end]
        exact = [tt for tt, v in current if v == "exact"]
        unknown = sum(v == "unknown" for _, v in current)
        if not exact:
            require(
                arm.endswith("_held")
                and target["index"] == 0
                and target["closed"] < d["lanes"][arm]["resumed"]
            )
            continue
        first, last = exact[0], exact[-1]
        require(start <= first <= last <= target["closed"] + 150)
        require(not any(first < t < last and v == "blank" for t, v in current))
        require(left <= first)
        if arm.endswith("_held"):
            require(first >= d["lanes"][arm]["resumed"] - 20)
        episodes.append(
            {
                "sale": target["index"] + 1,
                "left_ms": right - first,
                "visible_ms": max(
                    0, max((t for t in exact if t < right), default=first) - first
                ),
                "tail_ms": max(0, last - right),
                "after_ms": max(0, last - applied),
                "unknown": unknown,
                "first": first - epoch,
                "last": last - epoch,
            }
        )
    useful = {v["sale"] for v in episodes if v["left_ms"] >= 3000 and not v["unknown"]}
    timely = {v["sale"] for v in episodes if v["left_ms"] > 0 and not v["unknown"]}
    return {
        "useful": len(useful),
        "timely": len(timely),
        "visible": len(
            {
                v["sale"]
                for v in episodes
                if v["visible_ms"] >= 3000 and not v["unknown"]
            }
        ),
        "repeated": len(episodes) - len({v["sale"] for v in episodes}),
        "late": sum(v["after_ms"] > 0 for v in episodes),
        "max_gap": max(gaps),
        "episodes": episodes,
    }


def verify(d, case):
    bounds = schedule(d, case)
    require(
        tuple(d["lanes"]) == t.ARMS
        and len(d["screens"]) == len(d["calibration"]) == len(t.ARMS)
    )
    rows = {}
    for i, arm in enumerate(t.ARMS):
        targets, work = device(d, arm)
        rows[arm] = work | display(d, i, arm, bounds, targets)
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", choices=t.CASES)
    cli.add_argument("--accept", action="store_true")
    args = cli.parse_args()
    raw = t.path(args.case, args.accept).read_bytes()
    summary = verify(json.loads(raw), args.case)
    if args.accept:
        t.path(args.case).write_bytes(raw)
    for arm, r in summary.items():
        print(
            arm,
            r["requests"],
            r["useful"],
            [(e["sale"], e["left_ms"], e["after_ms"]) for e in r["episodes"]],
        )

"""Validate the manager saves, native queue, recheck decisions, carts and desktop frames."""

import argparse
import json

from tools.sale_times import require

from . import agenda_check as prior
from . import retime_live as lab

a = lab.old.agent


def examine(case, row):
    edited, actual, lag = (lab.CASES | lab.ADDED)[case]
    change = lab.LATER.get(case, 2)
    epoch = row["epoch"]

    def at(x):
        return epoch + x * 1000

    def check(name, left, right):
        s = row[name]
        require(left <= s["before"] < s["completed"] <= right)
        return s["result"]

    def saved(name, window, left, right):
        require(
            check(name, left, right)
            == {
                "jobs": [at(k) // 1000 for k in window] if window else [],
                "regular": 111000,
            }
        )

    require(epoch % 1000 == 0)
    saved("first", lab.INITIAL, epoch - 5000, row["initial"]["before"])
    require(check("initial", row["first"]["completed"], epoch) == prior.HIGH)
    saved("edit", edited, at(change), at(change + 1) - 1)
    if edited != actual:
        saved("revert", actual, at(3), at(4) - 1)
    else:
        require("revert" not in row)
    hook = row["webhook"]
    packet = {
        "product": 11,
        "sku": "LEAD-B",
        "read": at(change) // 1000,
        "previous": at(16) // 1000,
        "check_at": at(edited[0]) // 1000,
    }
    require(
        set(hook)
        == {"before", "drained", "received", "completed", "verified", "bytes", "status"}
    )
    require(
        hook["verified"] == packet
        and hook["status"] == 204
        and hook["bytes"] == len(lab.c.compact({"action": lab.r.ACTION, "arg": packet}))
    )
    require(
        (at(lag) if lag else row["edit"]["completed"])
        <= hook["before"]
        < hook["drained"]
        <= hook["received"]
        <= hook["completed"]
        < at((lag or change) + 1)
    )
    require(
        check("after", at(actual[1] + 1 if actual else 6), row["finish"]) == prior.HIGH
    )
    if not actual:
        require(not any(k in row for k in ("start", "active", "last", "end")))
        return None
    start, end = map(at, actual)
    unit = 97501 if case == "above" else 97500
    truth = prior.LOW | {"unit": unit, "total": unit + 2500}
    require(
        check("active", start, row["last"]["before"]) == truth
        and check("last", end - 2000, end - 1) == truth
    )
    prompt = case == "prompt"
    for name, due in (("start", start), ("end", end)):
        begin = name == "start"
        observed = check(name, due if prompt else end + 1000, row["after"]["before"])
        signals = (
            [
                {k: v for k, v in packet.items() if k in ("product", "sku")}
                | {"read": start // 1000}
            ]
            if prompt and begin
            else []
        )
        require(
            observed
            == {
                "edge": name,
                "signals": signals,
                "due": due // 1000,
                "updates": int(prompt),
                "was": unit if prompt and not begin else 111000,
                "saved": unit if prompt and begin else 111000,
            }
        )
    require(row["start"]["completed"] <= row["end"]["before"])
    if prompt:
        require(row["start"]["completed"] <= row["active"]["before"])
    return start, end, unit


def revised_due(row, case, m, due, step):
    lane = row["lanes"][m]
    hook = row["webhook"]
    previous = lane["checks"][step - 1]["public"][0][1]
    if m in lab.REVISED and previous <= hook["completed"] < due:
        cmd = lane["receive"]
        require(hook["completed"] <= cmd["before"] < cmd["completed"] < due)
        at = hook["verified"]["check_at"] * 1000
        if case in ("lag", "stall"):
            require(cmd["before"] >= at)
        else:
            require(cmd["completed"] < at)
        if case == "lag" and m == "grace":
            require(cmd["completed"] < at + 1000)
        if case == "stall" or case == "lag" and m != "grace":
            state = "late"
        else:
            if step == 2:
                state = "reserved"
            elif at + 1000 >= due:
                state = "tracked"
            else:
                state = "earlier"
                due = at + 1000
        require(cmd["result"] == {"state": state, "next": due})
    require(("wake" in lane) == (m != "html" and case == "prompt"))
    if step == 1 and "wake" in lane:
        cmd = lane["wake"]
        ready = row["start"]["completed"]
        require(ready <= cmd["before"] < cmd["completed"] < due)
        moved = min(due, row["epoch"] + 4000)
        require(
            cmd["result"]
            == {"state": "earlier" if moved < due else "unchanged", "next": moved}
        )
        due = moved
    return due


def score(row, case, m, live):
    epoch = row["epoch"]
    lane = row["lanes"][m]
    p = lab.policy(epoch, m)
    checks = lane["checks"]
    require(2 <= len(checks) <= p["reads"])
    due = lane["begin"]["next"]
    require(lane["begin"]["state"] == "armed" and epoch <= due < epoch + 1000)
    require(
        ("receive" in lane)
        == (m in lab.REVISED and row["webhook"]["completed"] < checks[-1]["at"])
    )
    private = 0
    for i, r in enumerate(checks):
        if i:
            due = revised_due(row, case, m, due, i)
        start = r["at"]
        require(
            due is not None
            and 0 <= start - due < 1000
            and r["reads"] == i + 1
            and not r["hide"]
        )
        prior.traffic(r["public"], start, row["finish"], [200])
        left, right, _, _ = r["public"][0]
        before = right < row["edit"]["before"]
        require(
            before or (i > 0 and left >= row.get("revert", row["edit"])["completed"])
        )
        if i:
            require(start >= checks[i - 1]["public"][0][1])
        on = bool(live and live[0] <= left < live[1])
        hint = None
        if m != "html":
            if before:
                hint = epoch // 1000 + 16
            elif live and right < live[0]:
                hint = live[0] // 1000
        require(
            r["page"]
            == {"unit": live[2] if on else 111000, "sale": on, "check_at": hint}
        )
        private += len(r["private"])
        require(private <= 3 and r["spent"] * 3 == private)
        if on and live[2] == 97500:
            require(
                i and i + 1 == len(checks) and r["values"] == [97500, 2500, 0, 100000]
            )
            prior.traffic(r["private"], right, r["checked"], [200, 200, 201])
            proof = r["proof"]
            a.valid(proof, p, r["private"][-1][0], r["checked"])
            require(
                proof["unit"] == 97500
                and proof["start"] * 1000 == live[0]
                and proof["end"] * 1000 == live[1]
            )
            valid = r["checked"] + a.MINIMUM <= live[1] - 1000
            require(
                r["state"] == ("checked" if valid else "short")
                and bool(r["alerts"]) == valid
            )
            due = None
        else:
            require(not private and not r["alerts"])
            require(r["state"] == ("above" if on else "planned" if hint else "regular"))
            due = a.plan(p, start, i + 1, hint)
        require(r["next"] == due)
    require(due is None)
    require(
        all(
            r["alerts"] == [] or len(r["alerts"]) == 1 and r["alerts"][0]["number"] == 1
            for r in checks
        )
    )
    duration, gap, left = prior.verify_screen(lane, row, live, checks[-1])
    return {
        "visible": duration,
        "left": left,
        "gap": gap,
        "public": len(checks),
        "private": private,
        "times": [r["at"] - epoch for r in checks],
        "state": checks[-1]["state"],
        "change": lane.get("receive", {}).get("result", {}).get("state"),
    }


def verify(data, *, spread=False):
    cases = lab.ADDED if spread else lab.CASES
    require(data["kit"] == lab.t.b.base.digest(lab.kit.package()))
    require(
        len(data["calibration"]) == len(lab.MODES)
        and tuple(data["cases"]) == tuple(cases)
    )
    for mapping in data["calibration"]:
        require(
            set(mapping) == {"wrong", "exact", "blank"}
            and len(set(mapping.values())) == 3
            and all(len(bytes.fromhex(v)) == 32 for v in mapping.values())
        )
    finish = 0
    out = {}
    for i, (case, row) in enumerate(data["cases"].items()):
        require(row["first"]["before"] > finish)
        finish = row["finish"]
        require(tuple(row["lanes"]) == lab.MODES[i:] + lab.MODES[:i])
        live = examine(case, row)
        out[case] = {
            "eligible": bool(live and live[2] == 97500),
            "actual": cases[case][1],
            "edit": lab.LATER.get(case, 2),
            "webhook": row["webhook"]["received"] - row["epoch"],
            "methods": {m: score(row, case, m, live) for m in lab.MODES},
        }
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    cli.add_argument("--spread", action="store_true")
    args = cli.parse_args()
    source, target = (
        (lab.EXTRA_RAW, lab.EXTRA) if args.spread else (lab.RAW, lab.REPORT)
    )
    raw = (source if args.accept else target).read_bytes()
    report = verify(json.loads(raw), spread=args.spread)
    for m in lab.MODES:
        rows = [case["methods"][m] for case in report.values()]
        print(
            m,
            [row["visible"] for row in rows],
            sum(row["public"] for row in rows),
            sum(row["private"] for row in rows),
            max(row["gap"] for row in rows),
        )
    if args.accept:
        target.write_bytes(raw)

"""Audit every scheduled call, queue response, cart proof and desktop sample offline."""

import argparse
import hashlib
import json
import statistics

from tools import nativewatch as n
from tools.sale_times import require

from . import nativewatch_check as prev
from . import wire_live as lab

RESULT = lab.kit.ROOT / "results/wire.json"


def record(case):
    require(case in lab.CASES)
    return json.loads((lab.RAW / ("wire-" + case + ".json")).read_bytes())


def updates(row, live):
    opening = None
    for r in row["ops"]:
        require(r.get("response") is None or r["op"] in ("deliver", "fail"))
        require(not {"messages", "signature", "body", "secret"} & r.keys())
        if r["op"] in ("deliver", "fail"):
            require(not r["updates"] and not r["capture"])
            require(r["response"] == (200 if r["op"] == "deliver" else 503))
            continue
        (u,) = r["updates"]
        require(r["began"] <= u["at"] <= r["completed"] and u["object"] == r["price"])
        expected = {"end": live[2] if live else None, "start": 111000}.get(
            r["op"], r["price"]
        )
        require(u["stored"] == expected)
        if r["price"] == 111000:
            require(not r["capture"])
            continue
        require(
            live
            and opening is None
            and r["op"] in ("start", "sale")
            and live[0] <= r["began"] < r["completed"] < live[1]
        )
        (sample,) = r["capture"]
        require(u["at"] <= sample["at"] <= r["completed"])
        require(
            sample["event"]
            == {
                "origin": n.c.LAB,
                "product": 11,
                "sku": "LEAD-B",
                "modified": r["began"] // 1000,
                "kind": "active",
                "unit": live[2],
                "start": live[0] // 1000,
                "end": live[1] // 1000,
            }
        )
        n.validate(sample["event"], lab.grant(row["epoch"], "save"), sample["at"])
        opening = r
    require(bool(opening) == bool(live))
    return opening


def schedule(row, m, live):
    q = row["epoch"]
    lane = row["lanes"][m]
    first, second = lane["checks"]
    initial = first["at"] + lab.base.cadence(m) * 1000
    require(first["next"] == initial)
    due = initial
    trace = []
    for i, r in enumerate(row["ops"]):
        if m in lab.REPEAT and r["capture"]:
            msg = r["capture"][0]["event"]
            ready = r["completed"]
        elif m in ("active", "plan", "filtered") and r["op"] == "deliver":
            msg = r["event" if m == "plan" else "current"]
            ready = r["ready"]
            if m == "filtered":
                price = lab.lab.price_block(r["html"])
                if not price["sale"] or price["unit"] > 97500:
                    continue
        else:
            continue
        if ready >= due:
            break
        require(len(trace) < len(lane["events"]))
        ev = lane["events"][len(trace)]
        require(
            i == ev["op"]
            and ready <= ev["before"] <= ev["completed"] <= second["at"]
            and ev["before"] < due
        )
        before = due
        if m == "filtered" or (
            msg["kind"] == "active"
            and msg["unit"] <= 97500
            and ev["completed"] + n.a.MINIMUM <= live[1] - 1000
        ):
            due = ev["next"]
            require(ev["before"] <= due <= ev["completed"])
        elif msg["kind"] == "future":
            require(m == "plan")
            due = (msg["start"] + 1) * 1000
        else:
            due = initial
        expected = (
            "requested"
            if m == "filtered"
            else ("moved" if due != before else "unchanged")
        )
        require(ev["state"] == expected and ev["next"] == due)
        trace.append([i, due - q])
    require(len(trace) == len(lane["events"]) and second["at"] >= due)
    return trace, due


def callbacks(row, lane, due):
    first, last = lane["checks"]
    seen = bool(last["alerts"])
    expected = (
        ["begin", "tick"]
        + ["notice"] * len(lane["events"])
        + ["tick"]
        + ["display"] * int(seen)
        + ["stop"]
    )
    calls = lane["calls"]
    require([c["op"] for c in calls] == expected)
    events = iter(lane["events"])
    ticks = iter(lane["checks"])
    end = row["epoch"]
    for call in calls:
        op, began = call["op"], call["before"]
        require(end <= began <= call["completed"])
        end = call["completed"]
        if op == "display":
            require(
                call["reply"] == {} and began <= lane["sent"] <= end <= row["finish"]
            )
            continue
        if op == "begin":
            r = lane["begin"]
            require(r["state"] == "armed" and began <= r["next"] <= end)
        elif op == "tick":
            r = next(ticks)
            when = lane["begin"]["next"] if r is first else due
            require(
                when <= began <= r["at"] <= r["public"][-1][1] <= end <= row["finish"]
            )
            if r["private"]:
                require(r["checked"] <= end)
        elif op == "notice":
            r = next(events)
            require(began == r["before"] and r["completed"] <= end)
        else:
            require(began > row["finish"])
            r = {"state": "stopped", "next": None}
        alerts = r.get("alerts", [])
        require(
            call["reply"]
            == {
                "state": r["state"],
                "next": r["next"],
                "alerts": len(alerts),
                "hide": alerts[0]["hide_by"] if alerts else None,
            }
        )
    return calls[-3 if seen else -2]["before"]


def verify(case, row, *, repeat=False):
    group = lab.REPEAT if repeat else lab.MODES
    require(
        case in lab.CASES
        and row["kit"] == hashlib.sha256(lab.kit.package()).hexdigest()
    )
    require(row["startup"] > 0 and set(row["lanes"]) == set(group))
    require(len(row["calibration"]) == len(group))
    for marks in row["calibration"]:
        require(
            set(marks) == {"blank", "exact", "wrong"} and len(set(marks.values())) == 3
        )
        require(all(len(v) == 64 and int(v, 16) > 0 for v in marks.values()))
    q = row["epoch"]
    live, history = prev.store(case, row)
    opening = updates(row, live)
    for h in history:
        h["status"] = row["ops"][h["index"]]["response"]
    results = {}
    for mode in group:
        lane = row["lanes"][mode]
        grant = lab.grant(q, mode)
        trace, due = schedule(row, mode, live)
        dispatch = callbacks(row, lane, due)
        data = 0
        for i, r in enumerate(lane["checks"]):
            require(
                r["reads"] == i + 1 and not r["hide"] and (not i or r["next"] is None)
            )
            prev.traffic(r["public"], r["at"], row["finish"], [200])
            start, end, _, size = r["public"][0]
            data += size
            if not i:
                require(end < q + 2000)
            on = bool(live and live[0] <= start < live[1])
            if live:
                require(
                    (on and end < live[1])
                    or (not on and (end < live[0] or start >= live[1] + 1000))
                )
            require(
                r["page"]
                == {"sale": on, "unit": live[2] if on else 111000, "check_at": None}
            )
            if not on or live[2] > 97500:
                require(not r["private"] and not r["spent"] and not r["alerts"])
                require(r["state"] == ("above" if on else "regular"))
                continue
            require(
                i == 1 and r["spent"] == 1 and r["values"] == [97500, 2500, 0, 100000]
            )
            prev.traffic(r["private"], end, r["checked"], [200, 200, 201])
            data += sum(rec[-1] for rec in r["private"])
            proof = r["proof"]
            n.a.valid(proof, grant, r["private"][-1][0], r["checked"])
            require(
                proof["unit"] == 97500
                and [proof["start"] * 1000, proof["end"] * 1000] == list(live[:2])
            )
            enough = r["checked"] + n.a.MINIMUM <= live[1] - 1000
            require(
                len(r["alerts"]) == int(enough)
                and r["state"] == ("checked" if enough else "short")
            )
        last = lane["checks"][-1]
        require(lane["accepted"] is bool(last["alerts"]))
        frames = prev.decode(lane["frames"])
        first = next((ts for ts, k in frames if k == "exact"), None)
        require((first is not None) == lane["accepted"])
        visible, gap, left = prev.agenda_check.verify_screen(lane, row, live, last)
        results[mode] = {
            "hit": bool(visible),
            "visible_ms": visible,
            "first_ms": first,
            "left_ms": left,
            "gap_ms": gap,
            "carts": last["spent"],
            "http": 2 + 3 * last["spent"],
            "bytes": data,
            "second_ms": last["at"] - q,
            "state": last["state"],
            "events": trace,
            "due_ms": due - q,
            "dispatch_ms": dispatch - q,
            "checked_ms": last["checked"] - q if "checked" in last else None,
            "sent_ms": lane["sent"] - q if "sent" in lane else None,
        }
    return {
        "eligible": case not in ("above", "cancel"),
        "start": (lab.base.CASES | lab.base.RECOVERY)[case][0],
        "saved_ms": opening["completed"] - q if opening else None,
        "during_save": opening["updates"][0]["stored"] if opening else None,
        "confirmed_price": opening["price"] if opening else None,
        "history": history,
        "methods": results,
    }


def report():
    cases = {k: verify(k, record(k)) for k in lab.CASES}
    totals = {}
    for m in lab.MODES:
        rows = [r["methods"][m] for r in cases.values()]
        t = {
            key: sum(r[key] for r in rows) for key in ("hit", "http", "carts", "bytes")
        }
        t["left_median"] = statistics.median(r["left_ms"] for r in rows if r["hit"])
        totals[m] = t
    return {
        "kit": hashlib.sha256(lab.kit.package()).hexdigest(),
        "cases": cases,
        "totals": totals,
        "eligible": sum(c["eligible"] for c in cases.values()),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(RESULT.read_bytes()))
    print(data["totals"])

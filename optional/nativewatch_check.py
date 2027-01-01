"""Audit store jobs, constrained event rechecks, cart evidence and desktop traces."""

import argparse
import hashlib
import json
import statistics

from tools import nativewatch as n
from tools.sale_times import require

from . import agenda_check
from . import nativewatch_live as lab
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

RESULT = lab.kit.ROOT / "results/nativewatch.json"


def record(case):
    return json.loads((lab.RAW / ("nativewatch-" + case + ".json")).read_bytes())


def timeline(case):
    start, booked, extra, worker = (lab.CASES | lab.RECOVERY)[case]
    if case in lab.RECOVERY:
        if booked:
            yield 2, "sale", 6
            yield 3, "deliver", None
        yield 6, "start" if booked else "sale", 6
        if worker in ("fail", "retry"):
            yield 6, "fail", None
        if worker != "fail":
            yield 7, "deliver", None
        yield 16, "end", 6
        yield 17, "deliver", None
        return
    if booked or extra == "edit":
        yield (
            2,
            "sale" if booked else "edit",
            (6 if extra in ("move", "reset") else start) if booked else None,
        )
        if worker != "deferred":
            yield 2, "deliver", None
    if extra in ("move", "reset"):
        yield 4, ("sale" if extra == "move" else "reset"), start
        yield 4, "deliver", None
    if start:
        yield start, "start" if booked else "sale", start
        if worker == "prompt":
            yield start, "deliver", None
        if worker == "late":
            yield start + 6, "deliver", None
        yield start + 10, "end", start
        yield start + 11, "deliver", None


def store(case, row):
    q = row["epoch"]
    start = (lab.CASES | lab.RECOVERY)[case][0]
    unit = 97501 if case == "above" else 97500
    opening = q + start * 1000 if start else None
    live = (opening, opening + 10000, unit) if start else None
    require(
        q % 1000 == 0 and row["initial"]["before"] < row["initial"]["completed"] < q
    )
    require(
        row["initial"]["result"] == HIGH
        and lab.lab.price_block(row["preview"])
        == {"unit": 111000, "sale": False, "check_at": None}
    )
    after = row["after"]
    require(
        after["before"] < after["completed"] <= row["finish"]
        and after["result"] == HIGH
    )
    if not start:
        require(
            "active" not in row and "last" not in row and after["before"] >= q + 15000
        )
    else:
        for k in ("active", "last"):
            cart = row[k]
            require(opening <= cart["before"] < cart["completed"] < live[1])
            require(cart["result"] == LOW | {"unit": unit, "total": unit + 2500})
        require(
            row["active"]["completed"] < row["last"]["before"]
            and row["last"]["before"] >= live[1] - 2000
        )
        require(after["before"] >= live[1] + 1000)
    job = []
    history = []
    last = q
    due = None
    modified = None
    jobs = set()
    plan = list(timeline(case))
    require(len(row["ops"]) == len(plan))
    for i, (r, (offset, op, when)) in enumerate(zip(row["ops"], plan, strict=True)):
        earliest = q + offset * 1000
        require(
            r["op"] == op and r["before"] == job and last <= r["began"] < r["completed"]
        )
        require(earliest <= r["began"] < r["completed"] < earliest + 1750)
        last = r["completed"]
        if op not in ("deliver", "fail"):
            require(len(r["after"]) == 1)
            if job:
                require(r["after"] == job)
            else:
                (ident,) = r["after"]
                require(ident.isdigit() and int(ident) > 0 and ident not in jobs)
                jobs.add(ident)
            job = r["after"]
            due = q // 1000 + when if when else None
            modified = r["completed"] // 1000
            require(r["began"] // 1000 == modified)
        require(r["start"] == due and r["end"] == (due + 10 if due else None))
        on = bool(live and opening <= r["began"] < live[1])
        require(r["price"] == (unit if on else 111000))
        require(type(r["on_sale"]) is bool and (op == "end" or r["on_sale"] == on))
        if op in ("deliver", "fail"):
            require(len(job) == 1 and 0 < r["size"] <= 65536)
            if op == "fail" and case == "retry":
                (job2,) = r["after"]
                require(job2.isdigit() and job2 not in jobs)
                jobs.add(job2)
            else:
                require(not r["after"])
            require(
                r["began"]
                <= r["accepted"]
                <= r["completed"]
                <= r["ready"]
                <= row["finish"]
            )
            last = r["ready"]
            job = r["after"]
            tag = lab.lab.price_block(r["html"])
            require(tag == {"sale": on, "unit": r["price"], "check_at": None})
            event = {
                "origin": n.c.LAB,
                "product": 11,
                "sku": "LEAD-B",
                "kind": "regular",
                "modified": modified,
                "start": None,
                "end": None,
                "unit": None,
            }
            if on:
                event.update(kind="active", unit=unit, start=due, end=due + 10)
            require(r["current"] == event)
            if due and r["accepted"] < due * 1000:
                event.update(kind="future", start=due)
            require(r["event"] == event)
            for k in ("current", "event"):
                n.validate(r[k], lab.lab.policy(q, "active"), r["accepted"])
            history.append(
                {
                    "index": i,
                    "at": last - q,
                    "kind": event["kind"],
                    "start": due - q // 1000 if event["start"] else None,
                    "bytes": r["size"],
                }
            )
    require(not job)
    if case in lab.RECOVERY:
        require(len(row["sweeps"]) == 3)
        ops = row["ops"]
        failures = 0
        for r in ops:
            if r["op"] in ("deliver", "fail"):
                failures = int(r["op"] == "fail")
                require(r["response"] == (503 if failures else 200))
            else:
                require(r["response"] is None)
            require(r["failures"] == failures)
        for off, probe in zip((3250, 7250, 11250), row["sweeps"], strict=True):
            require(q + off <= probe["began"] < probe["completed"] < q + off + 950)
            prev = [e for e in ops if e["completed"] <= probe["began"]]
            later = [e for e in ops if e["began"] >= probe["completed"]]
            require(len(prev) + len(later) == len(ops))
            require(probe["pending"] == (prev[-1]["after"] if prev else []))
            require(probe["failures"] == (prev[-1]["failures"] if prev else 0))
            if probe["pending"]:
                require(
                    later[0]["op"] == "deliver"
                    and later[0]["began"] - probe["completed"] < 500
                )
        require(
            [len(z["pending"]) for z in row["sweeps"]]
            == [int(case == "sweep"), int(case != "failed"), 0]
        )
    return live, history


def decisions(row, mode, live):
    q = row["epoch"]
    lane = row["lanes"][mode]
    first, second = lane["checks"]
    initial = first["at"] + lab.cadence(mode) * 1000
    require(first["next"] == initial)
    due = initial
    expect = []
    events = lane["events"]
    for i, r in enumerate(row["ops"]):
        if mode == "instant":
            if not live or r["op"] not in ("sale", "start") or r["began"] < live[0]:
                continue
            ready = r["completed"]
        elif mode in ("any", "active", "plan", "filtered") and r["op"] == "deliver":
            ready = r["ready"]
            if mode == "filtered":
                tag = lab.lab.price_block(r["html"])
                if not tag["sale"] or tag["unit"] + 2500 > 100000:
                    continue
        else:
            continue
        if ready >= due:
            break
        require(len(expect) < len(events))
        res = events[len(expect)]
        require(
            res["op"] == i
            and ready <= res["before"] <= res["completed"] <= second["at"]
        )
        require(res["completed"] - ready < 500 and res["before"] < due)
        before = due
        immediate = True
        if mode in ("active", "plan"):
            msg = r["event" if mode == "plan" else "current"]
            immediate = (
                msg["kind"] == "active"
                and msg["unit"] <= 97500
                and res["before"] + 4400 <= msg["end"] * 1000
            )
            if not immediate:
                due = (msg["start"] + 1) * 1000 if msg["kind"] == "future" else initial
        if immediate:
            require(res["before"] <= res["next"] <= res["completed"])
            due = res["next"]
        state = (
            "requested"
            if mode not in ("active", "plan")
            else "moved"
            if before != due
            else "unchanged"
        )
        require(res["next"] == due and res["state"] == state)
        expect.append([i, due - q])
    require(len(expect) == len(events) and 0 <= second["at"] - due < 500)
    return expect


def verify(case, row, sha):
    require(row["kit"] == sha and set(row["lanes"]) == set(lab.MODES))
    q = row["epoch"]
    require(len(row["calibration"]) == len(lab.MODES))
    for marks in row["calibration"]:
        require(
            set(marks) == {"blank", "exact", "wrong"} and len(set(marks.values())) == 3
        )
        require(all(len(v) == 64 and int(v, 16) > 0 for v in marks.values()))
    live, history = store(case, row)
    results = {}
    for mode, lane in row["lanes"].items():
        grant = lab.lab.policy(q, mode) | {"cadence": lab.cadence(mode), "reads": 2}
        require(len(lane["checks"]) == 2 and lane["begin"]["state"] == "armed")
        require(q <= lane["begin"]["next"] <= lane["checks"][0]["at"] < q + 1500)
        trace = decisions(row, mode, live)
        data = 0
        for i, r in enumerate(lane["checks"]):
            require(
                r["reads"] == i + 1 and not r["hide"] and (not i or r["next"] is None)
            )
            traffic(r["public"], r["at"], row["finish"], [200])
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
            traffic(r["private"], end, r["checked"], [200, 200, 201])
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
        frames = decode(lane["frames"])
        first = next((ts for ts, k in frames if k == "exact"), None)
        require((first is not None) == lane["accepted"])
        visible, gap, left = agenda_check.verify_screen(lane, row, live, last)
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
        }
    return {
        "eligible": case not in ("above", "cancel"),
        "start": (lab.CASES | lab.RECOVERY)[case][0],
        "history": history,
        "methods": results,
    }


def report():
    sha = hashlib.sha256(
        (lab.RAW / "nativewatch-original.zip").read_bytes()
    ).hexdigest()
    require(sha == "2544ea6ea7de53c48cdb98929110109fbb9ba9933f2bf38fbfbd477ad80d21ea")
    cases = {name: verify(name, record(name), sha) for name in lab.CASES}
    totals = {}
    for mode in lab.MODES:
        matches = [x["methods"][mode] for x in cases.values()]
        totals[mode] = {
            k: sum(r[k] for r in matches) for k in ("hit", "http", "carts", "bytes")
        }
        totals[mode]["left_median"] = statistics.median(
            r["left_ms"] for r in matches if r["hit"]
        )
    return {
        "kit": sha,
        "cases": cases,
        "totals": totals,
        "eligible": sum(r["eligible"] for r in cases.values()),
    }


RECHECK = RESULT.with_name("nativewatch-recovery.json")


def recovery():
    sha = hashlib.sha256(lab.kit.package()).hexdigest()
    cases = {}
    for case in lab.RECOVERY:
        row = record(case)
        checked = verify(case, row, sha)
        checked["status"] = [op["response"] for op in row["ops"] if op["response"]]
        checked["probes"] = [
            {
                "at": s["began"] - row["epoch"],
                "ms": s["completed"] - s["began"],
                "waiting": len(s["pending"]),
                "failures": s["failures"],
            }
            for s in row["sweeps"]
        ]
        cases[case] = checked
    return {"kit": sha, "cases": cases}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    cli.add_argument("--recovery", action="store_true")
    args = cli.parse_args()
    if args.recovery:
        value = recovery()
        if args.write:
            RECHECK.write_text(json.dumps(value, indent=2) + "\n")
        require(value == json.loads(RECHECK.read_bytes()))
        print({k: r["status"] for k, r in value["cases"].items()})
        raise SystemExit
    value = report()
    if args.write:
        RESULT.write_text(json.dumps(value, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes()) == value)
    print(value["totals"])

"""Replay matched price readers, both cart protocols, web requests and desktop samples."""

import argparse
import hashlib
import json
from statistics import median

from tools import agenda as a
from tools import swift_kit
from tools.sale_times import require, unique

from . import swift_live as lab
from . import wire_check as wire

RESULT = swift_kit.ROOT / "results/swift.json"
COSTS = ("http", "carts", "bytes", "sql", "cpu_us", "callbacks")


def record(name):
    return json.loads(lab.path(name).read_bytes(), object_pairs_hook=unique)


def schedule(name, row, mode, opening):
    lane = row["lanes"][mode]
    first, last = lane["checks"]
    due = first["at"] + 14000
    require(first["next"] == due and last["next"] is None)
    events = lane["events"]
    if not opening:
        require("release" not in row and not events)
        return due, []
    release = row["release"]
    if name in lab.STRESS:
        end = opening["end"] * 1000
        target = end - a.MINIMUM - a.n.SKEW - int(name[1:])
        require(target <= release < target + 50)
    else:
        require(opening["completed"] <= release < opening["completed"] + 100)
    (event,) = events
    require(row["ops"][event["op"]] == opening)
    require(
        opening["completed"]
        <= release
        <= event["before"]
        <= event["completed"]
        <= last["at"]
    )
    require(event["before"] < due)
    if name == "above":
        require(event["state"] == "unchanged" and event["next"] == due)
    else:
        require(event["state"] == "moved")
        due = event["next"]
        require(
            event["before"] <= due <= event["completed"]
            and due + a.MINIMUM <= (opening["end"] - 1) * 1000
        )
    return due, [[event["op"], due - row["epoch"]]]


def audit_server(lane, mode, delay):
    requests = [z for c in lane["checks"] for z in c["public"] + c["private"]]
    metrics = lane["metrics"]
    require(len(requests) == len(metrics))
    serial = not lab.batch(mode)
    public = int(mode in ("api", "batch"))
    calls = [public, public]
    if lane["checks"][-1]["spent"]:
        calls.extend([1, 1, 1] if serial else [1, 3])
    require(len(calls) == len(requests))
    for obs, net, count in zip(metrics, requests, calls, strict=True):
        require(set(obs) == {"status", "callbacks", "sql", "cpu_us"})
        require(all(type(x) is int for x in obs.values()))
        require(obs["status"] == net[2] and obs["callbacks"] == count)
        require(obs["sql"] > 0 and obs["cpu_us"] > 0)
        require(net[1] - net[0] >= delay)
    return {
        key: sum(r[key] for r in metrics) for key in ("callbacks", "sql", "cpu_us")
    } | {
        "http": len(metrics),
        "bytes": sum(r[-1] for r in requests),
        "carts": lane["checks"][-1]["spent"],
    }


def audit_lane(name, row, mode, live, opening):
    q = row["epoch"]
    lane = row["lanes"][mode]
    policy = lab.wire.grant(q, "save")
    first, last = lane["checks"]
    due, trace = schedule(name, row, mode, opening)
    dispatch = wire.callbacks(row, lane, due)
    for i, r in enumerate((first, last)):
        require(r["reads"] == i + 1 and not r["hide"])
        wire.prev.traffic(r["public"], r["at"], row["finish"], [200])
        start, done, _, _ = r["public"][0]
        on = bool(i and live)
        if not i:
            require(done < q + 2000)
        elif on:
            require(opening["completed"] <= start < done < live[1])
        require(
            r["page"]
            == {"sale": on, "unit": live[2] if on else 111000, "check_at": None}
        )
        if not on or live[2] > 97500:
            require(not r["alerts"] and r["private"] == [] and r["spent"] == 0)
            require(r["state"] == ("above" if on else "regular"))
            require(all(k not in r for k in ("proof", "checked", "values", "subcodes")))
            continue
        require(
            r is last and r["spent"] == 1 and r["values"] == [97500, 2500, 0, 100000]
        )
        if lab.batch(mode):
            require(
                r["subcodes"] == [200, 201]
                and all(type(s) is int for s in r["subcodes"])
            )
            codes = [200, 207]
        else:
            require("subcodes" not in r)
            codes = [200, 200, 201]
        wire.prev.traffic(r["private"], done, r["checked"], codes)
        proof = r["proof"]
        a.valid(proof, policy, r["private"][-1][0], r["checked"])
        require(
            proof["unit"] == live[2]
            and (proof["start"] * 1000, proof["end"] * 1000) == live[:2]
        )
        timely = r["checked"] + a.MINIMUM <= live[1] - a.n.SKEW
        require(
            len(r["alerts"]) == int(timely)
            and r["state"] == ("checked" if timely else "short")
        )
    require(lane["accepted"] is bool(last["alerts"]))
    visible, gap, left = wire.prev.agenda_check.verify_screen(lane, row, live, last)
    first_ms = next(
        (t for t, k in wire.prev.decode(lane["frames"]) if k == "exact"), None
    )
    require(bool(visible) == (first_ms is not None))
    return audit_server(lane, mode, row["delay_ms"]) | {
        "hit": bool(visible),
        "visible_ms": visible,
        "first_ms": first_ms,
        "left_ms": left,
        "gap_ms": gap,
        "state": last["state"],
        "events": trace,
        "second_ms": last["at"] - q,
        "due_ms": due - q,
        "dispatch_ms": dispatch - q,
        "checked_ms": last["checked"] - q if "checked" in last else None,
        "sent_ms": lane["sent"] - q if "sent" in lane else None,
    }


def verify(name, row, *, order=None, delay=None):
    require(name in lab.CASES)
    if order is None:
        order = lab.CASES.index(name) % len(lab.MODES)
    if delay is None:
        delay = lab.proxy_delay(name)
    require(tuple(row["lanes"]) == lab.MODES[order:] + lab.MODES[:order])
    require(row["kit"] == hashlib.sha256(swift_kit.package()).hexdigest())
    require(row["delay_ms"] == delay and row["startup"] > 0)
    require(len(row["calibration"]) == len(lab.MODES))
    for marks in row["calibration"]:
        require(
            set(marks) == {"blank", "exact", "wrong"} and len(set(marks.values())) == 3
        )
        require(all(len(v) == 64 and int(v, 16) > 0 for v in marks.values()))
    live, _ = wire.prev.store(lab.source(name), row)
    opening = wire.updates(row, live)
    q = row["epoch"]
    eligible = name not in ("cancel", "above")
    return {
        "eligible": eligible,
        "delay_ms": row["delay_ms"],
        "start": (live[0] - q) // 1000 if live else None,
        "saved_ms": opening["completed"] - q if opening else None,
        "release_ms": row["release"] - q if opening else None,
        "deadline_ms": live[1] - q - a.n.SKEW - a.MINIMUM if eligible else None,
        "methods": {m: audit_lane(name, row, m, live, opening) for m in lab.MODES},
    }


def report():
    cases = {}
    last = 0
    for name in lab.CASES:
        row = record(name)
        require(row["epoch"] > last)
        cases[name] = verify(name, row)
        last = row["finish"]
    totals = {}
    for m in lab.MODES:
        rows = [v["methods"][m] for v in cases.values()]
        totals[m] = {k: sum(r[k] for r in rows) for k in ("hit", *COSTS)}
        totals[m]["left_median"] = median(r["left_ms"] for r in rows if r["hit"])
    return {
        "kit": hashlib.sha256(swift_kit.package()).hexdigest(),
        "cases": cases,
        "eligible": sum(v["eligible"] for v in cases.values()),
        "totals": totals,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(RESULT.read_bytes(), object_pairs_hook=unique))
    print(data["totals"])

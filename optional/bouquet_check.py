"""Independently replay the seller saves, filters, ordered carts and captured desktops."""

import argparse
import json
from itertools import pairwise

from tools.sale_times import require

from . import bouquet_live as lab
from .counter_check import traffic
from .evening_check import interval, same
from .woo.screen import decode

BOTH = {"api", "tag", "second"}
SKUS = {10: "LEAD-A", 11: "LEAD-B", 12: "LEAD-C"}
REGULAR = {10: 111000, 11: 111000, 12: 102000}


def changes(row, case):
    spec = lab.CASES[case]
    epoch = row["epoch"]
    require(type(epoch) is int and epoch % 1000 == 0)
    base = epoch // 1000
    state = {}
    old = {}
    initial = interval(row["prior"], epoch - 3500, epoch - 1)
    edit = interval(row["edit"], epoch + 3000, epoch + 4999)
    require(("clear" in row) == ("R" in spec))
    if "clear" in row:
        same(
            interval(row["clear"], epoch + 1700, epoch + 2999),
            [
                {
                    "item": 10,
                    "unit": None,
                    "start": None,
                    "end": None,
                    "transition": None,
                }
            ],
        )
    seen = set()
    for prior, entries, mask in [(True, initial, "ORD"), (False, edit, "SNRDFX")]:
        ids = [i for i, k in zip(lab.KEYS, spec, strict=True) if k in mask]
        require([d["item"] for d in entries] == ids)
        for data, i in zip(entries, ids, strict=True):
            k = spec[i - 10]
            trans = data["transition"]
            moment = trans["regular_at"]
            uid = trans["id"]
            require(lab.b.n.k.UUID.fullmatch(uid) and type(moment) is int)
            if not prior and k == "D":
                same(trans, old[i]["transition"])
            else:
                issued = row["prior" if prior else "edit"]
                require(
                    issued["before"] // 1000 <= moment <= issued["completed"] // 1000
                )
                require(uid not in seen)
                seen.add(uid)
            same(
                data,
                {
                    "item": i,
                    "unit": 97501 if k == "X" else 97500,
                    "start": base + (-15 if prior else 3),
                    "end": base + (12 if k == "S" else 19),
                    "transition": {"id": uid, "regular_at": moment},
                },
            )
            if prior:
                old[i] = data
            state[i] = data
    snapshots = {}
    for key, left, right in (
        ("truth", row["edit"]["completed"], epoch + 5999),
        ("last", epoch + 13000, epoch + 18000),
        ("after", epoch + 20200, row["finish"]),
    ):
        snapshots[key] = {}
        for i, item in zip(lab.KEYS, row[key], strict=True):
            live = i in state and state[i]["end"] * 1000 > left
            unit = state[i]["unit"] if live else REGULAR[i]
            fee = 2200 if spec[i - 10] == "F" else 0
            actual = interval(item, left, right)
            same(
                actual,
                {
                    "sku": SKUS[i],
                    "unit": unit,
                    "shipping": 2500,
                    "fee": fee,
                    "total": unit + 2500 + fee,
                },
            )
            snapshots[key][i] = actual
    return old, state, snapshots["truth"], seen


def offer(data, when):
    return {
        "product": data["item"],
        "sku": SKUS[data["item"]],
        "unit": data["unit"],
        "regular_at": data["transition"]["regular_at"],
        "instance": data["transition"]["id"],
        "end": data["end"],
        "read": when,
    }


def view(t, ids, state, m, receipt):
    rows = []
    for i, rec in zip(ids, t, strict=True):
        active = i in state
        hint = None
        if active:
            d = state[i]
            if m in BOTH:
                when = rec["offer"]["read"]
                require(
                    type(when) is int
                    and receipt[0] // 1000 <= when <= receipt[1] // 1000
                )
                hint = offer(d, when)
            if m == "end":
                hint = {"end": d["end"]}
            if m == "fresh":
                hint = {"regular_at": d["transition"]["regular_at"]}
        rows.append(
            {
                "item": i,
                "unit": state[i]["unit"] if active else REGULAR[i],
                "sale": active,
                "offer": hint,
            }
        )
    same(t, rows)


def screen(lane, row, selected, alert):
    epoch = row["epoch"]
    series = [(epoch + t, k) for t, k in decode(lane["frames"])]
    gaps = [v[0] - u[0] for u, v in pairwise(series)]
    require(
        0 < min(gaps) <= max(gaps) <= 100
        and series[0][0] < epoch
        and series[-1][0] > row["finish"]
    )
    require(series[0][1] == series[-1][1] == "blank")
    name = SKUS[selected][-1] if selected else None
    require(all(k in ("blank", "unknown", name) and k is not None for t, k in series))
    unknown = sum(k == "unknown" for t, k in series)
    quality = {"unknown": unknown, "gap": max(gaps), "first": None, "duration": 0}
    visible = [t for t, k in series if k == name]
    require(lane["display"] is bool(visible))
    if not visible:
        require(not alert and "sent" not in lane and "closed" not in lane)
        return quality
    require(alert)
    head, tail = visible[0], visible[-1]
    cleared = next(t for t, k in series if t > tail and k == "blank")
    require(
        lane["tick"]["completed"] <= lane["sent"] <= head <= tail < alert["expires"]
    )
    require(
        alert["hide_by"] <= lane["closed"] <= alert["expires"]
        and cleared <= alert["expires"]
    )
    require(all(k == name for t, k in series if head <= t <= tail))
    return quality | {"first": head - epoch, "duration": tail - head}


def assess(row, m, ids, old, state, truth, goal):
    lane = row["lanes"][m]
    require(set(lane) <= {"begin", "tick", "frames", "sent", "closed", "display"})
    epoch = row["epoch"]
    start = interval(lane["begin"], epoch, epoch + 1699)
    stamp = start["created"]
    require(lane["begin"]["before"] <= stamp <= lane["begin"]["completed"])
    begin = {"state": "armed", "next": epoch + 6000, "created": stamp}
    initial = []
    if m == "remember":
        initial = start["traffic"]
        traffic(initial, stamp, lane["begin"]["completed"], [200])
        view(start["initial"], ids, old, m, initial[0])
        begin.update(initial=start["initial"], traffic=initial)
    same(start, begin)
    result = interval(lane["tick"], epoch + 6000, epoch + 12999)
    require(
        set(result)
        == {
            "at",
            "rows",
            "traffic",
            "state",
            "next",
            "spent",
            "attempts",
            "alerts",
            "hide",
        }
    )
    require(
        lane["tick"]["before"] <= result["at"] < epoch + 7000
        and result["next"] is None
        and result["hide"] == []
    )
    net = result["traffic"]
    traffic(net[:1], result["at"], lane["tick"]["completed"], [200])
    require(net[0][1] < epoch + 8000)
    view(result["rows"], ids, state, m, net[0])
    candidates = []
    for i in ids:
        if i not in state or truth[i]["unit"] + 2500 > 100000:
            continue
        if m == "remember" and i in old:
            continue
        if (
            m in BOTH | {"fresh"}
            and state[i]["transition"]["regular_at"] * 1000 <= stamp + 1000
        ):
            continue
        if m in BOTH | {"end"} and state[i]["end"] * 1000 < net[0][1] + 7000:
            continue
        candidates.append(i)
    cap = {"sweep": 3, "second": 2}.get(m, 1)
    attempted = []
    selected = None
    ready = net[0][1]
    pos = 1
    alert = None
    status = "empty"
    for i in candidates[:cap]:
        line = result["attempts"][len(attempted)]
        attempted.append(i)
        at, checked = line["at"], line["checked"]
        require(ready <= at < checked <= lane["tick"]["completed"])
        item = truth[i]
        values = [item[k] for k in ("unit", "shipping", "fee", "total")]
        over = item["total"] > 100000
        codes = [200, 200, 201] if over else [200, 200, 201, 200]
        traffic(net[pos : pos + len(codes)], at, checked, codes)
        pos += len(codes)
        read = line["proof"]["read"]
        require(
            type(read) is int
            and net[pos - 1][0] // 1000 <= read <= net[pos - 1][1] // 1000
        )
        proof = offer(state[i], read)
        end = proof["end"] * 1000
        require(checked < end)
        if over:
            status = "above"
        elif proof["regular_at"] * 1000 <= stamp + 1000:
            status = "existing"
        elif checked + 7000 > end:
            status = "short"
        else:
            status = "checked"
            selected = i
            alert = {
                "number": 1,
                "sku": SKUS[i],
                "total": 100000,
                "checked": checked,
                "show_by": end - 7000,
                "hide_by": min(end - 1150, checked + 9000),
                "expires": end - 1000,
            }
        same(
            line,
            {
                "item": i,
                "at": at,
                "checked": checked,
                "values": values,
                "proof": proof,
                "state": status,
            },
        )
        ready = checked
        if selected:
            break
    require(
        len(net) == pos
        and len(result["attempts"]) == result["spent"] == len(attempted)
        and result["state"] == status
    )
    same(result["alerts"], [alert] if alert else [])
    snap = screen(lane, row, selected, alert)
    confirmed = bool(
        selected
        and not snap["unknown"]
        and snap["duration"] >= 3000
        and epoch + snap["first"] <= alert["show_by"]
    )
    require(not selected or goal)
    return snap | {
        "selected": selected,
        "confirmed": confirmed,
        "best": confirmed and selected == goal,
        "attempted": attempted,
        "state": status,
        "public": 1 + len(initial),
        "private": pos - 1,
        "body": net[0][3],
        "bytes": sum(t[3] for t in initial + net),
    }


def check_types(node):
    # Python treats True as 1 and 200.0 as 200 during equality checks.
    if type(node) is dict:
        for key, value in node.items():
            if key in ("sale", "display"):
                require(type(value) is bool)
            else:
                check_types(value)
    elif type(node) is list:
        for entry in node:
            check_types(entry)
    else:
        require(node is None or type(node) in (str, int))


def verify(data):
    check_types(data)
    require(
        set(data) == {"kit", "cases", "calibration"}
        and data["kit"] == lab.lab.digest(lab.kit.package())
    )
    require(
        tuple(data["cases"]) == tuple(lab.CASES)
        and len(data["calibration"]) == len(lab.MODES)
    )
    for record in data["calibration"]:
        require(
            set(record) == {"A", "B", "C", "wrong", "blank"}
            and len(set(record.values())) == 5
        )
        require(
            all(len(s) == 64 and bytes.fromhex(s).hex() == s for s in record.values())
        )
    report = {}
    finish = 0
    all_ids = set()
    for index, (case, row) in enumerate(data["cases"].items()):
        require(
            set(row)
            <= {
                "epoch",
                "lanes",
                "prior",
                "clear",
                "edit",
                "truth",
                "last",
                "after",
                "finish",
            }
        )
        shift = index % len(lab.MODES)
        require(tuple(row["lanes"]) == lab.MODES[shift:] + lab.MODES[:shift])
        require(row["prior"]["before"] > finish)
        finish = row["finish"]
        old, state, truth, seen = changes(row, case)
        require(not seen.intersection(all_ids))
        all_ids.update(seen)
        ids = lab.KEYS[::-1] if case == "reverse" else lab.KEYS
        goal = next(
            (
                i
                for i in ids
                if i in state
                and state[i]["transition"]["regular_at"] * 1000 > row["epoch"] + 2000
                and state[i]["end"] * 1000 >= row["epoch"] + 13000
                and truth[i]["total"] <= 100000
            ),
            None,
        )
        methods = {m: assess(row, m, ids, old, state, truth, goal) for m in lab.MODES}
        require(len({v["body"] for v in methods.values()}) == 1)
        report[case] = {"goal": goal, "methods": methods}
    return report


def summary(report):
    out = {}
    for m in lab.MODES:
        rows = [v["methods"][m] for v in report.values()]
        out[m] = {
            k: sum(t[k] for t in rows)
            for k in ("best", "confirmed", "public", "private", "bytes", "unknown")
        }
        out[m].update(
            carts=sum(len(t["attempted"]) for t in rows),
            gap=max(t["gap"] for t in rows),
        )
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    accept = cli.parse_args().accept
    raw = (lab.RAW if accept else lab.REPORT).read_bytes()
    data = json.loads(raw)
    require(raw == lab.c.compact(data) + b"\n")
    result = verify(data)
    for m, d in summary(result).items():
        print(m, d)
    if accept:
        require(lab.REPORT.resolve() == lab.REPORT)
        lab.REPORT.write_bytes(raw)

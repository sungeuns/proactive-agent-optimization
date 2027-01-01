"""Independently regrade the local HTTP exchange, visible notification and restart."""

import argparse
import hashlib
import json
import re
from itertools import pairwise
from pathlib import Path

from tools.sale_times import require

from . import select_live as trial
from .woo.screen import decode

FEES = {
    "free": (0, 0, 0),
    "first": (2200, 0, 0),
    "two": (2200, 1, 0),
    "all": (2200, 1, 2200),
}
FAULTS = [
    f"{kind}-{where}"
    for kind in ("drop", "replay", "age", "strip")
    for where in ("address", "confirm")
]
SLOTS = ("list", "cart", "address", "add", "confirm")
DONE = {"state": "done", "next": None, "alerts": [], "hide": []}
COST = ("body", "request", "headers")


def same(value, expected):
    require(json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True))


def number(value, lower=0, upper=10**15):
    require(type(value) is int and lower <= value <= upper)
    return value


def sale(row, item, epoch, ids, *, start=None, end=None):
    opening = number(row["start"], epoch + 6, epoch + 219)
    transition = row["transition"]
    second = number(transition["regular_at"], opening, opening + 3)
    if start is not None:
        require(start // 1000 <= opening <= second <= end // 1000)
    else:
        require(opening <= epoch + 8 and second < epoch + 10)
    key = transition["id"]
    require(key not in ids and trial.prior.b.n.k.UUID.fullmatch(key))
    ids.add(key)
    same(
        row,
        {
            "item": item,
            "unit": 97500,
            "start": opening,
            "end": epoch + 220,
            "transition": {"id": key, "regular_at": second},
        },
    )


def frames(rec, pick, end):
    start = rec["start"]
    data = rec["frames"]
    samples = decode(data)
    ticks = data["ticks"]
    require(len(samples) >= 20 and number(ticks[0]) <= 80)
    require(all(0 < number(t) - number(before) <= 100 for before, t in pairwise(ticks)))
    require(
        start + ticks[-1] >= rec["dismissed"] + 360 and start + ticks[-1] < end - 1000
    )
    gap = max(t - before for before, t in pairwise(ticks))
    require(rec["shown"] is (pick is not None))
    same(rec["restart"], DONE)
    if pick is None:
        same(data["states"], [[0, "blank"]])
        return gap
    (_, a), (first, b), (blank, d) = data["states"]
    require(a == d == "blank" and b == "ABC"[pick - 10])
    require(
        type(first) is int
        and type(blank) is int
        and 0 < first < blank < len(samples) - 1
    )
    onset = start + ticks[first]
    last = start + ticks[blank - 1]
    (alert,) = rec["result"]["alerts"]
    require(rec["finished"] <= onset <= alert["show_by"])
    require(last - onset >= 3000 and last <= alert["hide_by"])
    require(
        rec["dismissed"] - 100 <= last
        and start + ticks[blank] <= rec["dismissed"] + 1000
    )
    return gap


def route(mode, who, name, rec, goal, epoch, ids):
    fault = name in FAULTS
    aware = who == "packing"
    active = mode == "select" and aware
    first = rec["initial"]
    choice = (
        next((i + 10 for i, t in enumerate(first) if t <= 100000), None)
        if aware
        else 10
    )
    above = choice is not None and first[choice - 10] > 100000
    routes = list(SLOTS)
    if choice is None or (fault and name.endswith("-address")):
        routes = routes[:3]
    elif above:
        routes = routes[:4]
    if name == "rescue":
        routes += list(SLOTS[1:])
    rows = rec["traffic"]
    same([s["route"] for s in rows], routes)
    at = rec["start"]
    for i, entry in enumerate(rows):
        op = routes[i]
        when = number(entry["time"], at, rec["finished"])
        at = when
        opt = active and op in ("address", "confirm")
        last = i == len(routes) - 1
        replay = name == "replay-" + op
        lost = name == "drop-" + op or (op == "confirm" and name == "hidden" and active)
        echo = opt and not lost
        qty = (3 if op == "list" else 1) if mode == "packing" else int(echo)
        values = None
        if op in ("add", "confirm"):
            if i >= 5 or (replay and last):
                values = [10, 100000]
            else:
                values = [choice, first[choice - 10]]
        expected = {
            "route": op,
            "status": 201 if op == "add" else 200,
            "opt": opt,
            "panel": qty,
            "echo": "other" if replay else "ok" if echo else "absent",
            "rates": op == "confirm" and not replay,
            "vary": echo and name != "strip-" + op,
            "private": echo or op == "confirm",
            "age": "12" if name == "age-" + op else "0",
            "quote": values,
            "time": when,
        }
        for field in COST:
            expected[field] = number(entry[field], 1, 524288)
        same(entry, expected)
    if name == "hidden":
        sale(
            rec["reopened"][0],
            10,
            epoch,
            ids,
            start=rows[2]["time"],
            end=rows[3]["time"],
        )
        require(len(rec["reopened"]) == 1)
    state = (
        "rejected"
        if fault or name == "hidden"
        else "reranked"
        if name == "late"
        else "empty"
        if choice is None
        else "above"
        if above
        else "checked"
    )
    pick = goal if state == "checked" else None
    end = (epoch + 220) * 1000
    expected = DONE | {"state": state}
    if state == "checked":
        require(pick is not None and (pick == choice or name == "rescue"))
        (event,) = rec["result"]["alerts"]
        checked = number(event["checked"], rows[-1]["time"], rec["finished"])
        expires = min(checked + 30000, end - 1000)
        expected["alerts"] = [
            {
                "number": 1,
                "sku": "LEAD-" + "ABC"[pick - 10],
                "total": 100000,
                "checked": checked,
                "show_by": end - 7000,
                "expires": expires,
                "hide_by": min(expires - 150, checked + 9000),
            }
        ]
    same(rec["result"], expected)
    return frames(rec, pick, end)


# Exact first-run traces. A historical kit can never authorize new measurements.
PREVIEW = "62789080b4a9a6be28caba513f1a9e2d9a62ec96b13b353dae5af552004b3033"
ORIGINALS = {
    "off": "300b47e9c530173a5352b2418ab9fa20a6355bd05ea7e5f166c24fdc157dc478",
    "select": "8190e42958091c882ea7fbb37a962f7970edf30ecc3df823af5e1a3d213e2bb2",
}


def verify(data, *, fresh=False):
    require(tuple(data) == ("off", "packing", "select"))
    hashes = {
        key: hashlib.sha256(kit.package()).hexdigest()
        for key, kit in trial.APPS.items()
    }
    ids = set()
    output = {}
    for mode, study in data.items():
        require(set(study) == {"kit", "epoch", "edits", "calibration", "cases"})
        archived = (
            not fresh and mode in ORIGINALS and study["kit"].get("packing") == PREVIEW
        )
        if archived:
            require(
                hashlib.sha256(
                    (trial.FILE.parent / "measured" / "packing-wire.zip").read_bytes()
                ).hexdigest()
                == PREVIEW
            )
            same(study["kit"], hashes | {"packing": PREVIEW})
        else:
            same(study["kit"], hashes)
        calibration = study["calibration"]
        require(
            set(calibration) == {"A", "B", "C", "wrong", "blank"}
            and len(set(calibration.values())) == 5
        )
        require(all(re.fullmatch("[0-9a-f]{64}", x) for x in calibration.values()))
        epoch = number(study["epoch"], 1)
        for entry, item in zip(study["edits"], (10, 11, 12), strict=True):
            sale(entry, item, epoch, ids)
        cases = study["cases"]
        extra = ["late", "rescue", *FAULTS] if mode == "select" else []
        has_reopening = mode != "off" and not archived
        require(list(cases) == [*FEES, *extra, *(["hidden"] if has_reopening else [])])
        clients = ["ordinary"] if mode == "off" else ["ordinary", "packing"]
        end = (epoch + 220) * 1000
        completed = (epoch + 10) * 1000
        group = {}
        for j, (name, block) in enumerate(cases.items()):
            require(
                list(block)
                == (
                    (clients if j % 2 == 0 else clients[::-1])
                    if name in FEES
                    else ["packing"]
                )
            )
            for who, rec in block.items():
                keys = {
                    "created",
                    "initial",
                    "actual",
                    "start",
                    "finished",
                    "dismissed",
                    "result",
                    "restart",
                    "traffic",
                    "shown",
                    "frames",
                }
                initial = [100000 + v for v in FEES.get(name, FEES["first"])]
                if name == "hidden":
                    keys.update(("regular", "reopened"))
                    same(
                        rec["regular"],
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
                    initial = [113500, 100000, 100000]
                if name in ("late", "rescue"):
                    keys.add("change")
                    same(rec["change"], [0, 0, 0])
                require(set(rec) == keys)
                same(rec["initial"], initial)
                actual = (
                    [100000] * 3 if name in ("late", "rescue", "hidden") else initial
                )
                same(rec["actual"], actual)
                goal = next((10 + i for i, v in enumerate(actual) if v <= 100000), None)
                number(
                    rec["created"],
                    epoch * 1000,
                    min(t["transition"]["regular_at"] for t in study["edits"]) * 1000
                    - 1001,
                )
                number(rec["start"], completed, end - 7000)
                number(rec["finished"], rec["start"], end - 7000)
                number(rec["dismissed"], rec["finished"] + 600, end - 1000)
                gap = route(mode, who, name, rec, goal, epoch, ids)
                completed = rec["start"] + rec["frames"]["ticks"][-1]
                summary = group.setdefault(
                    who if name in FEES else "extra",
                    {
                        "hits": 0,
                        "screens": 0,
                        "gap": 0,
                        "http": 0,
                        "body": 0,
                        "headers": 0,
                        "request": 0,
                    },
                )
                summary["gap"] = max(gap, summary["gap"])
                summary["hits"] += int(rec["shown"])
                summary["screens"] += 1
                summary["http"] += len(rec["traffic"])
                for metric in COST:
                    summary[metric] += sum(s[metric] for s in rec["traffic"])
        for row in group.values():
            row["http_bytes"] = sum(row[k] for k in COST)
        if archived:
            require(
                hashlib.sha256(trial.c.compact(study) + b"\n").hexdigest()
                == ORIGINALS[mode]
            )
        output[mode] = group
    for name in FEES:

        def sizes(mode, name=name):
            return [
                [s[k] for k in COST]
                for s in data[mode]["cases"][name]["ordinary"]["traffic"]
            ]

        same(sizes("off"), sizes("select"))
        require(
            all(
                x[0] > y[0] for x, y in zip(sizes("packing"), sizes("off"), strict=True)
            )
        )
        full = data["packing"]["cases"][name]["packing"]["traffic"]
        selected = data["select"]["cases"][name]["packing"]["traffic"]
        regular = data["off"]["cases"][name]["ordinary"]["traffic"]
        add = data["off"]["cases"]["free"]["ordinary"]["traffic"][3]
        for i, (all_row, one) in enumerate(zip(full, selected, strict=True)):
            if i in (2, 4):
                # Addition of a 32-hex request challenge plus no-store on the address POST.
                require(one["body"] == all_row["body"])
                require(one["request"] == all_row["request"] + (66 if i == 2 else 56))
                require(one["headers"] > all_row["headers"])
            else:
                bare = add if i == 3 else regular[i]
                require(one["body"] < all_row["body"])
                same([one[k] for k in COST], [bare[k] for k in COST])
                require(one["request"] == all_row["request"])
    return output


def read(path):
    raw = path.read_bytes()
    data = json.loads(raw)
    require(trial.c.compact(data) + b"\n" == raw)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept", action="store_true")
    accept = parser.parse_args().accept
    data = (
        {m: read(Path(str(trial.RAW).format(mode=m))) for m in trial.MODES}
        if accept
        else read(trial.FILE)
    )
    print(json.dumps(verify(data, fresh=accept), indent=2))
    if accept:
        require(trial.FILE.resolve() == trial.FILE)
        trial.FILE.write_bytes(trial.c.compact(data) + b"\n")

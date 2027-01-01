"""Replay price, fee timing, ranked picks, actual guest carts and calibrated screens independently."""

import argparse
import json

from tools.sale_times import require

from . import bouquet_check as base
from . import packing_live as lab
from .counter_check import traffic
from .evening_check import interval, same

KEYS = base.lab.KEYS
ORDER = ("html", "next", "label", "list", "twice", "refresh", "guard", "cart", "rescue")
PUBLIC = {"list", "label", "refresh", "guard"}
RECHECK = {"cart", "rescue", "guard", "refresh"}


def merchant(name, row, seen):
    epoch = row["epoch"]
    require(type(epoch) is int and epoch % 1000 == 0)
    t = epoch // 1000
    mask, opening, trigger, changed = lab.CASES[name]
    before = lab.fees(opening)
    after = lab.fees(changed or opening)
    same(interval(row["initial"], epoch - 3400, epoch - 1), before)
    require(row["initial"]["completed"] <= row["prior"]["before"])
    prior = interval(row["prior"], epoch - 3200, epoch - 1)
    edit = interval(row["edit"], epoch + 3000, epoch + 4999)
    state = {}
    for kind, items, values in (("prior", "O", prior), ("edit", "NL", edit)):
        ids = [i for i in KEYS if mask[i - 10] in items]
        for i, d in zip(ids, values, strict=True):
            info = d["transition"]
            moment = info["regular_at"]
            require(
                type(moment) is int
                and row[kind]["before"] // 1000
                <= moment
                <= row[kind]["completed"] // 1000
            )
            uid = info["id"]
            require(lab.b.n.k.UUID.fullmatch(uid) and uid not in seen)
            seen.add(uid)
            same(
                d,
                {
                    "item": i,
                    "unit": 95300 if mask[i - 10] == "L" else 97500,
                    "start": t + (-15 if kind == "prior" else 3),
                    "end": t + 19,
                    "transition": {"id": uid, "regular_at": moment},
                },
            )
            state[i] = d
    require(("switch" in row) == bool(trigger))
    if trigger:
        same(interval(row["switch"], epoch + 6000, epoch + 12999), after)
    for key, low, high, fees in (
        ("truth", row["edit"]["completed"], epoch + 5999, before),
        ("last", epoch + 13000, epoch + 18000, after),
        ("after", epoch + 20200, row["finish"], after),
    ):
        for i, check, fee in zip(KEYS, row[key], fees, strict=True):
            price = (
                state[i]["unit"] if i in state and key != "after" else base.REGULAR[i]
            )
            same(
                interval(check, low, high),
                {
                    "sku": base.SKUS[i],
                    "unit": price,
                    "fee": fee,
                    "shipping": 2500,
                    "total": price + 2500 + fee,
                },
            )
    return state, before, after, trigger


def proof(entry, record, wire):
    moment = entry["read"]
    require(type(moment) is int and wire[0] // 1000 <= moment <= wire[1] // 1000)
    same(entry, base.offer(record, moment))


def observation(rows, ids, state, fees, wire, with_next=True):
    for data, i in zip(rows, ids, strict=True):
        active = i in state
        offer = None
        if active and with_next:
            offer = data["offer"]
            proof(offer, state[i], wire)
        same(
            data,
            {
                "item": i,
                "sale": active,
                "unit": state[i]["unit"] if active else base.REGULAR[i],
                "fee": fees[i - 10] if active and fees else None,
                "offer": offer,
            },
        )


def assess(lane, row, m, ids, goal, state, old, new, trigger):
    start = row["epoch"]
    require(set(lane) <= {"begin", "tick", "display", "frames", "sent", "closed"})
    born = interval(lane["begin"], start, start + 2200)
    created = born["created"]
    require(lane["begin"]["before"] <= created <= lane["begin"]["completed"])
    same(born, {"state": "armed", "created": created, "next": start + 6000})
    tick = lane["tick"]
    out = interval(tick, start + 6000, start + 12999)
    require(
        set(out)
        == {
            "at",
            "reads",
            "traffic",
            "spent",
            "state",
            "next",
            "attempts",
            "alerts",
            "hide",
        }
    )
    require(
        tick["before"] <= out["at"] < start + 7000
        and out["next"] is None
        and out["hide"] == []
    )
    net = out["traffic"]
    read_count = 1 + int(m == "refresh")
    require(len(out["reads"]) == read_count)
    traffic(net[:read_count], out["at"], tick["completed"], [200] * read_count)
    for j, rows in enumerate(out["reads"]):
        fee = new if j and trigger == "read" else old
        wire = net[j][:2]
        if j == 0 and trigger == "read":
            wire[1] = row["switch"]["before"]
        observation(rows, ids, state, fee if m in PUBLIC else None, wire, m != "html")
    if trigger:
        i = 0 if trigger == "read" else read_count + 2
        require(
            net[i][0]
            <= row["switch"]["before"]
            < row["switch"]["completed"]
            <= net[i][1]
        )

    def prospects(fees):
        return [
            i
            for i in ids
            if i in state
            and (
                m == "html"
                or state[i]["transition"]["regular_at"] * 1000 > created + 1000
            )
            and state[i]["unit"] + 2500 + (fees[i - 10] if fees else 0) <= 100000
        ]

    latest = new if trigger == "read" else old
    fees = latest if m == "refresh" else old if m in PUBLIC else None
    choices = prospects(fees)
    status = "empty"
    selected = None
    attempts = []
    pos = read_count
    for turn in range(1 + int(m in {"twice", "rescue"})):
        if not choices:
            break
        attempt = out["attempts"][turn]
        require(
            set(attempt)
            == {"item", "before", "after", "proof", "values", "checked", "state"}
        )
        updated = latest if turn == 0 else new
        if m in {"cart", "rescue"}:
            observation(attempt["before"], ids, state, updated, net[pos + 1])
            choices = prospects(updated)
        else:
            require(attempt["before"] is None)
        chosen = choices.pop(0) if choices else None
        attempts.append(chosen)
        require(attempt["item"] == chosen)
        codes = [200, 200]
        if not chosen:
            require(attempt["values"] is None and attempt["proof"] is None)
            status = "empty"
        else:
            codes.append(201)
            unit = state[chosen]["unit"]
            amount = updated[chosen - 10]
            total = unit + 2500 + amount
            same(attempt["values"], [unit, 2500, amount, total])
            if total > 100000:
                status = "above"
            else:
                codes.append(200)
                require(amount == new[chosen - 10])
                status = (
                    "existing"
                    if state[chosen]["transition"]["regular_at"] * 1000
                    <= created + 1000
                    else "checked"
                )
                if m in RECHECK and prospects(new)[:1] != [chosen]:
                    status = "reranked"
            wire = net[pos + len(codes) - 1][:2]
            if not turn and trigger == "add" and len(codes) == 3:
                wire[1] = row["switch"]["before"]
            proof(attempt["proof"], state[chosen], wire)
        if m in RECHECK and status in ("checked", "reranked"):
            observation(attempt["after"], ids, state, new, net[pos + 3])
        else:
            require(attempt["after"] is None)
        require(attempt["state"] == status and attempt["checked"] <= tick["completed"])
        earliest = out["attempts"][turn - 1]["checked"] if turn else net[pos - 1][1]
        traffic(net[pos : pos + len(codes)], earliest, attempt["checked"], codes)
        pos += len(codes)
        if status == "checked":
            selected = chosen
            break
        if m == "rescue":
            if status != "reranked":
                break
            choices = prospects(new)
            require(choices and ids.index(choices[0]) < ids.index(chosen))
    require(
        out["state"] == status
        and len(attempts) == len(out["attempts"]) == out["spent"]
        and pos == len(net)
    )
    alert = None
    if selected:
        checked = out["alerts"][0]["checked"]
        require(
            out["attempts"][-1]["checked"] <= checked <= tick["completed"]
            and checked <= start + 12000
        )
        alert = {
            "number": 1,
            "sku": base.SKUS[selected],
            "total": 100000,
            "checked": checked,
            "show_by": start + 12000,
            "hide_by": min(start + 17850, checked + 9000),
            "expires": start + 18000,
        }
    same(out["alerts"], [alert] if alert else [])
    snap = base.screen(lane, row, selected, alert)
    confirmed = bool(
        selected
        and snap["duration"] >= 3000
        and snap["unknown"] == 0
        and snap["first"] <= 12000
    )
    return snap | {
        "selected": selected,
        "confirmed": confirmed,
        "best": confirmed and goal == selected,
        "lower": bool(selected and selected != goal),
        "attempted": attempts,
        "state": status,
        "public": read_count,
        "private": pos - read_count,
        "body": net[0][3],
        "bytes": sum(x[3] for x in net),
    }


CONTROL = "48703a8cc71c871edc7d05abd5ea098cfb1c7c57f5d1923f69f8cdcb2cc32984"
TRACE = "74221708dcfede9e5b5b4199db894fb544966359e8c194c018d426bba09bf534"


def verify(data):
    base.check_types(data)
    require(set(data) == {"kit", "cases", "calibration"})
    archived = data["kit"] == CONTROL
    if archived:
        source = lab.REPORT.parent / "measured" / "packing-control.zip"
        require(lab.lab.digest(source.read_bytes()) == CONTROL)
    else:
        require(data["kit"] == lab.lab.digest(lab.kit.package()))
    require(
        tuple(data["cases"]) == tuple(lab.CASES)
        and len(data["calibration"]) == len(ORDER)
    )
    for table in data["calibration"]:
        require(
            set(table) == {"blank", "A", "B", "C", "wrong"}
            and len(set(table.values())) == 5
        )
        require(
            all(
                len(value) == 64 and bytes.fromhex(value).hex() == value
                for value in table.values()
            )
        )
    seen = set()
    finish = 0
    report = {}
    for index, (name, row) in enumerate(data["cases"].items()):
        require(
            set(row)
            <= {
                "epoch",
                "prior",
                "edit",
                "truth",
                "last",
                "finish",
                "after",
                "initial",
                "switch",
                "lanes",
            }
        )
        require(row["initial"]["before"] > finish)
        finish = row["finish"]
        shift = index % len(ORDER)
        require(tuple(row["lanes"]) == ORDER[shift:] + ORDER[:shift])
        ids = KEYS[::-1] if name == "reverse" else KEYS
        state, old, new, trigger = merchant(name, row, seen)
        goal = next(
            (
                i
                for i in ids
                if i in state
                and state[i]["transition"]["regular_at"] * 1000 > row["epoch"] + 2000
                and row["last"][i - 10]["result"]["total"] <= 100000
            ),
            None,
        )
        methods = {
            m: assess(row["lanes"][m], row, m, ids, goal, state, old, new, trigger)
            for m in ORDER
        }
        require(len({a["body"] for a in methods.values()}) == 1)
        report[name] = {
            "goal": goal,
            "methods": methods,
            "prior": old,
            "current": new,
            "trigger": trigger,
        }
    if archived:
        require(lab.lab.digest(lab.c.compact(data) + b"\n") == TRACE)
    return report


def summary(report):
    out = {}
    for m in ORDER:
        rows = [case["methods"][m] for case in report.values()]
        out[m] = {
            k: sum(row[k] for row in rows)
            for k in ("best", "lower", "public", "private", "bytes", "unknown")
        }
        out[m].update(
            carts=sum(len(row["attempted"]) for row in rows),
            gap=max(row["gap"] for row in rows),
        )
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    accept = cli.parse_args().accept
    raw = (lab.RAW if accept else lab.REPORT).read_bytes()
    data = json.loads(raw)
    require(raw == lab.c.compact(data) + b"\n")
    if accept:
        require(data["kit"] == lab.lab.digest(lab.kit.package()))
    result = verify(data)
    for mode, score in summary(result).items():
        print(mode, score)
    if accept:
        require(lab.REPORT.resolve() == lab.REPORT)
        lab.REPORT.write_bytes(raw)

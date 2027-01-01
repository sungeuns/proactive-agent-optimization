"""Validate each optional seller event against independent Store API and GUI evidence."""

import argparse
import json

from tools.sale_times import require

from . import bell_live as t
from . import counter_check as prior


def seller(data, long):
    epoch = data["origin"]
    previous = 0
    delays = []
    for i, (sec, fee, stage, event) in enumerate(
        zip(t.STEPS[long], t.FEES, data["changes"], data["public"], strict=True)
    ):
        a, b, c = (stage[k] for k in ("began", "applied", "confirmed"))
        require(previous < a <= b <= c)
        if i:
            require(0 <= a - epoch - sec * 1000 < 500)
        else:
            require(c < epoch - 7000)
        total = 100000 + fee
        require(
            stage["actual"]
            == {
                "unit": 97500,
                "sku": "LEAD-B",
                "shipping": 2500,
                "fee": fee,
                "total": total,
            }
        )
        s = event["sample"]
        q = s["quote"]
        require(s["result"] == "sampled" and s["spent"] == i + 1)
        require(
            c
            <= q["began"]
            <= q["ready"]
            <= s["saved"]
            <= event["release"]
            < q["expires"]
        )
        require(q["expires"] == s["expires"] == q["began"] + 75000)
        require(q["values"] == [97500, 2500, fee, total])
        prior.traffic(s["traffic"], q["began"], q["ready"], [200, 200, 201])
        notice = {
            "origin": t.c.LAB,
            "product": [11, "LEAD-B"],
            "ready": q["ready"],
            "expires": q["expires"],
        }
        require(
            event["notice"] == notice and event["total"] == notice | {"total": total}
        )
        if i:
            delays.append(event["release"] - c)
        else:
            require(event["release"] < epoch)
        previous = event["release"]
    return {
        "carts": len(data["public"]),
        "requests": 3 * len(data["public"]),
        "publication": delays,
    }


def plan(data, arm):
    epoch = data["origin"]
    if arm.startswith("page"):
        return [(epoch + t0 * 1000, "page", None) for t0 in range(0, 121, t.TIMED[arm])]
    expected = [(epoch, "visit", 0)]
    if arm in t.TIMED or arm in t.BACKUP:
        step = t.TIMED.get(arm) or t.BACKUP[arm]
        op = "visit" if arm in t.TIMED else "recover"
        expected.extend((epoch + x * 1000, op, None) for x in range(step, 121, step))
    if arm not in t.TIMED:
        for i, row in enumerate(data["public"]):
            if not i or (arm in t.GAPS and i == 3):
                continue
            due = row["release"] + (12000 if arm == "late" else 0)
            if due < epoch + t.LIMIT:
                expected.append((due, "hear", i))
    if arm == "echo":
        for sec in (30, 60, 90, 120):
            due = epoch + sec * 1000
            expected.append(
                (
                    due,
                    "hear",
                    max(
                        i
                        for i, event in enumerate(data["public"])
                        if event["release"] <= due
                    ),
                )
            )
    return sorted(expected)


def agent(data, arm, *, schedule=None):
    epoch = data["origin"]
    budget = t.policy(arm, epoch)["budget"]
    page = arm.startswith("page")
    require(
        data["starts"][arm] == {"active": True, "limit": 2}
        and data["stops"][arm] == {"stopped": True}
    )
    lane = data["lanes"][arm]
    if schedule is None:
        schedule = plan(data, arm)
    ticks = lane["ticks"]
    require(lane["status"] == 0 and 0 < len(ticks) <= len(schedule))
    if not page:
        require(len(ticks) == len(schedule))
    views = [r for r in data["pages"] if r["arm"] == arm]
    side = None
    last = used = gets = 0
    sent = []
    finished = False
    seen = 0
    for idx, entry in enumerate(ticks):
        due, action, i = schedule[idx]
        r = entry["reply"]
        start, end = r["at"], r["finished"]
        require(
            not finished
            and 0 <= start - due < 2000
            and last < start <= end <= entry["received"]
        )
        if not page:
            require((entry["action"], entry["stage"], entry["due"]) == (action, i, due))
            require(due <= entry["start"] <= start)
        if arm == "echo":
            require(
                entry["message"]
                == (data["public"][i]["total"] if action == "hear" else None)
            )
        if used >= budget or len(sent) >= 2:
            require(
                r["state"] == "done"
                and not r["alerts"]
                and not r.get("traffic")
                and "sent" not in entry
            )
            finished = page
            continue
        net = r["traffic"]
        need = True
        expiry = start + 30000
        if page:
            view = views[gets]
            gets += 1
            code, size, kind, value, fp = view["read"]
            require(
                kind == "line"
                and len(fp) == 64
                and [code, size, kind] == [r["digest"], net[0][3], r["source"]]
            )
            require(net[0][0] <= view["start"] <= view["end"] <= net[0][1])
            (q,) = [
                e["sample"]["quote"]
                for e in data["public"]
                if prior.block(e["sample"]["quote"], "div") == view["block"]
            ]
            require(
                q["values"][-1] == value
                and q["ready"] <= view["end"]
                and q["expires"] > view["start"]
            )
            valid = [
                e["sample"]["quote"]
                for e in data["public"]
                if e["sample"]["saved"] <= view["start"]
            ]
            require(q["ready"] >= valid[-1]["ready"])
            need = side is None or (value <= 100000) != side
        elif action == "hear":
            event = data["public"][i]
            msg = event["notice" if arm in ("notice", "extra") else "total"]
            require(msg["ready"] <= start < msg["expires"])
            if msg["ready"] <= seen:
                require(
                    r["state"] == "old"
                    and not net
                    and not r["alerts"]
                    and r["spent"] == used
                    and "sent" not in entry
                )
                continue
            seen = msg["ready"]
            expiry = min(expiry, msg["expires"])
            need = "total" not in msg or (msg["total"] <= 100000) != side
        elif action == "recover":
            need = side is True
        prior.traffic(
            net, start, end, ([200] if page else []) + ([200, 200, 201] if need else [])
        )
        notify = False
        if need:
            stage = prior.stage(data, net[-3][0], end)
            fee = t.FEES[stage]
            require(
                r["values"] == [97500, 2500, fee, 100000 + fee]
                and r["state"] == "checked"
            )
            require(not last or start - last >= (t.TIMED[arm] if page else 2) * 1000)
            last = start
            used += 1
            notify = side is False and fee == 0
            side = fee == 0
        else:
            require(r["state"] == "skip" and "values" not in r)
        require(r["spent"] == used and len(r["alerts"]) == int(notify))
        if notify:
            (a,) = r["alerts"]
            require(
                [a["id"], a["sku"], a["total"]] == t.lab.PRODUCT
                and a["number"] == len(sent) + 1
            )
            require(
                net[-1][1]
                <= a["checked"]
                <= end
                <= entry["received"]
                <= entry["sent"]
                <= entry["accepted"]
                < a["expires"]
                <= net[-1][1] + 30000
            )
            if not page:
                require(a["expires"] == expiry)
            sent.append([entry["sent"], a["expires"]])
        else:
            require("sent" not in entry and "accepted" not in entry)
    require((finished or len(ticks) == len(schedule)) and gets == len(views))
    return {
        "pages": gets,
        "carts": used,
        "requests": gets + 3 * used,
        "events": sum(a == "hear" for _, a, _ in schedule),
    }, sent


def verify(data, long=False):
    require(data["kits"] == t.versions() and data["orders"] == 0)
    require(all(tuple(data[k]) == t.arms(long) for k in ("lanes", "starts", "stops")))
    require(all(v["arm"] in ("page7", "page30") for v in data["pages"]))
    require(len(data["screens"]) == len(data["calibration"]) == len(t.arms(long)))
    summary = seller(data, long)
    windows = data | {"changes": data["changes"][1:]}
    rows = {}
    for i, a in enumerate(t.arms(long)):
        row, sent = agent(data, a)
        rows[a] = row | prior.display(windows, i, sent)
    return {"seller": summary, "agents": rows}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    choice = cli.add_mutually_exclusive_group()
    for n, label in enumerate(("long", "early", "repeat"), 1):
        choice.add_argument(
            "--" + label, action="store_const", dest="long", const=n, default=0
        )
    cli.add_argument("--accept", action="store_true")
    args = cli.parse_args()
    raw = t.path(args.long, args.accept).read_bytes()
    stats = verify(json.loads(raw), args.long)
    if args.accept:
        t.path(args.long).write_bytes(raw)
    print(stats["seller"])
    for arm, score in stats["agents"].items():
        print(arm, score)

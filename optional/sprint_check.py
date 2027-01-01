"""Recompute the paired request, confirmation and display scores from each isolated trace."""

import argparse
import itertools
import json
import re

from tools import sprint
from tools.sale_times import require

from . import bell_check as bell
from . import counter_check as carts
from . import sprint_live as t


def grade_screen(data, index, sent):
    # Grade first arrival and the last visible frame separately, including after close.
    template = data["calibration"][index]
    require(
        set(template) == {"blank", "exact", "wrong"}
        and len(set(template.values())) == 3
    )
    require(all(re.fullmatch("[0-9a-f]{64}", v) for v in template.values()))
    trace = carts.decode(data["screens"][index])
    gaps = [b[0] - a[0] for a, b in itertools.pairwise(trace)]
    require(
        trace[0][0] < 0
        and trace[-1][0] > t.b.LIMIT - 500
        and 0 < min(gaps) <= max(gaps) <= 100
    )
    require(trace[-1][1] == "blank")
    epoch = data["origin"]
    bounds = [
        (
            data["changes"][j]["confirmed"] - epoch,
            data["changes"][j + 1]["began"] - epoch,
        )
        for j in (2, 4)
    ]
    require(all(v == "blank" for ts, v in trace if ts < bounds[0][0]))
    displays = []
    over = []
    unknown = []
    expired = []
    for j, (left, right) in enumerate(bounds):
        end = bounds[1][0] if not j else trace[-1][0] + 1
        frames = [r for r in trace if left - 125 <= r[0] < end]
        scored = carts.grade(samples=frames, start=left, end=right, max_gap=100)
        require(set(scored["flags"]) <= {"visible_at_or_after_end", "unknown_pixels"})
        unknown.append(scored["counts"]["unknown"])
        if scored["outcome"] == "miss":
            displays.append(None)
            over.append(0)
            expired.append(0)
            continue
        require(scored["outcome"] == "hit")
        (episode,) = scored["brackets"]
        first = episode["by"]
        require(
            any(
                left + epoch <= start <= first + epoch < deadline
                for start, deadline in sent
            )
        )
        displays.append([first - left, right - first] if scored["coverage"] else "?")
        over.append(max(0, episode["last"] - right))
        applied = data["changes"][(3, 5)[j]]["applied"] - epoch
        expired.append(max(0, episode["last"] - applied))
    require(len(sent) == sum(d is not None for d in displays))
    return {
        "display": displays,
        "hits": sum(isinstance(d, list) for d in displays),
        "tail_ms": over,
        "after_applied_ms": expired,
        "unknown_frames": unknown,
        "max_gap": max(gaps),
    }


def device(data, group, person):
    epoch = data["origin"]
    arm = group + "_" + person
    cap = t.PEOPLE[person]
    reuse = group.startswith("reuse")
    delay = 5000 if group.endswith("5") else 0
    lane = data["lanes"][arm]
    require(len(lane) == 5 and data["status"][arm] == 0)
    spent = last = traffic = size = 0
    checks = []
    sent = []
    side = None
    for i, entry in enumerate(lane):
        event = data["public"][i]
        due = event["release"] + delay if i else epoch
        start, end = entry["start"], entry["received"]
        r = entry["reply"]
        a, z = r["at"], r["finished"]
        require(
            entry["stage"] == i
            and due <= start <= a <= z <= end < event["total"]["expires"]
        )
        require(start - due < 500 and carts.stage(data, start, end) == i)
        require(end < epoch + sprint.SPAN + 2000)
        target = event["total"]["total"]
        low = target <= cap
        needed = low != side
        require(r["state"] == ("checked" if needed else "skip"))
        if needed:
            require(a >= last + 2000 and spent < 4)
            last = a
            spent += 1
            statuses = [200] if reuse and i else [200, 200, 201]
            carts.traffic(r["traffic"], a, z, statuses)
            traffic += len(statuses)
            size += sum(x[-1] for x in r["traffic"])
            require(r["values"] == event["sample"]["quote"]["values"])
            if i:
                checks.append(end - start)
        else:
            require(r["traffic"] == [] and "values" not in r)
        require(r["spent"] == spent)
        if low and side is False:
            (alert,) = r["alerts"]
            require([alert["id"], alert["sku"], alert["total"]] == t.lab.PRODUCT)
            require(alert["number"] == len(sent) + 1 <= 2)
            require(
                r["traffic"][-1][1]
                <= alert["checked"]
                <= z
                <= end
                <= entry["sent"]
                <= entry["accepted"]
                < alert["expires"]
            )
            require(alert["expires"] == min(a + 30000, event["total"]["expires"]))
            sent.append([entry["sent"], alert["expires"]])
        else:
            require(not r["alerts"] and "sent" not in entry and "accepted" not in entry)
        side = low
    screen = grade_screen(data, t.ARMS.index(arm), sent)
    return {
        "requests": traffic,
        "checked": spent,
        "bytes": size,
        "check_ms": checks,
    } | screen


def verify(data, long=False):
    require(data["kits"] == t.versions() and data["orders"] == 0)
    require(tuple(data["lanes"]) == t.ARMS and sorted(data["status"]) == sorted(t.ARMS))
    require(len(data["screens"]) == len(data["calibration"]) == len(t.ARMS))
    require(data["policies"] == {arm: t.policy(arm, data["origin"]) for arm in t.ARMS})
    seller = bell.seller(data, 1 if long else 2)
    groups = {}
    for g in t.GROUPS:
        people = {k: device(data, g, k) for k in t.PEOPLE}
        require(people["three"]["hits"] == 0)
        screens = [
            d for p in people.values() for d in p["display"] if isinstance(d, list)
        ]
        group = {
            field: sum(p[field] for p in people.values())
            for field in ("requests", "checked", "hits", "bytes")
        }
        group["three"] = sum(d[1] >= 3000 for d in screens)
        group["five"] = sum(d[1] >= 5000 for d in screens)
        group["past_end"] = sum(i > 0 for p in people.values() for i in p["tail_ms"])
        group["after_applied"] = sum(
            i > 0 for p in people.values() for i in p["after_applied_ms"]
        )
        group["members"] = people
        groups[g] = group
    return {"seller": seller, "groups": groups}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--long", action="store_true")
    cli.add_argument("--accept", action="store_true")
    args = cli.parse_args()
    raw = t.path(args.long, args.accept).read_bytes()
    verdict = verify(json.loads(raw), args.long)
    if args.accept:
        t.path(args.long).write_bytes(raw)
    for g, r in verdict["groups"].items():
        print(
            g,
            {k: v for k, v in r.items() if k != "members"},
            [v["display"] for v in r["members"].values()],
        )

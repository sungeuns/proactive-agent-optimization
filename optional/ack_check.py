"""Reconstruct the failed handoffs and independently verify cart and screen evidence."""

import argparse
import json
import re

from tools.sale_times import require

from . import ack_live as t
from . import bell_check as prior
from . import counter_check as carts


def cost(value):
    return len(t.c.compact(value)) + 1


def wire(data, arm):
    one = arm.startswith("once")
    direct = arm in t.DIRECT
    lane = data["lanes"][arm]
    schedule = [(data["origin"], "visit", 0)]
    lines = iter(lane["wire"])
    tags = set()
    length = replies = reply_bytes = 0
    for i, public in enumerate(data["public"][1:], 1):
        first = public["release"]
        event = public["notice" if arm == "notice" else "total"]
        if i in (2, 3):
            missing = {
                "once_loss": 1,
                "blind_loss": 1,
                "notice": 1,
                "retry": 1,
                "two": 2,
            }.get(arm, 0)
        else:
            missing = 0
        if arm == "outage" and i == 3:
            missing = 3
        retry_reply = arm == "reply" and i == 2
        expected = 1 if one else 3 if direct else min(3, missing + 1 + int(retry_reply))
        tag = None
        for n in range(expected):
            e = next(lines, None)
            require(e and e["stage"] == i)
            pkt, sent = e["packet"], e["sent"]
            require(0 <= sent - first < 2000 and sent < event["expires"])
            first = sent + 2000
            if direct:
                require(pkt == event)
            else:
                if not n:
                    tag = pkt["tag"]
                    require(re.fullmatch("[0-9a-f]{32}", tag) and tag not in tags)
                    tags.add(tag)
                require(pkt == {"tag": tag, "event": event})
            length += cost(pkt)
            keys = {"stage", "sent", "packet"}
            if n >= missing:
                last = sent
                if not direct:
                    require(
                        sent <= e["stored"] < event["expires"]
                        and e["receipt"] == {"stored": tag}
                    )
                    keys.update(["stored", "receipt"])
                    last = e["stored"]
                    replies += 1
                    reply_bytes += cost(e["receipt"])
                    if not (retry_reply and not n):
                        keys.add("settled")
                        require(last <= e["settled"] < event["expires"])
                        last = e["settled"]
                if arm != "stalled" or i != 3:
                    delay = 3000 if arm == "resume" and i == 3 else 0
                    require(0 <= e["pull"] - last - delay < 500)
                    keys.add("pull")
                    schedule.append((e["pull"], "hear", i))
            require(keys == set(e))
    require(next(lines, None) is None)
    for (_, _, i), tick in zip(schedule, lane["ticks"], strict=True):
        require(
            tick["message"]
            == (
                data["public"][i]["notice" if arm == "notice" else "total"]
                if i
                else None
            )
        )
        if tick["reply"]["traffic"]:
            require(
                carts.stage(data, tick["reply"]["at"], tick["reply"]["finished"]) == i
            )
    return schedule, {
        "sent": len(lane["wire"]),
        "replies": replies,
        "bytes": length + reply_bytes,
        "reply_bytes": reply_bytes,
    }


def verify(data, long):
    require(
        data["kits"] == t.versions() and data["orders"] == 0 and data["pages"] == []
    )
    require(all(tuple(data[k]) == t.ARMS for k in ("lanes", "starts", "stops")))
    require(len(data["calibration"]) == len(data["screens"]) == len(t.ARMS))
    require(
        data["settings"]
        == {
            "origin": t.c.LAB,
            "product": [11, "LEAD-B"],
            "interval": 2,
            "attempts": 3,
            "until": data["origin"] // 1000 + 300,
        }
    )
    seller = prior.seller(data, 1 if long else 2)
    agents = {}
    for j, arm in enumerate(t.ARMS):
        schedule, traffic = wire(data, arm)
        row, sent = prior.agent(data, arm, schedule=schedule)
        screen = carts.display(data | {"changes": data["changes"][1:]}, j, sent)
        agents[arm] = traffic | row | screen
    return {"seller": seller, "agents": agents}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--long", action="store_true")
    cli.add_argument("--accept", action="store_true")
    args = cli.parse_args()
    raw = t.path(args.long, args.accept).read_bytes()
    stats = verify(json.loads(raw), args.long)
    if args.accept:
        t.path(args.long).write_bytes(raw)
    print(stats["seller"])
    for arm, score in stats["agents"].items():
        print(arm, score)

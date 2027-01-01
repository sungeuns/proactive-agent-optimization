"""Verify that all branches use the same public page revision and independent carts."""

import argparse
import json
import re

from tools.sale_times import require

from . import bell_check as prior
from . import counter_check as carts
from . import stream_live as t


def check_public(data, long):
    seller = prior.seller(data, 1 if long else 2)
    for e, p in zip(data["public"], data["pages"], strict=True):
        q = e["sample"]["quote"]
        require(q["ready"] <= p["at"] <= e["release"])
        require(p["block"] == carts.block(q, "div"))
        plain, hint = p["native"], p["line"]
        require(plain[2:4] == ["text", None] and hint[2:4] == ["line", q["values"][-1]])
        require(10000 < plain[1] and hint[1] == plain[1] + len(p["block"].encode()))
        for j in (0, 4):
            require(
                plain[j] != hint[j]
                and all(re.fullmatch("[0-9a-f]{64}", v[j]) for v in (plain, hint))
            )
    return seller


def wire(data, group):
    tags = set()
    size = pages = 0
    edges = [data["origin"]]
    for i, (e, row) in enumerate(
        zip(data["public"][1:], data["wire"][group], strict=True), 1
    ):
        packet = row["packet"]
        tag = packet["tag"]
        require(re.fullmatch("[a-f0-9]{32}", tag) and tag not in tags)
        tags.add(tag)
        html = group in ("native", "line")
        msg = e["notice" if html else "total"]
        require(packet == {"tag": tag, "event": msg})
        require(row["receipt"] == {"stored": tag})
        require(
            e["release"]
            <= row["sent"]
            <= row["stored"]
            <= row["settled"]
            < min(msg["expires"], e["release"] + 3000)
        )
        edges.append(row["settled"])
        size += len(t.c.compact(packet)) + len(t.c.compact(row["receipt"])) + 2
        if html:
            pages += data["pages"][i][group][1]
    return edges, {
        "sent": len(tags),
        "replies": len(tags),
        "body": size,
        "pages": pages,
    }


def device(data, index, group, name, edges):
    cap = t.PEOPLE[name]
    arm = group + "_" + name
    calls = spent = last = 0
    sent = []
    side = None
    require(
        data["starts"][group][name] == {"active": True, "limit": 2}
        and data["stops"][group][name] == {"stopped": True}
    )
    for i, (entry, due, e) in enumerate(
        zip(data["lanes"][arm], edges, data["public"], strict=True)
    ):
        start, end = entry["start"], entry["received"]
        r = entry["reply"]
        require(entry["stage"] == i and r["member"] == name)
        require(due <= start <= r["finished"] <= end < e["total"]["expires"])
        require(start - due < 500 and carts.stage(data, start, end) == i)
        if i:
            peers = [data["lanes"][group + "_" + k][i] for k in t.PEOPLE]
            require(all(x["start"] == start and x["received"] == end for x in peers))
        done = spent >= 4 or len(sent) == 2
        same = (
            side is not None
            and group != "native"
            and (e["total"]["total"] <= cap) == side
        )
        expected = (
            "done"
            if done
            else ("skip" if group == "broadcast" else "same")
            if same
            else "checked"
        )
        require(r["state"] == expected)
        called = i == 0 or group == "broadcast" or expected == "checked"
        require(("at" in r) == called)
        calls += int(called and i > 0)
        if called:
            require(start <= r["at"] <= r["finished"])
        hit = False
        if expected == "checked":
            require(r["at"] - last >= 2000)
            last = r["at"]
            carts.traffic(r["traffic"], last, r["finished"], [200, 200, 201])
            require(r["values"] == e["sample"]["quote"]["values"])
            spent += 1
            below = r["values"][-1] <= cap
            hit = below and side is False
            side = below
        else:
            require(not r.get("traffic") and "values" not in r)
        if called:
            require(r["spent"] == spent)
        require(len(r["alerts"]) == int(hit))
        if hit:
            (alert,) = r["alerts"]
            require(
                [alert["id"], alert["sku"], alert["total"]] == t.lab.PRODUCT
                and alert["number"] == len(sent) + 1
            )
            require(
                r["traffic"][-1][1]
                <= alert["checked"]
                <= r["finished"]
                <= end
                <= entry["sent"]
                <= entry["accepted"]
                < alert["expires"]
            )
            require(alert["expires"] == min(last + 30000, e["total"]["expires"]))
            sent.append([entry["sent"], alert["expires"]])
        else:
            require("sent" not in entry and "accepted" not in entry)
    frames = carts.display(data | {"changes": data["changes"][1:]}, index, sent)
    return {"calls": calls, "carts": spent, "requests": spent * 3} | frames


def verify(data, long=False):
    require(data["kits"] == t.versions() and data["orders"] == 0)
    require(all(tuple(data[k]) == t.GROUPS for k in ("starts", "stops", "wire")))
    require(
        tuple(data["lanes"]) == t.ARMS
        and len(data["screens"]) == len(data["calibration"]) == len(t.ARMS)
    )
    p = t.b.policy("amount", data["origin"])
    require(
        data["config"]
        == {"origin": p["origin"], "product": p["item"][:2], "until": p["until"]}
    )
    require(
        data["policies"]
        == {k: p | {"item": [*p["item"][:2], cap]} for k, cap in t.PEOPLE.items()}
    )
    seller = check_public(data, long)
    groups = {}
    for g in t.GROUPS:
        edges, row = wire(data, g)
        agents = {
            k: device(data, t.ARMS.index(g + "_" + k), g, k, edges) for k in t.PEOPLE
        }
        require(agents["three"]["hits"] == 0)
        groups[g] = (
            row
            | {
                field: sum(m[field] for m in agents.values())
                for field in ("calls", "carts", "requests", "hits")
            }
            | {
                "five": sum(
                    isinstance(x, list) and x[1] >= 5000
                    for m in agents.values()
                    for x in m["display"]
                ),
                "members": agents,
            }
        )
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

"""Measure actually resuming the same watch only on an empty first poll."""

import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import lantern_channel_resume as res
from .lantern_channel_run import Subscription, lab, millis, require, run, s, sha

PLAN = "research/lantern-channel-retry-plan.ko.md"


def sources():
    return res.sources() | {
        p: sha(p) for p in (PLAN, "optional/lantern_channel_retry.py")
    }


def trial(ask, client, screens, blank, case, db, delay):
    ask("versions", clearNotice=client.pid)
    registered = millis()
    items, reg = s.fetch(client, s.path([client.pid]))
    (item,) = items
    require(item["short_description"] == "" and item["sku"] == lab.SKU, "Reset")
    addr = lab.h.lab.address("KR")
    watch = Subscription(
        "local",
        client.pid,
        lab.SKU,
        "KR",
        addr["state"],
        addr["postcode"],
        lab.TARGET,
        registered,
        registered + 30000,
    )
    with closing(sqlite3.connect(db)) as con:
        res.host.enroll(con, watch, item["permalink"], reg["start"])

    def issue():
        res.wait(reg["start"] + delay)
        offer = s.publish(ask, client, case, life=3)
        truth = lab.quote(
            client,
            offer["code"],
            {"zone": "KR", "start": registered, "until": watch.until},
            offer["end"],
        )
        require(truth["total"] == lab.TARGET, "Reference")
        return offer, truth

    if not delay:
        offer, truth = issue()
    res.wait(reg["start"] + 1000)
    wakes = [res.wake(db, watch, client)]
    if delay == 1100:
        offer, truth = issue()
    if wakes[0]["state"] in ("empty", "unchanged"):
        res.wait(reg["start"] + 2000)
        wakes.append(res.wake(db, watch, client))
    result = wakes[-1]
    trace = res.panel(result, screens["agent"], blank["agent"])
    if delay == 2100:
        offer, truth = issue()
    time.sleep(0.09)
    require(screens["agent"].snapshot() == blank["agent"], "Clear")
    if trace:
        gold = run.calibrate(screens, blank, offer["code"])["agent"]
        result["first"], result["ms"] = run.longest(trace, gold, offer["end"] * 1000)
        result["different"] = any(v not in (gold, blank["agent"]) for _, v in trace)
    return {
        "case": case["id"],
        "delay": delay,
        "registration": reg,
        "item": item,
        "seller": offer,
        "truth": truth,
        "wakes": wakes,
    }


def events(group):
    require(group in ("retry-a", "retry-b"), "Group")
    data = res.exp.events("short-" + group[-1])[::-1]
    return [(case, 1100 if int(case["id"][1:]) % 2 else 0) for case, _ in data] + (
        [(data[0][0], 2100)] if group == "retry-a" else []
    )


def measure(group):
    hashes = sources()
    rows = []
    with (
        patch.object(run, "MODES", ("agent",)),
        patch.object(s, "router", res.router),
        s.shop() as (ask, versions, client, _),
        run.desktops() as displays,
    ):
        for case, delay in events(group):
            with TemporaryDirectory() as root:
                row = trial(
                    ask, client, *displays, case, Path(root) / "watch.db", delay
                )
            print(
                group,
                row["case"],
                [v["state"] for v in row["wakes"]],
                row["wakes"][-1]["ms"],
                flush=True,
            )
            rows.append(row)
        require(hashes == sources(), "Source drift")
        return {
            "group": group,
            "versions": versions,
            "rows": rows,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "sources": hashes,
        }


if __name__ == "__main__":
    for group in sys.argv[1:]:
        res.exp.clock.keep(measure(group))

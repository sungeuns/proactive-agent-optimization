"""Paired lookups on a burst of actual updates in private WooCommerce fixtures."""

import sys
import time
from unittest.mock import patch

from tools import lantern_bulletin as b
from tools import lantern_window as w
from tools.lantern_bulletin_agent import Subscription, fragment

from . import lantern_channel_resume as res
from . import lantern_window_shop as store
from .lantern_channel_run import lab, millis, observe, require, run, s, sha

PLAN = "research/lantern-window-plan.ko.md"
RANK = {"early": 221, "late": 221, "first": 1, "last": 442}
TAGS = (1, 99, 100, 101, 442, 0)
CASES = (5, 7, 11, 13, 15, 17)


def sources():
    return res.sources() | {
        f: sha(f)
        for f in (
            PLAN,
            "optional/lantern_window_run.py",
            "optional/lantern_window_shop.py",
            store.PHP,
            "tools/lantern_window.py",
        )
    }


def events(group):
    require(group in RANK, "Unknown burst")
    cases = lab.read(res.exp.CASES)
    return [
        (
            cases[i],
            size,
            group == "early"
            or (group == "first" and j % 2 == 0)
            or (group == "last" and j % 2 == 1),
        )
        for j, (i, size) in enumerate(zip(CASES, TAGS, strict=True))
    ]


def read_all(client, watch, item, previous, shift):
    cache = {}
    reads = []
    lanes = {}
    for mode in w.MODES[shift:] + w.MODES[:shift]:
        steps = []

        def fetch(url, steps=steps):
            if url not in cache:
                page, log = observe(client, url)
                cache[url] = (page, len(reads))
                # Keep the identity of each synthetic product. Other descriptions
                # are not inputs to this reader and can be discarded.
                rows = log.pop("rows")
                log["ids"] = [i["id"] for i in rows]
                log["target"] = next((i for i in rows if i["id"] == client.pid), None)
                reads.append(log)
            page, idx = cache[url]
            steps.append(idx)
            return page

        result = w.lookup(
            watch,
            item["permalink"],
            previous,
            mode,
            clock=millis,
            permit=lambda k, m=mode: k == m,
            fetch=fetch,
            max_pages=5 if mode in ("pages", "tagged") else 1,
        )
        require(len(steps) == result.requests, "Budget mismatch")
        now = millis()
        choice = (
            b.candidate(
                fragment(result.html), watch.sku, now=now // 1000, permitted=True
            )
            if result.html
            else None
        )
        lanes[mode] = {
            "reads": steps,
            "state": result.state,
            "at": now,
            "choice": choice,
            "send": None,
        }
    return reads, lanes


def display(screens, blank, lanes, client, grant):
    require(
        all(panel.snapshot() == blank[k] for k, panel in screens.items()), "Stale panel"
    )
    options = {
        tuple(r["choice"][f] for f in ("code", "end"))
        for r in lanes.values()
        if r["choice"]
    }
    require(len(options) <= 1, "Candidate disagreement")
    quote = None
    trace = {k: [] for k in lanes}
    if not options:
        return None, trace
    code, end = options.pop()
    if millis() + 600 > end * 1000:
        return None, trace
    quote = lab.quote(client, code, grant, end)
    quote["code"] = code
    active = {}
    if quote["total"] == lab.TARGET:
        with patch.dict(run.native.PANEL, {"actual": run.badge(code, quote["total"])}):
            for k, lane in lanes.items():
                if lane["choice"] and millis() + 600 <= end * 1000:
                    lane["send"] = millis()
                    active[k] = screens[k].send(
                        "actual", min(3000, end * 1000 - lane["send"])
                    )
    stop = min(millis() + 690, end * 1000)
    while millis() < stop:
        for k, panel in screens.items():
            value = panel.snapshot()
            if k in active:
                trace[k].append((millis(), value))
            else:
                require(value == blank[k], "Unexpected panel")
        time.sleep(0.006)
    for k, notice in active.items():
        screens[k].close(notice)
    time.sleep(0.09)
    require(
        all(panel.snapshot() == blank[k] for k, panel in screens.items()),
        "Display did not clear",
    )
    return quote, trace


def trial(ask, client, group, j, case, size, early, displays):
    reset = store.update(ask, client, "reset", listed=size > 0)
    require(reset["listed"] is bool(size), "Target tag")
    start = millis()
    initial, reg = s.fetch(client, s.path([client.pid]))
    (item,) = initial
    require(
        item["short_description"] == ""
        and item["sku"] == lab.SKU
        and item["id"] == client.pid,
        "Registration",
    )
    addr = lab.h.lab.address("KR")
    watch = Subscription(
        "local",
        client.pid,
        lab.SKU,
        "KR",
        addr["state"],
        addr["postcode"],
        lab.TARGET,
        start,
        start + 90000,
    )
    grant = {"start": start, "until": watch.until, "zone": "KR"}
    if early:
        issued = s.publish(ask, client, case)
    edits = store.update(
        ask, client, "noise", tagged=size - 1 if size else 9, seq=j + 1
    )
    if not early:
        issued = s.publish(ask, client, case)
    truth = lab.quote(client, issued["code"], grant, issued["end"])
    require(truth["total"] == lab.TARGET, "Reference cart")
    shift = (j + list(RANK).index(group) * 2) % len(w.MODES)
    reads, lanes = read_all(client, watch, item, reg["start"], shift)
    quote, trace = display(*displays, lanes, client, grant)
    if any(trace.values()):
        gold = run.calibrate(*displays, issued["code"])
    for k, lane in lanes.items():
        samples = trace[k]
        if samples:
            lane["first"], lane["ms"] = run.longest(
                samples, gold[k], issued["end"] * 1000
            )
            lane["different"] = any(
                v not in (gold[k], displays[1][k]) for _, v in samples
            )
        else:
            lane.update(first=None, ms=0, different=False)
    return {
        "case": case["id"],
        "size": size,
        "early": early,
        "reset": reset,
        "initial": item,
        "registration": reg,
        "edits": edits,
        "seller": issued,
        "truth": truth,
        "reads": reads,
        "lanes": lanes,
        "quote": quote,
    }


def measure(group):
    hashes = sources()
    rows = []
    with (
        patch.object(run, "MODES", w.MODES),
        store.shop(RANK[group], 442) as (ask, versions, client, setup),
        run.desktops() as displays,
    ):
        print("setup", group, setup["finish"] - setup["start"], flush=True)
        for j, (case, size, early) in enumerate(events(group)):
            row = trial(ask, client, group, j, case, size, early, displays)
            rows.append(row)
            print(
                group,
                size,
                row["edits"]["finish"] - row["edits"]["start"],
                row["seller"]["end"] * 1000 - row["reads"][-1]["finish"],
                [k for k, r in row["lanes"].items() if r["ms"] >= 500],
                flush=True,
            )
        require(sources() == hashes, "Source drift")
        return {
            "group": group,
            "setup": setup,
            "versions": versions,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "sources": hashes,
            "rows": rows,
        }


if __name__ == "__main__":
    for group in sys.argv[1:]:
        res.exp.clock.keep(measure(group))

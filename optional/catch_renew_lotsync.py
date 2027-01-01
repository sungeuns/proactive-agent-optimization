"""Replay the full WooCommerce, watch, MCP and screen chain for each delivery pattern."""

import gzip
import json
import sys
from collections import Counter

from . import catch_renew_lotbell as lot
from . import catch_renew_lotsync_capture as capture
from . import catch_renew_rulebell as common
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "first": "704800138706959c3e43029b0297538c7c85cb20831bdd7c781f5bfe87e4d5f6",
    "repeat": "1f5c065f4a4c509ce54125f6e637821b5b035f65d7466d94b5a61f00d8b63e4e",
}
OUT = lot.OUT.with_name("catch-renew-lotsync.json")
WATCH = lot.WATCH


def load(mode):
    buf = capture.path(mode).read_bytes()
    exact(old.lab.digest(buf), PINS[mode])
    data = gzip.decompress(buf)
    doc = json.loads(data, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == data)
    exact(doc["mode"], mode)
    return doc


def inspect(doc):
    records = lot.shop(doc, capture)
    trace = capture.Stream()
    predictions = []
    stats = Counter()
    old_menu = None
    seq = 0
    for j, (row, (req, r, caps, actual)) in enumerate(
        zip(doc["rows"], records, strict=True)
    ):
        kind, _, pair = row["step"][0].split("-")
        step = j % 6
        before, after = (v == "1" for v in pair)
        # Do not use the watcher to decide whether each individual cart is valid.
        ok = actual[WATCH.qty]
        exact(ok, (True, before, after, after, True, True)[step])
        at = r["after"] // 1000
        sync = r["sync"]
        exact(sync, trace.read(j, kind, at, r["seller"]))
        menu = sync["frame"]["menu"]
        changed = old_menu != menu
        seq += changed
        old_menu = menu
        exact([sync["frame"]["seq"], sync["changed"]], [seq, changed])
        exact(sync["push"], changed and (step != 2 or kind == "normal"))
        exact(sync["repair"], step == 3 and kind != "offline")
        stats["reads"] += sync["repair"]
        stats["changes"] += changed
        stats["delivered"] += sync["push"]
        stats["posReads"] += sync["posRead"]
        stats["states"] += 1
        stats["carts"] += len(r["carts"])
        stats["queries"] += len(r["carts"][0]["steps"])
        positive = ok and (step not in (2, 3) or before)
        push = before if step in (2, 3) and kind != "normal" else ok
        resync = ok if (step == 3 and kind != "offline") else push
        html = common.fits(WATCH.qty, caps["html"])
        predictions.append([html, positive, push, resync])
        for name, item, wanted in zip(
            ("push", "sync"), sync["out"], (push, resync), strict=True
        ):
            stats[name + "SkippedVersions"] += item["gap"]
            exact(
                item["verdict"],
                "short" if not wanted else "over" if step in (0, 4, 5) else "possible",
            )
            exact(item["visible"], wanted and step in (1, 2, 3))
    book = common.packets(
        doc, records, capture.CHANNELS, WATCH, predictions=predictions
    )
    calls, stops = common.verify_chain(doc, book, WATCH)
    stats["unknown"] = common.screens(doc, calls, stops, WATCH)
    for j, row in enumerate(doc["rows"], 1):
        for lane, prediction in enumerate(row["store"]["sync"]["out"], 2):
            exact((lane, j) in calls, prediction["action"] == "display")
    frames = doc["trial"]["stream"]["capture"]["frames"]
    stats["reviews"] = len(calls)
    stats["samples"] = 4 * len(frames)
    screens = list(zip(*frames, strict=True))
    cases = []
    observed = 0
    for j in range(0, len(records), 6):
        rows = doc["rows"][j : j + 6]
        name = rows[0]["step"][0]
        kind, cause, pair = name.split("-")
        allowed = [i for i in (1, 2, 3) if records[j + i][3][WATCH.qty]]
        stores = [r["store"] for r in rows]
        start = stores[1]["after"]
        until = stores[5]["after"]
        if cause == "rule":
            exact(len({lot.base.signature(r) for r in stores[1:4]}), 1)
        duration = None
        if allowed:
            begin = stores[allowed[0]]["after"]
            last = stores[allowed[-1] + 1]
            stop, after = last["before"], last["after"]
            stamps(start, begin, stop, after, until)
            duration = (stop - begin) // 1000
        lanes = []
        for i, view in enumerate(screens):
            samples = [s for s in view if start <= s[0] and s[1] < until]
            positions = [k for k, x in enumerate(samples) if x[2] == "exact"]
            events = [
                (t, calls[i, j + 1 + t]) for t in (1, 2, 3) if (i, j + 1 + t) in calls
            ]
            exact(len(events), int(bool(positions)))
            observed += len(events)
            if events:
                trigger, at = events[0]
                need(samples[positions[0]][1] >= at)
                need(any(s[2] == "blank" for s in samples[positions[-1] + 1 :]))
            if not allowed:
                _, bad = common.spans(samples, start, until)
                lanes.append({"false": bool(events), "wrongMs": sum(bad) // 1000})
                continue
            early = bool(events) and trigger < allowed[0]
            if early:
                need(at < stores[allowed[0]]["before"])
            elif events:
                stamps(begin, at, stop)
            _, bad = common.spans(samples, start, stores[allowed[0]]["before"])
            scored = common.score(samples, begin, stop, after, until)
            lanes.append(
                {
                    "early": early,
                    "validMs": scored["valid"],
                    "beforeMs": sum(bad) // 1000,
                    "afterMs": scored["stale"],
                    "onsetUs": at - begin if events else None,
                }
            )
        cases.append(
            {
                "case": name,
                "schedule": kind,
                "source": cause,
                "pair": pair,
                "mode": doc["mode"],
                "durationMs": duration,
                "lanes": lanes,
            }
        )
    exact(observed, len(calls))
    return cases, dict(stats)


def report():
    first, stats_a = inspect(load("first"))
    repeat, stats_b = inspect(load("repeat"))
    cases = first + repeat
    exact([r["case"] for r in first], [r["case"] for r in repeat[::-1]])
    exact(len(cases), 96)
    return {
        "sessions": [stats_a, stats_b],
        "screens": common.counts(cases),
        "schedules": {
            k: common.counts([r for r in cases if r["schedule"] == k])
            for k in capture.SCHEDULE
        },
        "sources": {
            k: common.counts([r for r in cases if r["source"] == k])
            for k in capture.SWITCH
        },
        "cases": cases,
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data["sessions"])
    print(data["screens"])
    for k, line in data["schedules"].items():
        print(k, [x["timely"]["500"] for x in line["lanes"]])

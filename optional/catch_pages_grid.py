"""Cross-check the two page adapters against a backward scan of observed prices."""

import argparse
import itertools
import subprocess
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_pages as pages

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = "b1294544f0a5f470f1c04af35cd73f806d4c5a62d95a08a169731bb61dd172dd"
PIN = "e127ac6249009f10770e5b25827d3138a9d47897056ef173236aee81c40922ef"
FILE = ROOT / "results/measured/catch-pages-grid.json"
WATCH = {"series": "Store", "sku": "BOOK", "cap": 100, "stop": 30000}
JS = """
const fs=require("node:fs"), adapter=require("./docs/catch-pages.js");
const {watch, batch}=JSON.parse(fs.readFileSync(0,"utf8"));
const log=batch.map(([parts,cases])=>{
 const packets=parts.map(tables=>adapter.publish({series:watch.series,tables}));
 return [packets,cases.map(events=>adapter.inspect({watch,events}))];
});
process.stdout.write(JSON.stringify(log));
"""


def sources():
    need(digest((ROOT / "research/catch-pages-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(code.count(mark) == 1)
    return {
        "plan": PLAN,
        "script": digest(code.replace(mark, b'PIN = ""')),
        "files": {
            f: digest((ROOT / f).read_bytes())
            for f in (
                "tools/offerwatch_catch_pages.py",
                "tools/offerwatch_catch_carry.py",
                "tools/offerwatch_catch_wire.py",
                "tools/offerwatch_catch_inbox.py",
                "tools/lantern_latch_pulse_gap_window_overlap_run.py",
                "docs/catch-pages.js",
                "docs/catch-carry.js",
                "docs/catch-reader.js",
            )
        },
    }


def expected(history, registered, consumed, now):
    # An uninterrupted low suffix must be preceded by an eligible high.
    if registered is None or not 0 < history[-1][1] <= 100:
        return {"status": "empty"}
    for t, v in reversed(history[:-1]):
        if not v or t < registered or now - t > 10800 or t <= consumed:
            break
        if v > 100:
            return {
                "status": "review",
                "total": history[-1][1],
                "over_at": t,
                "observed": history[-1][0],
            }
    return {"status": "empty"}


def exercise(seq, ends, packets, mode, counts):
    history = []
    start = 0
    registered = None
    consumed = -1
    events = []
    results = []
    for end, raw in zip(ends, packets, strict=True):
        at = 100 + end * 600
        now = at if not end or mode != "late" else 2500
        events.append(["sync", now, at, raw])
        results.append({"status": "stored"})
        for i in range(start, end + 1):
            if i == end or seq[i - 1] != seq[i]:
                history.append((100 + 600 * i, seq[i]))
                if seq[i] and registered is None:
                    registered = now
        start = end + 1
        ticket = expected(history, registered, consumed, now)
        events.append(["peek", now, at])
        results.append(ticket)
        if mode == "consume" or end == 4:
            events.append(["take", now, at])
            results.append(ticket)
            if ticket["status"] == "review":
                counts["reviews"] += 1
                consumed = at
        events.extend([["sync", now, at, raw], ["peek", now, at]])
        results.extend(
            [{"status": "replay"}, expected(history, registered, consumed, now)]
        )
    events.extend([["take", now, at], ["withdraw"], ["peek", now, at]])
    results.extend(
        [{"status": "empty"}, {"status": "withdrawn"}, {"status": "withdrawn"}]
    )
    exact(
        pages.inspect({"watch": WATCH, "events": events}),
        {"status": "ok", "results": results},
    )
    counts["calls"] += 1
    counts["steps"] += len(events)
    return events, {"status": "ok", "results": results}


def flush(batch, answers):
    reply = subprocess.check_output(
        ["node", "-e", JS],
        input=pages.encode({"watch": WATCH, "batch": batch}),
        cwd=ROOT,
        timeout=60,
    )
    exact(pages.decode(reply), answers)
    batch.clear()
    answers.clear()


def run():
    counts = {k: Counter() for k in ("prompt", "late", "consume")}
    batch, answers = [], []
    n = 0
    for seq in itertools.product((0, 98, 100, 120), repeat=5):
        tables = [
            [100 + i * 600, {"PEN": 30 + i} | ({"BOOK": v} if v else {})]
            for i, v in enumerate(seq)
        ]
        for mask in range(8):
            ends = [0, *[j + 1 for j in range(3) if mask & (1 << j)], 4]
            parts = [
                tables[a : b + 1] for a, b in zip([0, *ends[:-1]], ends, strict=True)
            ]
            packets = [pages.publish("Store", p).decode() for p in parts]
            n += len(packets)
            cases = [
                exercise(seq, ends, packets, key, val) for key, val in counts.items()
            ]
            batch.append([parts, [v[0] for v in cases]])
            answers.append([packets, [v[1] for v in cases]])
            if len(batch) == 256:
                flush(batch, answers)
    need(not batch)
    return check(
        {
            "sources": sources(),
            "runs": {k: dict(v) for k, v in counts.items()},
            "packets": n,
        }
    )


def check(doc):
    exact(doc["sources"], sources())
    exact(doc["packets"], 28672)
    exact(sorted(doc["runs"]), ["consume", "late", "prompt"])
    for r in doc["runs"].values():
        exact(r["calls"], 8192)
        need(0 < r["reviews"] < r["calls"] < r["steps"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = pages.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(run(), doc)
    print(doc["runs"])

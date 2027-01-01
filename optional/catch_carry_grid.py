"""Exercise both local carry implementations against adjacent raw observations."""

import argparse
import itertools
import subprocess
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_carry as local
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    decode,
    encode,
    need,
    publish,
    view,
)

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

PLAN = "95c8c47dd8fdf444f25060e940ccdda08c058b8005796d17362c1ad008be2d8d"
PIN = "055e06354216e2d7bf5a0b946483b222e6c0425f3265c7873eadd0dbb935f1f0"
FILE = ROOT / "results/measured/catch-carry-grid.json"
WATCH = {"series": "Shop", "sku": "P", "cap": 100, "stop": 50000}
USER = WATCH | {"mode": "run", "wait": True}
JS = "docs/catch-carry.js"
CLOCK = (1, 602, 1703, 3012, 9824, 11805)


def sources():
    need(digest((ROOT / "research/catch-carry-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "replay": digest(code.replace(marker, b'PIN = ""')),
        "modules": {
            str(f.relative_to(ROOT)): digest(f.read_bytes())
            for f in (
                ROOT / JS,
                ROOT / "docs/catch-reader.js",
                Path(local.__file__),
                Path(local.wire.__file__),
                Path(local.inbox.__file__),
                Path(local.inbox.client.__file__),
            )
        },
    }


def probe(p, depth, skipped, consume, counters):
    tables = [[t, {"P": v} if v else {}] for t, v in zip(CLOCK, p, strict=True)]
    events, replies = [], []
    old = None
    pending = None
    prior = None

    def act(event, expected):
        nonlocal old
        state, reply = local.advance(old, USER, event)
        old = decode(local.pack(state))
        exact(reply, expected)
        replies.append(
            {
                k: v
                for k, v in reply.items()
                if k not in ("scheduled", "sent", "may_display")
            }
        )
        events.append(event)

    for i, (t, _) in enumerate(tables):
        if i in skipped:
            continue
        raw = publish("run", "Shop", tables[max(0, i - depth + 1) : i + 1])
        event = ["sync", t, t, raw.decode()]
        act(event, view("stored"))
        # Independent ground truth. Trace each real high-to-low transition
        # forward, without parsing the packets or reading private state.
        previous = pending
        pending = None
        if prior is not None and i - prior < depth and p[prior]:
            for k in range(i):
                if (
                    p[k] > 100
                    and all(0 < amount <= 100 for amount in p[k + 1 : i + 1])
                    and t - CLOCK[k] <= 10800
                    and (k >= prior or previous == k)
                ):
                    pending = k
                    if k < prior:
                        counters["preserved"] += 1
                        counters["outside"] += int(i - k >= depth)
                    else:
                        counters["new"] += 1
        prior = i
        if i in (3, 5):
            act(event, view("replay"))
        reply = (
            view("review", total=p[i], over_at=CLOCK[pending], observed=t)
            if pending is not None
            else view("empty")
        )
        act(["peek", t, t], reply)
        if i == consume or i == 5:
            act(["take", t, t], reply)
            act(["take", t, t], view("empty"))
            if pending is not None:
                counters["consumed"] += 1
            pending = None
    counters["calls"] += 1
    counters["events"] += len(events)
    return encode({"watch": WATCH, "events": events}), {
        "status": "ok",
        "results": replies,
    }


def run():
    batch = []

    def flush():
        if not batch:
            return
        raw = b"".join(k + b"\n" for k, _ in batch)
        output = subprocess.check_output(["node", JS], cwd=ROOT, input=raw, timeout=60)
        for line, (_, expected) in zip(output.splitlines(), batch, strict=True):
            exact(decode(line), expected)
        batch.clear()

    rows = {}
    for depth in (2, 4, 8):
        totals = Counter(calls=0, events=0, new=0, preserved=0, outside=0, consumed=0)
        for p in itertools.product((0, 99, 100, 120), repeat=6):
            for skipped, take in (((), None), ((1, 4), 2), ((), 3)):
                batch.append(probe(p, depth, skipped, take, totals))
                if len(batch) >= 2048:
                    flush()
        rows[str(depth)] = dict(totals)
    flush()
    return {"sources": sources(), "rows": rows}


def read():
    buf = FILE.read_bytes()
    doc = decode(buf)
    need(digest(buf) == PIN and canonical(doc) == buf)
    exact(doc["sources"], sources())
    for depth, r in doc["rows"].items():
        need(
            r["calls"] == 12288
            and r["events"] > r["calls"]
            and r["new"] >= r["consumed"] > 0
        )
        need(
            0 <= r["outside"] <= r["preserved"] and (depth == "8") == (not r["outside"])
        )
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    print(doc["rows"])

"""Exploratory opt-in sensitivity check after a missing first price."""

import argparse
import itertools
import subprocess
from collections import Counter
from pathlib import Path

from tools.lantern_latch_pulse_gap_window_overlap_run import decode, encode, need

from . import catch_totals as retail
from . import catch_wire as wire
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

PLAN = "b7da1dc9c327cd5df072aab7063f83b1c4b917b20a81b9a7fdb0795d71626d2d"
PIN = "0b1913e5c8c1b2e94f729f777e292a40aaef83258f473fc49f2fcf8f0c7e7b64"
FILE = ROOT / "results/measured/catch-absence.json"
RUN = """
const {extra}=require("./docs/catch-absence.js");
const input=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const out=input.map(([watch,first,last])=>{
 const grant={...watch,waitForMissing:true,sameItemConfirmed:true,active:true,since:first[1]};
 const pair=[[first],[last]];
 const actual=extra(watch,pair,grant);
 if(actual){
 for(const change of [{active:false},{sameItemConfirmed:false},{waitForMissing:false},{series:"Other"},
 {sku:"OTHER"},{cap:watch.cap+1},{stop:watch.stop+1},{since:grant.since+1}]){
 if(extra(watch,pair,{...grant,...change})) throw Error("grant");
 }
 const expired={...watch,stop:last[1]};
 if(extra(expired,pair,{...grant,...expired}))throw Error("expired");
 if(extra(watch,[[first],[last.slice(0,3).concat(last[3]+" ")]],grant))throw Error("bytes");
 }
 return actual;
});
process.stdout.write(JSON.stringify(out));
"""


def sources():
    need(digest((ROOT / "research/catch-absence-plan.ko.md").read_bytes()) == PLAN)
    marker = f'PIN = "{PIN}"'.encode()
    code = Path(__file__).read_bytes()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": wire.PIN,
        "extra": digest((ROOT / "docs/catch-absence.js").read_bytes()),
        "runner": digest(code.replace(marker, b'PIN = ""')),
    }


def observation(tables, now):
    return [
        "sync",
        now,
        tables[-1][0],
        wire.client.publish("run", "Store", tables).decode(),
    ]


def record(batch, p, cap, clock, *, gap=False):
    tables = [[(i + 1) * 3600, wire.board(value)] for i, value in enumerate(p)]
    first = observation(tables[:1], 3600)
    last = observation(tables[1:] if gap else tables, clock)
    batch.append([wire.WATCH | {"cap": cap}, first, last])
    # Compare with every adjacent high-to-low pair in the raw observations.
    for i in range(1, len(p)):
        if p[i - 1] > cap and all(0 < v <= cap for v in p[i:]):
            return i
    return 0


def verify(batch, expected):
    actual = decode(
        subprocess.check_output(
            ["node", "-e", RUN], input=encode(batch), cwd=ROOT, timeout=120
        )
    )
    exact(actual, expected)
    return {"cases": len(batch), "found": sum(item is not None for item in actual)}


def synthetic():
    batch, expected = [], []
    for size in range(2, 9):
        for suffix in itertools.product((0, 99, 120), repeat=size - 1):
            p = (0, *suffix)
            now = size * 3600
            index = record(batch, p, 100, now)
            reply = wire.ticket(now, index * 3600, p[-1]) if index else None
            timely = index and size - index <= 3
            expected.append(reply if timely else None)
            if timely:
                record(batch, p, 100, index * 3600 + 10800)
                expected.append(reply)
                record(batch, p, 100, index * 3600 + 10801)
                expected.append(None)
                record(batch, p, 100, now, gap=True)
                expected.append(None)
    return verify(batch, expected)


def historical(shops, previous):
    batch, expected = [], []
    counts = Counter(
        ended=0,
        still=0,
        different=0,
        valid_first=0,
        additional_same=0,
        additional_other=0,
    )
    unique = set()
    for k, (cap, p) in enumerate(itertools.chain.from_iterable(shops)):
        for start in range(2, len(p)):
            if p[start - 1] <= cap or not 0 < p[start] <= cap:
                continue
            for left in range(max(1, start - 3), min(start, len(p) - 3)):
                v = p[left : left + 4]
                i = record(batch, v, cap, 14400)
                if i:
                    same = start == left + i
                    counts["still" if same else "different"] += 1
                    if v[0]:
                        counts["valid_first"] += 1
                    else:
                        counts["additional_same" if same else "additional_other"] += 1
                        unique.add((k, left + i))
                expected.append(
                    wire.ticket(14400, i * 3600, v[-1]) if i and not v[0] else None
                )
                counts["ended"] += not i
    out = verify(batch, expected)
    exact(out, {"cases": previous["windows"], "found": previous["first_missing"]})
    for a, b in (
        ("still", "still"),
        ("different", "different"),
        ("valid_first", "history"),
    ):
        exact(counts[a], previous[b])
    return out | dict(counts) | {"distinct_extra_entries": len(unique)}


def run():
    previous = wire.read()["replay"]
    results = {"synthetic": synthetic()}
    for year in retail.MEMBERS:
        _, shops = retail.load(year)
        results[str(year)] = historical(shops, previous[str(year)])
    return {"sources": sources(), "results": results}


def read():
    buf = FILE.read_bytes()
    doc = decode(buf)
    need(digest(buf) == PIN and canonical(doc) == buf)
    exact(doc["sources"], sources())
    replay = wire.read()["replay"]
    for year in ("2014", "2015"):
        r = doc["results"][year]
        need(
            r["cases"]
            == replay[year]["windows"]
            == r["ended"] + r["still"] + r["different"]
        )
        need(
            r["found"]
            == r["additional_same"] + r["additional_other"]
            == replay[year]["first_missing"]
        )
        need(0 < r["distinct_extra_entries"] <= r["found"])
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    print(doc["results"])

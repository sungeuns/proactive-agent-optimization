"""Realise the missing-price controls on six simultaneous offline card surfaces."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_pages as p
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    decode,
    encode,
    parse,
    publish,
)

from . import catch_carry as lab
from . import catch_pages_grid as grid
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = "76160afa7e222195213f79cc5d3be2ea0e796dd303d23aec704189884fcd7828"
PIN = "54d3bf2ad0acd92f29d0bee5908f19fe06cfd99ee59bf29eb4c02bfd3c08bd4f"
FILE = ROOT / "results/measured/catch-pages-screen.json"
# Prices in thousands. Target masks follow the order of the named arms.
ARMS = ("html", "json", "run", "endpoints", "pages", "merged")
CASES = {
    "early": ([120, 99, 99], "111111"),
    "final": ([120, 120, 98], "111111"),
    "again": ([99, 120, 99], "001011"),
    "return": ([0, 120, 99], "000011"),
    "age": ([120, 120, 99], "001010"),
    "unknown": ([120, 0, 99], "110100"),
    "stable": ([99, 99, 99], "000000"),
    "ended": ([120, 99, 120], "000000"),
    "shipping": ([120, 99, 99], "000000"),
    "withdraw": ([120, 99, 99], "000000"),
}


def sources():
    need(digest((ROOT / "research/catch-pages-screen-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(code.count(mark) == 1)
    return {
        "plan": PLAN,
        "reader": grid.PIN,
        "browser": lab.sources(),
        "script": digest(code.replace(mark, b'PIN = ""')),
    }


def trace(name, arm):
    prices = [99, *CASES[name][0]]
    clocks = [100, 3700, 7300, 14500 if name == "age" else 10900]
    tables = []
    for i, cost in enumerate(prices):
        totals = {f"SKU{n:04d}": 100000 + n for n in range(1, 1000)}
        totals["SKU0001"] += i
        if cost:
            totals["SKU0000"] = cost * 1000
        tables.append([clocks[i], totals])
    events = []
    prev = None
    for i in [0, 1, 2, 3] if arm == "pages" else [0, 1, 3]:
        at = clocks[i]
        now = clocks[-1] if i >= 2 else at
        if arm in ("html", "json"):
            raw = publish(arm, "Coast", [tables[i]])
            _, prices = parse(arm, "Coast", raw, at)
            curr = [at, {k: v[-1] for k, v in prices.items()}]
            packet = publish("run", "Coast", [curr] if not prev else [prev, curr])
            prev = curr
        elif arm == "run":
            packet = publish("run", "Coast", tables[: i + 1])
        else:
            segment = tables[max(0, i - 1) : i + 1]
            if i == 3 and arm != "pages":
                segment = tables[1:] if arm == "merged" else [tables[1], tables[-1]]
            packet = p.publish("Coast", segment)
        events.append(["sync", now, at, packet.decode()])
    return events


def request(name, t, reply):
    value = CASES[name][0][-1] * 1000
    fee = 4000 if name == "shipping" else 0
    ms = t * 1000
    return {
        "series": "Coast",
        "sku": "SKU0000",
        "cap": 100000,
        "observed": t,
        "firm": ms + 5000,
        "sale": ms + 12000,
        "consent": name != "withdraw",
        "ticket": reply if reply.get("status") == "review" else None,
        "quote": {
            "sku": "SKU0000",
            "currency": "KRW",
            "unit": value,
            "fee": fee,
            "total": value + fee,
            "quantity": 1,
            "stock": True,
            "at": ms + 120,
            "end": ms + 160,
            "until": ms + 12000,
        },
    }


def handle(folder, name, arm, stage):
    db = folder / (name + "-" + arm + ".db")
    events = trace(name, arm)
    api = p.handle if arm in ARMS[3:] else p.carry.handle
    if stage == "store":
        for i, event in enumerate(events):
            if i == 2 and name == "withdraw":
                exact(api(db, ["withdraw"])["status"], "withdrawn")
            expected = "withdrawn" if i >= 2 and name == "withdraw" else "stored"
            exact(api(db, event, lab.WATCH if not i else None)["status"], expected)
        return None
    t = events[-1][1]
    exact(
        api(db, events[-1])["status"], "withdrawn" if name == "withdraw" else "replay"
    )
    return request(name, t, api(db, ["peek", t, t]))


def worker(stage, directory):
    jobs = []
    for name in CASES:
        jobs.append(
            {
                "name": name,
                "watch": lab.WATCH,
                "requests": [handle(directory, name, k, stage) for k in ARMS],
            }
        )
    if stage == "store":
        os._exit(73)
    sys.stdout.buffer.write(encode(jobs))


def run():
    with tempfile.TemporaryDirectory() as folder:
        for stage in ("store", "resume"):
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_pages_screen",
                    "--worker",
                    stage,
                    folder,
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                timeout=90,
            )
            if stage == "store":
                code = result.returncode
                need(code == 73 and not result.stdout and not result.stderr)
            else:
                result.check_returncode()
        screen = subprocess.check_output(
            ["node", lab.SCRIPT], input=result.stdout, cwd=ROOT, timeout=130
        )
    return {
        "sources": sources(),
        "exit": code,
        "jobs": decode(result.stdout),
        "screen": decode(screen),
    }


def grade(doc):
    exact(doc["sources"], sources())
    exact(doc["exit"], 73)
    truth = doc["screen"]["templates"]
    need(set(truth.values()) == {"blank", "99000", "98000", "100000", "97000"})
    counts = [[0, 0] for k in ARMS]
    spans = []
    gap = n = 0
    for idx, (name, job, row) in enumerate(
        zip(CASES, doc["jobs"], doc["screen"]["rows"], strict=True)
    ):
        exact([job["name"], row["name"], job["watch"]], [name, name, lab.WATCH])
        first, repeat = row["attempts"]
        need(
            160
            <= first["start"]
            <= first["end"]
            < repeat["start"]
            <= repeat["end"]
            < 1370
        )
        frames = row["frames"]
        need(frames[0][0] < first["start"] and frames[-1][0] >= first["end"] + 4000)
        last = 0
        for a, cells, b in frames:
            need(
                last <= a <= b and len(cells) == 6 and set(cells) <= set(truth.values())
            )
            gap = max(gap, b - last)
            last = a
            n += 1
        t = 14500 if name == "age" else 10900
        seq, mask = CASES[name]
        need(len(job["requests"]) == len(first["status"]) == len(repeat["status"]) == 6)
        for i, req in enumerate(job["requests"]):
            exact(req, request(name, t, req["ticket"] or {}))
            ticket = req["ticket"]
            if ticket:
                exact(
                    ticket,
                    p.view(
                        "review",
                        observed=t,
                        total=seq[-1] * 1000,
                        over_at=ticket["over_at"],
                    ),
                )
                need(ticket["over_at"] in (3700, 7300))
            result = lab.preview.gate.check(
                **{k: v for k, v in req.items() if k != "series"},
                now=t * 1000 + first["start"],
            )
            status = (
                "withdrawn"
                if not req["consent"]
                else "shown"
                if result == "ready"
                else result
            )
            exact(first["status"][i], status)
            exact(repeat["status"][i], "duplicate" if status == "shown" else status)
            exact(status == "shown", mask[i] == "1")
            samples = [k for k, f in enumerate(frames) if f[1][i] != "blank"]
            need(bool(samples) == (status == "shown"))
            if samples:
                a, b = samples[0], samples[-1]
                need(0 < a <= b < len(frames) - 1 and samples == list(range(a, b + 1)))
                need(all(frames[k][1][i] == str(seq[-1] * 1000) for k in samples))
                need(frames[b + 1][2] < 5000)
                spans.append(frames[b][0] - frames[a][2])
                counts[i][int(idx >= 5)] += 1
    need(gap <= 180 and min(spans) >= 3000)
    return {
        "counts": dict(zip(ARMS, counts, strict=True)),
        "frames": n,
        "gap": gap,
        "span_ms": [min(spans), max(spans)],
    }


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = decode(raw)
    need(canonical(doc) == raw)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker", nargs=2)
    args = cli.parse_args()
    if args.worker:
        worker(args.worker[0], Path(args.worker[1]))
    else:
        print(grade(read()))

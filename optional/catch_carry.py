"""Reopen single-watch databases across processes, then sample six in-app cards."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_carry as carry
from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_preview as preview
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    decode,
    encode,
    need,
    parse,
    publish,
)

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest

FILE = ROOT / "results/measured/catch-carry.json"
PLAN = "95c8c47dd8fdf444f25060e940ccdda08c058b8005796d17362c1ad008be2d8d"
PIN = "26d55897e3a2bb5291821e41bb973ed7ddcbf35c9374b7b440bf228dad93423c"
SCRIPT = ROOT / "optional/catch_carry_run.cjs"
WATCH = {"sku": "SKU0000", "series": "Coast", "cap": 100000, "stop": 50000}
ARMS = ("html", "json", "replace", "visible", "table", "run")
# Amounts are thousands of KRW. A zero marks absence. Missing indices are
# dropped receipts, not missing prices. A tag identifies the extra intervention.
CASES = {
    "direct": ([120, 99], [], 4, ""),
    "stable": ([120, 99, 99], [], 4, ""),
    "lower": ([120, 99, 98], [], 4, ""),
    "cap": ([120, 99, 100], [], 2, ""),
    "long": ([120, 99, 98, 99, 100, 97], [], 3, ""),
    "rise_missed": ([99, 120, 99, 98], [1], 4, ""),
    "update_missed": ([120, 99, 98, 97], [2], 3, ""),
    "new_crossing": ([120, 99, 120, 99], [2], 3, ""),
    "drop_missed": ([120, 99, 98], [1], 3, ""),
    "no_overlap": ([120, 99, 99, 98], [2], 2, ""),
    "missing_price": ([120, 99, 0, 98], [2], 4, ""),
    "above": ([120, 99, 120], [], 4, ""),
    "taken": ([120, 99, 98], [], 4, "take"),
    "withdrawn": ([120, 99, 98], [], 4, "withdraw"),
    "shipping": ([120, 99, 98], [], 4, "shipping"),
    "stock": ([120, 99, 98], [], 4, "stock"),
    "deadline": ([120, 99, 98], [], 4, "late"),
    "age": ([120, 99, 98], [], 4, "age"),
}
# Independent policy answers on the eligible traces. See research plan.
TARGETS = {
    "direct": "111111",
    "stable": "110111",
    "lower": "110111",
    "cap": "110011",
    "long": "110011",
    "rise_missed": "000111",
    "update_missed": "000011",
    "new_crossing": "001111",
    "drop_missed": "001111",
    "no_overlap": "000000",
}


def sources():
    need(digest((ROOT / "research/catch-carry-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "analysis": digest(code.replace(marker, b'PIN = ""')),
        "components": {
            str(path.relative_to(ROOT)): digest(path.read_bytes())
            for path in (
                SCRIPT,
                ROOT / "docs/catch-surface.js",
                ROOT / "docs/catch-mount.js",
                Path(carry.__file__),
                Path(carry.wire.__file__),
                Path(inbox.__file__),
                Path(preview.__file__),
                Path(inbox.client.__file__),
                Path(preview.gate.__file__),
            )
        },
    }


def trace(name, arm):
    seq, miss, depth, fault = CASES[name]
    tables = []
    prior = None
    received = []
    for i, cost in enumerate(seq):
        t = 100 + i * 600
        if fault == "age" and i == 2:
            t = 10900
        table = {"SKU0001": 5000 + i}
        if cost:
            table["SKU0000"] = cost * 1000
        tables.append([t, table])
        if i in miss:
            continue
        portion = tables[-depth:]
        if arm in ("html", "json"):
            # Current-only customer: decode actual current HTML/JSON. A known
            # missing sequence number resets the local adjacent-pair proof.
            current = publish(arm, "Coast", tables[-1:])
            _, items = parse(arm, "Coast", current, t)
            latest = [t, {k: v[-1] for k, v in items.items()}]
            portion = [latest]
            if prior and prior[0] == i - 1:
                portion = [prior[1], latest]
            prior = (i, latest)
        if arm == "table":
            body = preview.read_table(
                "Coast", preview.publish_table("Coast", portion), t
            )
        else:
            body = publish("run", "Coast", portion)
        received.append(["sync", t, t, body.decode()])
    return received


def act(state_path, stage, name, arm):
    events = trace(name, arm)
    fault = CASES[name][3]

    # For the first two lanes carry is over a history built by the private
    # reader from consecutive current observations only.
    def apply(event, register=False):
        if arm == "replace":
            op, t, at, *raw = event
            if op == "peek":
                return preview.peek(state_path, t, at)
            user = WATCH | {"mode": "run", "wait": True} if register else None
            return inbox.handle(
                state_path,
                "init" if register else op,
                t,
                at,
                raw[0].encode() if raw else None,
                user,
            )
        return carry.handle(state_path, event, WATCH if register else None)

    if stage == "receive":
        for i, event in enumerate(events[:-1]):
            need(apply(event, i == 0)["status"] == "stored")
        if fault in ("take", "withdraw"):
            t = events[-2][1]
            if fault == "take":
                need(apply(["take", t, t])["status"] == "review")
            elif arm == "replace":
                inbox.handle(state_path, "withdraw")
            else:
                apply(["withdraw"])
        return None

    if stage == "update":
        ack = apply(events[-2])["status"]
        need(ack == ("withdrawn" if fault == "withdraw" else "replay"))
        need(
            apply(events[-1])["status"]
            == ("withdrawn" if fault == "withdraw" else "stored")
        )
        return None

    t = events[-1][1]
    need(
        apply(events[-1])["status"]
        == ("withdrawn" if fault == "withdraw" else "replay")
    )
    pending = apply(["peek", t, t])
    if stage == "confirm":
        return pending["status"]
    if (
        arm == "visible"
        and pending["status"] == "review"
        and pending["over_at"] not in decode(events[-1][3].encode())[2]
    ):
        # Reference strategy discards as soon as the original high has scrolled out.
        apply(["take", t, t])
        pending = inbox.view("empty")
    return pending


def request(name, pending):
    seq, _, _, fault = CASES[name]
    at = trace(name, "run")[-1][1]
    ms = at * 1000
    total = seq[-1] * 1000
    fee = 4000 if fault == "shipping" else 0
    sale = ms + (3200 if fault == "late" else 12000)
    return {
        "series": "Coast",
        "sku": "SKU0000",
        "cap": 100000,
        "observed": at,
        "sale": sale,
        "firm": ms + 5000,
        "consent": fault != "withdraw",
        "ticket": pending if pending["status"] == "review" else None,
        "quote": {
            "sku": "SKU0000",
            "currency": "KRW",
            "unit": total,
            "fee": fee,
            "total": total + fee,
            "quantity": 1,
            "stock": fault != "stock",
            "at": ms + 120,
            "end": ms + 160,
            "until": sale,
        },
    }


def worker(stage, directory):
    ack = decode(sys.stdin.buffer.read()) if stage == "consume" else {}
    records = []
    for name in CASES:
        pending = [
            act(directory / (name + "-" + k + ".db"), stage, name, k) for k in ARMS
        ]
        if stage == "prepare":
            requests = [request(name, row) for row in pending]
            records.append({"name": name, "watch": WATCH, "requests": requests})
        if stage == "confirm":
            records.append(pending)
        if stage == "consume":
            for k, reply in zip(ARMS, pending, strict=True):
                if reply["status"] != "review" or k not in ack[name]:
                    continue
                path = directory / (name + "-" + k + ".db")
                t = reply["observed"]
                if k == "replace":
                    taken = inbox.handle(path, "take", t, t)
                else:
                    taken = carry.handle(path, ["take", t, t])
                exact(taken, reply)
    if stage in ("receive", "update"):
        # Simulate loss of the response after local commits, without running
        # Python shutdown hooks. Reopening must not depend on a live handler.
        os._exit(73)
    sys.stdout.buffer.write(encode(records))


def run():
    with tempfile.TemporaryDirectory() as tmp:

        def stage(key, body=b""):
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_carry",
                    "--worker",
                    key,
                    tmp,
                ],
                cwd=ROOT,
                input=body,
                capture_output=True,
                check=False,
                timeout=60,
            )
            if key in ("receive", "update"):
                need(p.returncode == 73 and not p.stdout and not p.stderr)
                return p.returncode
            p.check_returncode()
            need(not p.stderr)
            return decode(p.stdout)

        codes = [stage("receive"), stage("update")]
        jobs = stage("prepare")
        result = subprocess.check_output(
            ["node", SCRIPT], input=encode(jobs), cwd=ROOT, timeout=180
        )
        receipts = {
            row["name"]: [
                k
                for k, status in zip(ARMS, row["attempts"][0]["status"], strict=True)
                if status == "shown"
            ]
            for row in decode(result)["rows"]
        }
        stage("consume", encode(receipts))
        statuses = stage("confirm")
    return {
        "sources": sources(),
        "exit": codes,
        "jobs": jobs,
        "screen": decode(result),
        "post": statuses,
    }


def grade(doc):
    exact(doc["sources"], sources())
    exact(doc["exit"], [73, 73])
    screen = doc["screen"]
    need(
        set(screen["templates"].values())
        == {"blank", "99000", "98000", "97000", "100000"}
    )
    for key in screen["templates"]:
        need(len(bytes.fromhex(key)) == 32)
    counts = [0] * len(ARMS)
    lengths = []
    gap = frames = 0
    for name, job, row, post in zip(
        CASES, doc["jobs"], screen["rows"], doc["post"], strict=True
    ):
        exact(job["name"], name)
        exact(row["name"], name)
        exact(job["watch"], WATCH)
        first, repeated = row["attempts"]
        need(
            160
            <= first["start"]
            <= first["end"]
            <= repeated["start"]
            <= repeated["end"]
            < 1370
        )
        shots = row["frames"]
        frames += len(shots)
        need(shots[0][0] < first["start"] and shots[-1][0] >= first["end"] + 4000)
        last = 0
        for a, tiles, b in shots:
            need(len(tiles) == 6 and last <= a <= b)
            gap = max(gap, b - last)
            last = a
        seq, _, _, fault = CASES[name]
        price = seq[-1] * 1000
        want = TARGETS.get(name, "000000")
        need(
            len(job["requests"])
            == len(post)
            == len(first["status"])
            == len(repeated["status"])
            == 6
        )
        for i, req in enumerate(job["requests"]):
            packet = req["ticket"]
            exact(req, request(name, packet or inbox.view("empty")))
            if packet:
                high = max(j for j, x in enumerate(seq) if x > 100)
                need(all(0 < x <= 100 for x in seq[high + 1 :]))
                exact(
                    packet,
                    inbox.view(
                        "review",
                        observed=req["observed"],
                        over_at=100 + high * 600,
                        total=price,
                    ),
                )
                need(fault not in ("withdraw", "take"))
            t = req["observed"] * 1000 + first["start"]
            decision = preview.gate.check(
                **{k: v for k, v in req.items() if k != "series"}, now=t
            )
            outcome = (
                "withdrawn"
                if not req["consent"]
                else "shown"
                if decision == "ready"
                else decision
            )
            exact(first["status"][i], outcome)
            exact(repeated["status"][i], "duplicate" if outcome == "shown" else outcome)
            exact(outcome == "shown", want[i] == "1")
            exact(
                post[i],
                "withdrawn"
                if fault == "withdraw"
                else "review"
                if packet and outcome != "shown"
                else "empty",
            )
            pixels = [j for j, (_, tiles, _) in enumerate(shots) if tiles[i] != "blank"]
            if not pixels:
                need(outcome != "shown")
                continue
            need(outcome == "shown" and pixels[0] > 0 and pixels[-1] < len(shots) - 1)
            need(pixels == list(range(pixels[0], pixels[-1] + 1)))
            need(all(shots[j][1][i] == str(price) for j in pixels))
            length = shots[pixels[-1]][0] - shots[pixels[0]][2]
            need(
                length >= 3000
                and shots[pixels[-1] + 1][2]
                < min(req["firm"], req["sale"]) - req["observed"] * 1000
            )
            lengths.append(length)
            counts[i] += 1
    need(gap <= 180 and lengths)
    return {
        "counts": dict(zip(ARMS, counts, strict=True)),
        "eligible": len(TARGETS),
        "frames": frames,
        "span_ms": [min(lengths), max(lengths)],
        "max_gap_ms": gap,
    }


def read():
    buf = FILE.read_bytes()
    doc = decode(buf)
    need(digest(buf) == PIN and canonical(doc) == buf)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker", nargs=2)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.worker:
        worker(args.worker[0], Path(args.worker[1]))
    elif args.measure:
        need(FILE.resolve() == FILE and not FILE.exists())
        data = run()
        print(grade(data))
        buf = canonical(data)
        with FILE.open("xb") as out:
            out.write(buf)
        print(len(buf), digest(buf))
    else:
        print(grade(read()))

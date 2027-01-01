"""Measure a stream of local evidence against repeated fresh CLI starts. No network."""

import hashlib
import io
import json
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path

from . import catch_window_page as page

cli, w, need = page.discover, page.w, page.need
PLAN = page.ROOT / "research/catch-gap-session-plan.ko.md"
FILE = page.ROOT / "results/measured/catch-gap-session.json"
N = 100
NAMES = [f"P{i:03d}" for i in range(N)]
MODES = ("fresh", "session")
BUDGETS = (5000, 30000)
ORDER = [
    (budget, pair, mode)
    for pair in range(4)
    for budget in BUDGETS
    for mode in (MODES if pair % 2 == 0 else MODES[::-1])
]


def inputs():
    contents = page.package()
    with zipfile.ZipFile(io.BytesIO(contents)) as kit:
        pins = {
            n: hashlib.sha256(kit.read(n)).hexdigest()
            for n in sorted(kit.namelist())
            if n.endswith(".py") or n in ("products.json", "bills.json")
        }
        stock = next(x for x in w.read(kit.read("products.json")) if x["sku"] == "WX-1")
        bill = w.read(kit.read("bills.json"))["WX-1"]
    pins["plan"] = page.trial.digest(PLAN)
    pins["runner"] = page.trial.digest(__file__)
    return (
        pins,
        contents,
        [stock | {"id": i + 1, "sku": s} for i, s in enumerate(NAMES)],
        bill,
    )


def exercise(executable, folder, products, bill, budget, mode):
    db = folder / "agent.db"
    cmd = [sys.executable, "-I", "-B", "-S", str(executable), "discover"]

    def single(action, data):
        reply = subprocess.run(
            [*cmd, action, str(db)],
            cwd=folder,
            input=w.encode(data).encode(),
            capture_output=True,
            check=True,
            timeout=10,
        )
        need(not reply.stderr)
        return w.read(reply.stdout)

    t = cli.agent.now() + 800
    config = cli.example(t)
    config.update(allow_catalog=True, rows=[])
    config["policy"].update(
        consent=True,
        visits=1,
        slots_ms=[t],
        skus=NAMES,
        reserve_ms=budget,
        until_ms=t + budget + 6000,
    )
    need(single("start", config)["status"] == "planned")
    issued = single("wait", None)
    need(issued["status"] == "catalog")
    key = {"ticket": issued["ticket"]}
    with ExitStack() as stack:
        offset = cli.agent.now() - t
        begin = time.monotonic_ns()
        if mode == "session":
            session = stack.enter_context(
                subprocess.Popen(
                    [*cmd, "session", str(db)],
                    cwd=folder,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )

        def call(action, **evidence):
            data = key | evidence | {"checked_ms": cli.agent.now()}
            if mode == "fresh":
                proof = single(action, data)
            else:
                frame = w.encode({"op": action, "data": data}).encode()
                need(len(frame) <= 131072)
                session.stdin.write(frame + b"\n")
                session.stdin.flush()
                proof = w.read(session.stdout.readline(131073))
            return proof, (time.monotonic_ns() - begin) // 1000

        accepted, read_us = call("scan", products=products)
        need(accepted["skus"] == NAMES)
        events = []
        for sku in NAMES:
            proof, elapsed = call("quote", **(bill | {"sku": sku}))
            if proof["status"] == "verified":
                need(
                    proof["sku"] == sku
                    and proof["total"] == 99000
                    and proof["announced_end_ms"] is None
                )
            events.append([elapsed, proof["status"]])
        if mode == "session":
            session.stdin.close()
            need(
                session.wait(timeout=5) == 0
                and not session.stdout.read()
                and not session.stderr.read()
            )
    need(single("cancel", None) == {"status": "cancelled"})
    return {"offset": offset, "read_us": read_us, "events": events}


def measure():
    pins, contents, products, bill = inputs()
    records = []
    with tempfile.TemporaryDirectory() as tmp:
        kit = Path(tmp) / page.ARCHIVE
        kit.write_bytes(contents)
        for budget, pair, mode in ORDER:
            with tempfile.TemporaryDirectory(dir=tmp) as trial:
                row = exercise(kit, Path(trial), products, bill, budget, mode)
            records.append({"budget": budget, "pair": pair, "mode": mode, **row})
            print(
                budget,
                pair,
                mode,
                sum(s == "verified" for _, s in row["events"]),
                row["events"][-1][0],
                flush=True,
            )
    return {"pins": pins, "python": sys.version.split()[0], "records": records}


def verify(data):
    w.fields(data, "pins", "records", "python")
    need(data["pins"] == inputs()[0])
    need(type(data["python"]) is str and data["python"].startswith("3."))
    totals = {b: {m: [] for m in MODES} for b in BUDGETS}
    for (budget, pair, mode), row in zip(ORDER, data["records"], strict=True):
        w.fields(row, "budget", "pair", "mode", "offset", "read_us", "events")
        need(type(row["pair"]) is int and type(row["budget"]) is int)
        need((budget, pair, mode) == (row["budget"], row["pair"], row["mode"]))
        w.num(row["offset"], 0, 500)
        last = w.num(row["read_us"])
        need(len(row["events"]) == N)
        passed = 0
        for elapsed, status in row["events"]:
            need(
                w.num(elapsed) > last
                and status in ("verified", "stale", "late", "spent", "expired")
            )
            if status == "verified":
                need(last // 1000 + row["offset"] <= budget - 2500 + 2)
                passed += 1
            elif status == "late":
                need(elapsed // 1000 + row["offset"] >= budget - 2500 - 2)
            last = elapsed
        totals[budget][mode].append([passed, last])
    for row in totals.values():
        rates = [
            round(a[1] / b[1], 2)
            for a, b in zip(row["fresh"], row["session"], strict=True)
        ]
        row["ratios"] = rates
        row["median_ratio"] = statistics.median(rates)
    return totals


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"]))
    if sys.argv[1:]:
        evidence = measure()
        verify(evidence)
        with FILE.open("x") as f:
            print(w.encode(evidence), file=f)
    print(verify(json.loads(FILE.read_bytes())))

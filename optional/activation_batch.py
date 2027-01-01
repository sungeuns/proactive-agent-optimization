"""Compare a private shortlist against server filtering during an actual price transition."""

import argparse
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require
from tools.woo_watch import plan, shortlist

from .woo import runtime

REPORT = runtime.ROOT / "results/activation-batch.json"
MODES = ("ids", "sale", "budget", "single")
PERIODS = ("before", "idle", "one", "ten", "all")
STEPS = (0, 0, 1, 10, 100)
SAMPLES = (1, 2, 9, 10, 41, 87, 99, 100)


def now():
    return time.time_ns() // 1000000


@contextmanager
def shop():
    original = runtime.HERE
    path = Path(__file__).with_suffix(".php")
    branch = (
        "if ($role==='active_batch') {require '"
        + str(path).replace("'", "\\'")
        + "'; ow_reply(ab_run($input));}\n"
    )
    flag = "if ($role==='store_return')"
    text = (original / "bootstrap.php").read_text()
    require(text.count(flag) == 1)
    text = text.replace(flag, branch + flag).replace(
        "__DIR__", "'" + str(original).replace("'", "\\'") + "'"
    )
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(text)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            yield ask


def sku(i):
    return f"START-{i:03}"


def call(ask, op, **kwargs):
    start = now()
    result = ask("active_batch", op=op, **kwargs)
    return {"from_ms": start, "to_ms": now(), "row": result}


def measure():
    with shop() as ask, ThreadPoolExecutor(max_workers=4) as pool:
        mapping = ask(
            "seed",
            items=[
                {"sku": sku(i), "price": 150000, "stock": i % 10 != 0}
                for i in range(1, 101)
            ],
            threshold=95000,
        )["ids"]
        ids = [mapping[sku(i)] for i in range(1, 101)]
        prepared = call(ask, "prepare")
        begin = prepared["row"]["begin"]
        waves = {}
        for name, count in zip(PERIODS, STEPS, strict=True):
            if name == "idle":
                time.sleep(max(0, begin + 0.3 - time.time()))
            jobs = call(ask, "advance", count=count) if count else None
            tasks = {m: pool.submit(call, ask, "read", mode=m, ids=ids) for m in MODES}
            reads = {k: v.result() for k, v in tasks.items()}
            print(
                name,
                [(k, len(v["row"]["values"])) for k, v in reads.items()],
                flush=True,
            )
            tasks = {str(i): pool.submit(call, ask, "quote", item=i) for i in SAMPLES}
            carts = {k: v.result() for k, v in tasks.items()}
            waves[name] = {"jobs": jobs, "reads": reads, "carts": carts}
        return {
            "prepared": prepared,
            "waves": waves,
            "orders": ask("orders")["count"],
            "versions": ask("versions"),
        }


def summary(report):
    prepared = report["prepared"]
    start = prepared["row"]["begin"] * 1000
    end = prepared["row"]["end"] * 1000
    require(report["orders"] == 0 and end == start + 180000)
    rows = prepared["row"]["rows"]
    require(
        len(rows) == 100
        and all(row[0] == i and row[3] * 1000 == start for i, row in enumerate(rows, 1))
    )
    watches = [
        {"id": pid, "sku": sku(i), "limit_krw": 98000, "max_discount_krw": 0}
        for i, pid, _, _ in rows
    ]
    paths = plan(watches)
    require(
        len(paths) == 1 and "max_price" not in paths[0] and "on_sale" not in paths[0]
    )
    require(set(report["waves"]) == set(PERIODS))
    previous = prepared["to_ms"]
    processed = 0
    result = {}
    for phase, limit in zip(PERIODS, STEPS, strict=True):
        wave = report["waves"][phase]
        job = wave["jobs"]
        if limit:
            require(previous <= job["from_ms"] <= job["to_ms"] < end)
            require(
                job["row"]
                == [[i, j, "complete"] for i, _, j, _ in rows[processed:limit]]
            )
            previous = job["to_ms"]
        else:
            require(job is None)
        processed = limit
        reads = wave["reads"]
        carts = wave["carts"]
        require(set(reads) == set(MODES) and set(carts) == set(map(str, SAMPLES)))
        for members in (reads, carts):
            for reading in members.values():
                require(previous <= reading["from_ms"] <= reading["to_ms"] < end)
                require(
                    (reading["to_ms"] < start)
                    if phase == "before"
                    else (reading["from_ms"] >= start)
                )
            previous = max(t["to_ms"] for t in members.values())
        truth = {
            pid for i, pid, _, _ in rows if phase != "before" and i % 10 not in (0, 9)
        }
        choices = {}
        for mode in MODES:
            payload = reads[mode]["row"]
            require(
                payload["mode"] == mode
                and payload["calls"] == (100 if mode == "single" else 1)
            )
            require(payload["bytes"] > 0 and payload["elapsed_us"] > 0)
            select = shortlist(watches, [payload["values"]])
            picked = set(select["confirm_cart"])
            choices[mode] = {
                "right": len(picked & truth),
                "missed": len(truth - picked),
                "extra": len(picked - truth),
                "unknown": len(select["unknown"]),
                "rows": len(payload["values"]),
                "requests": payload["calls"],
                "body_bytes": payload["bytes"],
                "dispatch_ms": round(payload["elapsed_us"] / 1000, 2),
            }
        scores = 0
        for i in SAMPLES:
            quote = carts[str(i)]["row"]
            ok = (
                quote["status"] == "ready"
                and quote["sku"] == sku(i)
                and quote["currency"] == "KRW"
                and quote["total"] <= 98000
            )
            require(ok == (rows[i - 1][1] in truth))
            scores += int(ok)
        result[phase] = {
            "expected": len(truth),
            "sampled_eligible": scores,
            "methods": choices,
        }
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(summary(json.loads(REPORT.read_bytes())), indent=1))


if __name__ == "__main__":
    main()

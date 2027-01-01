"""Independent Store API carts behind a finite service pool, with an actual fee change."""

import argparse
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Lock

from tools import store_clock as clock
from tools.sale_times import require

from . import counter_woo as lab

REPORT = lab.REPORT.with_name("stream-woo.json")
WINDOW = 6000
TRIALS = [
    (1, 0, False),
    (10, 0, False),
    (50, 0, False),
    (100, 0, False),
    (100, 5000, False),
    (10, 0, True),
    (10, 2000, True),
]


EXTRA = [
    (100, 5000, False, 4, False),
    (100, 0, False, 4, False),
    (100, 0, False, 4, True),
    (100, 0, False, 1, True),
    (100, 0, False, 2, True),
    (100, 0, False, 4, True),
    (10, 2000, False, 4, False),
    (10, 0, False, 4, False),
    (10, 2000, True, 4, False),
    (10, 0, True, 4, False),
]


def ms():
    return time.monotonic_ns() // 1000000


def cohort(f, pool, n, spread, retry, stop=False):
    require(f("cart:11")["total"] == 102200)
    require(f("packing:off") == {"fee": 0})
    at = clock.millis()
    start = ms()
    lock = Lock()
    tokens = set()

    def elapsed():
        return ms() - start

    def close():
        time.sleep(max(0, (WINDOW - elapsed()) / 1000))
        began = elapsed()
        require(f("packing:on") == {"fee": 2200})
        return [began, elapsed()]

    def visit(k, issued, lost):
        began = elapsed()
        if stop and began >= WINDOW:
            return {"device": k, "issued": issued, "began": began, "skipped": True}
        response = []
        request = []
        codes = []
        marks = []

        def fetch(path, token, payload):
            code, key, body = f(
                ("rest", "POST" if payload else "GET", path, token, payload)
            )
            if token is None:
                with lock:
                    require(key and key not in tokens)
                    tokens.add(key)
            raw = clock.compact(body)
            response.append(len(raw))
            request.append(len(clock.compact(payload)) if payload else 0)
            marks.append(elapsed())
            codes.append(code)
            return raw, key

        values = clock.fresh(
            fetch, {"item": [11, "LEAD-B", 100000], "postal": "04524"}, lambda: None
        )
        return {
            "device": k,
            "issued": issued,
            "began": began,
            "returned": marks,
            "done": elapsed(),
            "codes": codes,
            "values": values,
            "lost": lost,
            "sent": request,
            "received": response,
        }

    def wave(delay, lost):
        jobs = []
        epoch = elapsed()
        for k in range(n):
            offset = epoch + round(k * delay / (n - 1)) if n > 1 else epoch
            if delay:
                time.sleep(max(0, (offset - elapsed()) / 1000))
            jobs.append(pool.submit(visit, k, elapsed(), lost))
        return [j.result() for j in jobs]

    with ThreadPoolExecutor(max_workers=1) as timer:
        finish = timer.submit(close)
        visits = wave(0 if retry else spread, retry)
        if retry:
            visits += wave(spread, False)
        cutoff = finish.result()
    require(f("cart:11")["total"] == 102200)
    return {
        "devices": n,
        "spread_ms": spread,
        "retry": retry,
        "at": at,
        "close": cutoff,
        "unique": len(tokens),
        "visits": visits,
    }


def measure(first=None):
    extra = first is not None
    data = {"window_ms": WINDOW, "workers": 4, "cases": []}
    if extra:
        data = first
        require(len(data["cases"]) == len(TRIALS))
    # The first shop reused its four workers. The second varied pool sizes.
    with (
        lab.fixture() as f,
        nullcontext() if extra else ThreadPoolExecutor(max_workers=4) as shared,
    ):
        for s in ("before", "sale", "shipping"):
            row = f(s)
        require(row["items"]["11"]["total"] == 100000)
        require(f("packing:on") == {"fee": 2200})
        jobs = EXTRA if extra else [(*s, 4, False) for s in TRIALS]
        for n, spread, retry, workers, stop in jobs:
            with (
                ThreadPoolExecutor(max_workers=workers)
                if extra
                else nullcontext(shared)
            ) as pool:
                case = cohort(f, pool, n, spread, retry, stop)
            case["workers"] = workers
            case["stop"] = stop
            data["cases"].append(case)
            print(
                n,
                spread,
                retry,
                case["close"],
                max(v.get("done", 0) for v in case["visits"]),
                sum(
                    not v.get("skipped") and not v["lost"] and v["done"] < WINDOW
                    for v in case["visits"]
                ),
                flush=True,
            )

    return data


def summarize(case):
    visits = case["visits"]
    n = case["devices"]
    rows = []
    for j, v in enumerate(visits):
        require(v["device"] == j % n and 0 <= v["issued"] <= v["began"])
        if v.get("skipped"):
            require(
                case["stop"]
                and v["began"] >= WINDOW
                and set(v) == {"skipped", "device", "issued", "began"}
            )
            continue
        require(
            v["codes"] == [200, 200, 201] and v["lost"] == (case["retry"] and j < n)
        )
        require(v["values"] in ([97500, 2500, 0, 100000], [97500, 2500, 2200, 102200]))
        require(
            v["sent"] == [0, 152, 22]
            and len(v["received"]) == len(v["returned"]) == 3
            and min(v["received"]) > 0
        )
        marks = [v["began"], *v["returned"], v["done"]]
        require(marks == sorted(marks))
        if v["done"] < WINDOW:
            require(v["values"][-1] == 100000)
        if v["began"] > case["close"][1]:
            require(v["values"][-1] == 102200)
        if case.get("stop"):
            require(v["began"] < WINDOW)
        rows.append(v)
    require(len(rows) == case["unique"] and len(visits) == n * (1 + case["retry"]))
    if case["retry"]:
        require(max(v["done"] for v in rows[:n]) <= min(v["issued"] for v in rows[n:]))
    active = [v for v in rows if not v["lost"]]
    ordered = sorted(v["began"] - v["issued"] for v in active)
    return {
        "workers": case.get("workers", 4),
        "devices": n,
        "spread": case["spread_ms"],
        "retry": case["retry"],
        "verified": [
            sum(v["done"] < ms and v["values"][-1] == 100000 for v in active)
            for ms in (1000, 3000, 6000)
        ],
        "late_low": sum(
            v["done"] >= WINDOW and v["values"][-1] == 100000 for v in active
        ),
        "late_high": sum(v["values"][-1] == 102200 for v in active),
        "wait_p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "finish": max(v["done"] for v in active),
        "not_started": len(visits) - len(rows),
        "calls": len(rows) * 3,
        "sent": sum(sum(v["sent"]) for v in rows),
        "received": sum(sum(v["received"]) for v in rows),
    }


def grade(data):
    layout = [(*x, 4, False) for x in TRIALS] + EXTRA
    require(data["window_ms"] == WINDOW and data["workers"] == 4)
    results = []
    for r, expected in zip(data["cases"], layout, strict=True):
        require(
            (
                r["devices"],
                r["spread_ms"],
                r["retry"],
                r.get("workers", 4),
                r.get("stop", False),
            )
            == expected
        )
        require(WINDOW <= r["close"][0] <= r["close"][1])
        results.append(summarize(r))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        report = measure(measure())
        grade(report)
        REPORT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    for row in grade(json.loads(REPORT.read_bytes())):
        print(*row.values())

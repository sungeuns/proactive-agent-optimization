"""Compare real local Wake clients with a missing notification and a preserved source."""

import argparse
import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_catch_scout as scout
from tools.sale_times import unique

from .catch_kit import scout_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

w, wire = scout.wake, scout.wire
now, millis = time.monotonic, w.millis
PLAN = ROOT / "research/catch-scout-trial-plan.ko.md"
FILE = ROOT / "results/measured/catch-scout-trial.json"
INITIAL_SHA = "88c04187bfdb09c167b69ebf6ef429b63df4b95108175711a278104d50566800"
INITIAL_CODE = "698ffff94ef891818f5fd0d72d92657bd7c9975676435aa5614bdaec124b8eb7"
REPEAT = FILE.with_name("catch-scout-repeat.json")
REPEAT_SHA = "ee83e12a7205e5abb50c75e9fd0de68ca6f5fc0c52ca0a1caa0b9d95871e896a"
REPEAT_CODE = "f8718b596aafbd5a147f28c8904d0e401e8021e66139666d9ab486d17e3c5ed0"
FIRST_APP = "115f9dc5149481465df4f05bf8120fb5fbbfd4a275f081cf99a496707384a690"
FINAL = FILE.with_name("catch-scout-batch.json")
PIN = "4cb8a89c62eb678f57a23a62ad9d52d32b23421fbef5176e573e7336d865424f"
SERIES = "Shop"
ARMS = ("wake", "fast", "scout", "local")
CASES = [
    [kind, offset]
    for _ in range(2)
    for kind in ("signal", "lost")
    for offset in (50, 750)
] + [["above", 50], ["withdraw", 50], ["idle", 0]]


def sources():
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "app": digest(scout_app()),
        "plan": digest(PLAN.read_bytes()),
        "code": digest(code.replace(marker, b'PIN = ""')),
    }


def pause(until):
    time.sleep(max(0, until - now()))


def ignore(client):
    wait = client.wait

    def discard(deadline):
        while wait(deadline):
            pass
        return False

    client.wait = discard


def counts(client):
    if isinstance(client, scout.Guard):
        stats = client.stats.copy()
        client = client.client
    else:
        stats = {"probes": 0, "direct": 0, "changes": 0}
    return stats | (
        client.stats.copy()
        if client
        else {
            "metadata": 0,
            "journals": 0,
            "sent_bytes": 0,
            "received_bytes": 0,
            "signals": 0,
        }
    )


def run_case(root, app, kind, offset):
    idle = kind == "idle"
    public = root / "prices"
    watch = {
        "series": SERIES,
        "sku": "BOOK",
        "cap": 100000,
        "stop": millis() // 1000 + 90,
    }
    for arm in ARMS:
        w.device.handle(root / arm, ["arm", millis()], watch)
    prices = {"BOOK": 120000}
    if idle:
        prices.update({f"ITEM{i:04d}": 80000 + i for i in range(1999)})
    time.sleep((1020 - millis() % 1000) / 1000)
    first = w.post(SERIES, public, prices)
    with ExitStack() as stack:

        def session(arm):
            client = None
            if arm != "local":
                client = stack.enter_context(
                    wire.connect(
                        SERIES, public, now() + 4, app=app, subscribe=arm != "fast"
                    )
                )
                if arm == "fast":
                    client.wait = lambda until: pause(
                        min(now() + scout.INTERVAL, until)
                    )
                elif kind == "lost":
                    ignore(client)
            if arm in ("scout", "local"):
                return scout.Guard(SERIES, public, client)
            return client

        clients = {arm: session(arm) for arm in ARMS}
        start = now()
        target = (first["end"] + 1) * 1000 + offset
        until = start + (30 if idle else (target - millis()) / 1000 + 1.6)
        ready = {arm: threading.Event() for arm in ARMS}

        def run(arm):
            events = []
            client = clients[arm]

            def report(row):
                events.append({"at": millis(), "event": row, "counts": counts(client)})
                ready[arm].set()

            run_session = (
                scout.session if isinstance(client, scout.Guard) else w.session
            )
            run_session(client, {0: root / arm}, until, report)
            return {
                "events": events,
                "counts": counts(client),
                "elapsed_ms": round((now() - start) * 1000),
            }

        with ThreadPoolExecutor(len(ARMS)) as pool:
            work = {arm: pool.submit(run, arm) for arm in ARMS}
            need(all(event.wait(2) for event in ready.values()))
            saved = None
            if not idle:
                if kind == "withdraw":
                    for arm in ARMS:
                        w.device.handle(root / arm, ["withdraw"])
                need(millis() < target)
                time.sleep(max(0, (target - millis()) / 1000))
                saved = w.post(
                    SERIES, public, {"BOOK": 110000 if kind == "above" else 99000}
                )
            return {
                "case": [kind, offset],
                "first": first,
                "saved": saved,
                "products": len(prices),
                "arms": {arm: job.result() for arm, job in work.items()},
            }


def audit(cases):
    exact([row["case"] for row in cases], CASES)
    result = {}
    for arm in ARMS:
        summary = {
            "lost": [],
            "signal": [],
            "false": 0,
            "delays": [],
            "notices_lost": 0,
        }
        for row in cases:
            kind, offset = row["case"]
            first = row["first"]
            run = row["arms"][arm]
            events = run["events"]
            costs = run["counts"]
            opening = events[0]["counts"]
            need(
                all(
                    type(n) is int and n >= opening[key] >= 0
                    for key, n in costs.items()
                )
            )
            need(row["products"] == (2000 if kind == "idle" else 1))
            exact(
                events[0]["event"],
                {"status": "synced", "end": first["end"], "remaining": 1},
            )
            need(all(e["at"] >= first["observed_ms"] for e in events))
            need(0 <= first["observed_ms"] - 1000 * first["end"] < 1000)
            if arm == "local":
                need(
                    costs["metadata"]
                    == costs["signals"]
                    == costs["sent_bytes"]
                    == costs["received_bytes"]
                    == 0
                )
            if arm == "fast":
                need(costs["signals"] == 0)
            if kind == "idle":
                need(
                    row["saved"] is None
                    and run["elapsed_ms"] >= 29999
                    and len(events) == 1
                )
                summary["idle"] = costs | {
                    "wire": costs["sent_bytes"] + costs["received_bytes"],
                    "extra_metadata": costs["metadata"] - opening["metadata"],
                    "extra_wire": sum(
                        costs[k] - opening[k] for k in ("sent_bytes", "received_bytes")
                    ),
                }
                continue
            saved = row["saved"]
            t = saved["observed_ms"]
            need(
                events[0]["at"] <= t
                and saved["end"] == first["end"] + 1
                and offset <= t - saved["end"] * 1000 < 1000
            )
            claims = [
                e["event"]["claimed_ms"]
                for e in events
                if e["event"]["status"] == "fetch"
            ]
            need(
                len(claims) <= 1
                and all(t <= c < saved["end"] * 1000 + 1370 for c in claims)
            )
            if kind in ("signal", "lost"):
                summary[kind].append(len(claims))
                summary["delays"].extend(c - t for c in claims)
                if kind == "lost":
                    summary["notices_lost"] += costs["signals"]
            else:
                summary["false"] += len(claims)
        result[arm] = summary
    return result


def check(doc, earlier_code=None):
    expected = sources()
    if earlier_code:
        expected.update(app=FIRST_APP, code=earlier_code)
    exact(doc["sources"], expected)
    exact(doc["summary"], audit(doc["cases"]))
    return doc


def measure():
    inputs = sources()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp).resolve() / "Scout.pyz"
        app.write_bytes(scout_app())
        for index, case in enumerate(CASES):
            root = app.parent / str(index)
            root.mkdir()
            rows.append(run_case(root, app, *case))
            print(index, case, flush=True)
    return check({"sources": inputs, "cases": rows, "summary": audit(rows)})


def read(path=FINAL):
    # The first two runs precede the per-watch freshness check. Audit all receipts.
    sha, code = {
        FILE: (INITIAL_SHA, INITIAL_CODE),
        REPEAT: (REPEAT_SHA, REPEAT_CODE),
        FINAL: (PIN, None),
    }[path]
    raw = path.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == sha and canonical(doc) == raw)
    return check(doc, code)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    for prior in (FILE, REPEAT):
        print(prior.name, read(prior)["summary"]["scout"]["delays"])
    data = measure() if args.measure or args.replay else read()
    if args.measure:
        with FINAL.open("xb") as out:
            out.write(canonical(data))
        print(digest(FINAL.read_bytes()))
    print(data["summary"])

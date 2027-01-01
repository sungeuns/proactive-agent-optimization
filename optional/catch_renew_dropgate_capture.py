"""A single, concurrent store writer independent of asynchronous browser decisions."""

import json
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropgate_woo as woo

ROOT = woo.ROOT
HERE = ROOT / "artifacts/ow-dropgate"
JS = ROOT / "optional/catch_renew_dropgate_screen.cjs"
LIB = ROOT / "tools/offerwatch_renew_dropgate.js"
PLAN = ROOT / "research/catch-renew-dropgate-plan.ko.md"
HIGH = (120000, 1, 0)
LOW = (105000, 1, 0)
SOLD = (105000, 0, 0)
SCENES = {
    "sold": (LOW, SOLD),
    "feeHigh": (LOW, (105000, 1, 5001)),
    "feeEdge": (LOW, (105000, 1, 5000)),
    "cheaper": (LOW, (100000, 1, 0)),
    "unchanged": (LOW, LOW),
    "restock": (SOLD, LOW),
    "waive": ((105000, 1, 6000), LOW),
    "raise": (LOW, HIGH),
}
CAP = 110000
LEADS = (15, 40, 75)


def design(shop):
    cases = [(k, lead) for k in SCENES for lead in LEADS]
    random.Random(34811).shuffle(cases)
    if shop == 2:
        cases.reverse()
    for idx, (key, lead) in enumerate(cases, 1):
        for j, ((price, stock, fee), stage, hold) in enumerate(
            zip(
                (*SCENES[key], LOW, HIGH),
                ("start", "change", "recover", "close"),
                (375, 520, 380, 170),
                strict=True,
            )
        ):
            yield {
                "price": price,
                "stock": stock,
                "fee": fee,
                "lead": lead,
                "scene": key,
                "stage": stage,
                "hold": hold,
                "omit": j == LEADS.index(lead),
                "block": idx,
            }


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__).resolve(),
            JS,
            JS.with_name("catch_renew_dropgate_client.js"),
            LIB,
            PLAN,
        )
    }


def stamp():
    return time.time_ns() // 1000000


def capture(shop, cases=None):
    with (
        woo.shop() as merchant,
        subprocess.Popen(
            ["node", str(JS)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=ROOT,
        ) as proc,
        ThreadPoolExecutor(8) as pool,
    ):
        lock = threading.Lock()
        states = [merchant.read()]
        quotes = []
        workers = []

        def send(**v):
            with lock:
                proc.stdin.write(json.dumps(v, separators=(",", ":")) + "\n")
                proc.stdin.flush()

        def read():
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("browser exited early")
            return json.loads(line)

        def quote(task):
            start = stamp()
            q = merchant.quote()
            r = task | q | {"op": "cart", "start": start, "returned": stamp()}
            quotes.append(r)
            send(**r)

        def consume():
            while True:
                m = read()
                if m["op"] == "final":
                    return m
                if m["op"] != "quote":
                    raise ValueError("unexpected response")
                workers.append(pool.submit(quote, m))

        try:
            send(initial=states[0], cap=CAP)
            ready = read()["ready"]
            future = pool.submit(consume)
            for v in list(design(shop))[:cases]:
                version = states[-1]["version"] + 1
                start = stamp()
                send(op="start", version=version)
                change = pool.submit(
                    merchant.edit, v["price"], v["stock"], v["fee"], v["lead"]
                )
                alert = merchant.notice(timeout=5)
                notice = stamp()
                if not alert or alert["version"] != version:
                    raise ValueError("missing pre-notice")
                send(op="pending", version=version)
                row = change.result(timeout=10)
                returned = stamp()
                if row["version"] != version or row["pending"] != alert["pending"]:
                    raise ValueError("unmatched write")
                send(
                    op="save",
                    version=version,
                    stock=row["stock"],
                    html=row["html"],
                    omit=v["omit"],
                )
                states.append(
                    v | row | {"start": start, "notice": notice, "returned": returned}
                )
                if version % 8 == 0:
                    print(shop, version, len(quotes), flush=True)
                if future.done():
                    future.result()
                for w in workers:
                    if w.done():
                        w.result()
                time.sleep(v["hold"] / 1000)
            send(op="finish")
            result = future.result(timeout=20)
            send(op="close")
            proc.stdin.close()
            for w in workers:
                w.result(timeout=10)
            if proc.wait(timeout=10) != 0:
                raise RuntimeError("browser failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    if result["errors"] or not result["samples"]:
        raise ValueError(str(result["errors"][:3]))
    return result | {
        "ready": ready,
        "shop": shop,
        "states": states,
        "quotes": sorted(quotes, key=lambda q: q["id"]),
        "omitted": [s["version"] for s in states[1:] if s["omit"]],
    }


def keep(doc):
    raw = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    HERE.mkdir(exist_ok=True, parents=True)
    out = HERE / (sha256(raw).hexdigest() + ".json")
    with out.open("xb") as f:
        f.write(raw)
    print(out.name, flush=True)


def run():
    data = {"sources": sources(), "runs": []}
    for n in (1, 2):
        data["runs"].append(capture(n))
        if sources() != data["sources"]:
            raise ValueError("source drift")
        keep(data)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()

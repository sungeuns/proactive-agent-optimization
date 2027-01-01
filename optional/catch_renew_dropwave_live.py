"""Two disposable WooCommerce shops with independently waiting HTTP readers."""

import json
import subprocess
import sys
import time
from hashlib import sha256

from . import catch_renew_dropline_warm as warm

ROOT = warm.ROOT
JS = ROOT / "optional/catch_renew_dropwave_load.cjs"
LIB = ROOT / "tools/offerwatch_renew_dropwave.cjs"
PLAN = ROOT / "research/catch-renew-dropwave-plan.ko.md"
HERE = ROOT / "artifacts/ow-dropwave"
MODES = ("own", "merge", "keep100", "keep1000", "attach")
CASES = (
    (95000, 250),
    (95000, 500),
    (95000, 1200),
    (107000, 500),
    (114000, 500),
    (119000, 500),
    (119500, 500),
    (95000, 1500),
)
TERMS = "Lab/OW-D/1/KRW/guest-virtual-no-extras"


def sources():
    return warm.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, JS, LIB, ROOT / "optional/catch_renew_dropwave_live.py")
    }


def schedule(shop):
    cells = []
    for i, (price, duration) in enumerate(CASES):
        shift = i % len(MODES)
        for mode in MODES[shift:] + MODES[:shift]:
            cells.append(
                {
                    "case": i + 1,
                    "shop": shop,
                    "price": price,
                    "duration": duration,
                    "mode": mode,
                }
            )
    if shop == 2:
        cells.reverse()
    return [c | {"rev": i + 1 + (shop - 1) * len(cells)} for i, c in enumerate(cells)]


def stamp():
    return time.time_ns() // 1000000


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


def keep(data):
    raw = (encode(data) + "\n").encode()
    f = HERE / (sha256(raw).hexdigest() + ".json")
    with f.open("xb") as fp:
        fp.write(raw)
    print(f.name, flush=True)


def session(n, plan, merchant):
    rows = []
    with subprocess.Popen(
        ["node", str(JS)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
        cwd=ROOT,
    ) as proc:

        def send(data):
            proc.stdin.write(encode(data) + "\n")
            proc.stdin.flush()

        writes = 0
        try:
            send(plan)
            for line in proc.stdout:
                msg = json.loads(line)
                op = msg["op"]
                if op == "finish":
                    if len(rows) != len(plan) or writes != 0:
                        raise ValueError("Incomplete run")
                    break
                conf = plan[len(rows)]
                if op == "run":
                    item = msg["run"]
                    if writes != 2 or any(item[k] != v for k, v in conf.items()):
                        raise ValueError("Inconsistent schedule")
                    writes = 0
                    rows.append(item)
                    hits = sum(y["status"] == "ok" for y in item["readers"])
                    print(
                        n,
                        conf["rev"],
                        conf["case"],
                        conf["mode"],
                        hits,
                        len(item["quotes"]),
                        flush=True,
                    )
                    continue
                start = stamp()
                if op == "save":
                    price = (conf["price"], 120000)[writes]
                    if msg["amount"] != price:
                        raise ValueError("Unexpected price")
                    row = merchant.edit(price)
                    writes += 1
                elif op == "quote" and writes == 1:
                    row = merchant.quote()
                else:
                    raise ValueError("Unknown request")
                send(row | {"start": start, "returned": stamp()})
            else:
                raise RuntimeError("local HTTP worker ended early")
            proc.stdin.close()
            if proc.wait(timeout=8):
                raise RuntimeError("local HTTP worker failure")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    return rows


def capture():
    HERE.mkdir(exist_ok=True, parents=True)
    data = {
        "sources": sources(),
        "runs": [],
        "boot": [],
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
    }
    for shop in (1, 2):
        before = stamp()
        with warm.shop() as lab:
            ready = stamp()
            initial = lab.edit(120000)
            data["boot"].append({"before": before, "ready": ready, "initial": initial})
            data["runs"].extend(session(shop, schedule(shop), lab))
        if data["sources"] != sources():
            raise ValueError("Source change")
        keep(data)
    return data


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    capture()

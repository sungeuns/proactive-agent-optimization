"""Time the same SKU approvals over real HTTP with actual guest carts in two temporary stores."""

import argparse
import hashlib
import json
import os
import select
import shutil
import subprocess
import time
from pathlib import Path

from tools.sale_times import require, unique

from . import tray_store as lab

PLAN = lab.OUT.parents[2] / "research/tray-wire-plan.ko.md"
OUT = lab.OUT.with_name("tray-wire.json")
PIN = "f5c3de143cc087aa60f6cc7f05362658ea2459531b7618b8464806e28b2e6d95"
ORDER = ("five", "all", "changed")
CAPS = (1, 5, 25)


def run(ask, initial, current, count, cap, changed, *, screen=False, lead=None):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    items = lab.SKUS[:count]
    obj = {"initial": initial, "current": current, "items": items, "batchSize": cap}
    env = {"LANG": "C.UTF-8"}
    script = Path(__file__).with_suffix(".cjs")
    if screen:
        script = script.with_name("tray_display.cjs")
        env.update(
            {
                k: os.environ[k]
                for k in ("HOME", "PATH", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH")
                if k in os.environ
            }
        )
        if lead:
            obj["firstBatchSize"] = lead
    durations = []
    with subprocess.Popen(
        [node, script, "--lab"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:

            def send(payload):
                proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
                proc.stdin.flush()

            send(obj)
            offset = 0
            while True:
                require(select.select([proc.stdout], [], [], 24)[0])
                line = proc.stdout.readline()
                require(line, "local buyer exited")
                msg = json.loads(line, object_pairs_hook=unique)
                if list(msg) == ["record"]:
                    require(offset == count)
                    proc.stdin.close()
                    require(proc.wait(timeout=4) == 0)
                    result = msg["record"]
                    result["timing"]["storeMs"] = durations
                    return result
                require(
                    list(msg) == ["skus"]
                    and msg["skus"]
                    == list(
                        items[offset : offset + (lead if lead and not offset else cap)]
                    )
                )
                start = time.monotonic_ns()
                rows = lab.quote(ask, msg["skus"])
                durations.append(round((time.monotonic_ns() - start) / 1000000, 3))
                for i, row in enumerate(rows, offset):
                    price = lab.PRICES[i]
                    require(
                        row
                        == [
                            items[i],
                            str(price),
                            str(price + (6000 if changed else 3000)),
                        ]
                    )
                offset += len(rows)
                send(rows)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def capture(reverse):
    with lab.store() as (ask, ids, cli):
        # Preserve the full 25-row public catalog even for a five-item device.
        numbers = [ids[i] for i in lab.SKUS]
        initial = cli(numbers)
        lab.set_sale(ask)
        current = cli(numbers)
        require(all(p["prices"]["price"] == "110000" for p in initial["products"]))
        data = {"versions": ask("versions"), "cases": [], "reverse": reverse}
        for kind in ORDER[::-1] if reverse else ORDER:
            changed = kind == "changed"
            lab.set_sale(ask, fee=6000 if changed else 3000)
            count = 5 if kind == "five" else 25
            for cap in CAPS[::-1] if reverse else CAPS:
                r = run(ask, initial, current, count, cap, changed)
                print(
                    reverse,
                    kind,
                    cap,
                    r["total"],
                    len(r["reports"]),
                    r["timing"]["elapsedMs"],
                    flush=True,
                )
                data["cases"].append({"kind": kind, **r})
        data["orders"] = ask("orders")["count"]
    return data


def transfer(r, changed):
    """The wire and display trials use the same pinned 25-item catalog."""
    timing = r["timing"]
    periods = timing["storeMs"]
    require(r["loss"] == "none" and r["retry"] is False)
    require((r["publicRequest"], r["publicResponse"]) == (227, 1188))
    require(0 < len(periods) == len(r["wire"]) == len(r["checks"]))
    require(all(type(v) in (int, float) and v > 0 for v in periods))
    require(type(timing["elapsedMs"]) is int and 0 < timing["elapsedMs"] < 14000)
    require(sum(periods) <= timing["elapsedMs"] + 1)
    first, last = timing["firstMs"], timing["lastMs"]
    if changed:
        require(first is None and last is None)
    else:
        require(type(first) is int and type(last) is int)
        require(0 < first <= last <= timing["elapsedMs"])
        require(periods[0] <= first + 1 and sum(periods) <= last + 1)
    total = 0
    price = dict(zip(lab.SKUS, lab.PRICES, strict=True))
    for i, ((_, items), x) in enumerate(zip(r["checks"], r["wire"], strict=True)):
        require(x["count"] == len(items) and x["reuse"] is bool(i))
        prices = [
            [s, str(price[s]), str(price[s] + (6000 if changed else 3000))]
            for s in items
        ]
        tag = "x" * 22
        for key, part, base, body in (
            ("request", "sent", 122, ["cart-1", tag, items]),
            ("response", "received", 187, ["cart-1", tag, 1800000000000, prices]),
        ):
            n = len(json.dumps(body, separators=(",", ":")).encode())
            require(x[part] == n and x[key] == base + len(str(n)) + n)
            total += x[key]
    require(
        total == r["privateBytes"]
        and r["total"] == total + r["publicRequest"] + r["publicResponse"]
    )


def check(data):
    require(data["plan"] == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(len(data["stores"]) == 2)
    previous = {}
    for reverse, shop in zip([False, True], data["stores"], strict=True):
        require(shop["orders"] == 0 and shop["reverse"] is reverse)
        cases = [(k, cap) for k in ORDER for cap in CAPS]
        for (k, cap), r in zip(
            cases[::-1] if reverse else cases, shop["cases"], strict=True
        ):
            count = 5 if k == "five" else 25
            require(
                r["kind"] == k and r["batchSize"] == cap and r["cartCount"] == count
            )
            require(r["loss"] == "none" and not r["retry"])
            require(
                r["checks"]
                == [
                    [1, list(lab.SKUS[i : min(i + cap, count)])]
                    for i in range(0, count, cap)
                ]
            )
            expect = (
                []
                if k == "changed"
                else [
                    [1, item, str(price + 3000)]
                    for item, price in zip(
                        lab.SKUS[:count], lab.PRICES[:count], strict=True
                    )
                ]
            )
            require(r["reports"] == expect)
            transfer(r, k == "changed")
            stable = {key: v for key, v in r.items() if key != "timing"}
            require(previous.setdefault((k, cap), stable) == stable)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        record = check(
            {
                "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
                "stores": [capture(x) for x in (False, True)],
            }
        )
        with OUT.open("x") as f:
            json.dump(record, f, separators=(",", ":"))
            f.write("\n")
    raw = OUT.read_bytes()
    pin = hashlib.sha256(raw).hexdigest()
    require(args.capture or pin == PIN)
    check(json.loads(raw, object_pairs_hook=unique))
    print(pin)


if __name__ == "__main__":
    main()

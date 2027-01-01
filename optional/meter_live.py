"""Collect policy-only changes and calibrated local screens with fresh Woo carts."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import bounds_store as store
from . import meter_probe
from .postage_store import worker

HERE = Path(__file__)
OUT = store.OUT.with_name("meter-live.json")
REPEAT = OUT.with_name("meter-repeat.json")
PINS = [
    "4fcfff2db8acd892d0a6aa619940931f1e7296bd609caa3c881701419165a288",
    "b2cd394fe9435d6bde490860698c9d8765ac8903d261fa2106e1bc3f0091050e",
]
TTL = 2400
STEPS = 10


def terms(panel, step):
    fee = 6 if panel == "A" else (6, 6, 6, 4, 4, 6, 3, 3, 5, 6)[step]
    minimum = (
        100 if panel == "B" else (100, 100, 100, 97, 97, 100, 96, 96, 95, 100)[step]
    )
    return {"cost": fee * 1000, "threshold": minimum * 1000}


def items(panel, step):
    return [
        {
            "sku": panel + str(i),
            "price": 1000 * (110 if step in (0, 9) else p),
            "stock": not (i == 3 and step in ((4, 5) if panel == "A" else (6,))),
        }
        for i, p in enumerate([97, 96, 95, 97, 98])
    ]


def capture():
    clock = store.clock
    with (
        meter_probe.store() as (ask, ids, cli),
        worker(HERE.with_suffix(".cjs")) as call,
        ThreadPoolExecutor(5) as pool,
    ):
        data = {
            "versions": ask("versions"),
            "screen": call("open", baseline="UTC", ttl=TTL),
            "scenes": {},
        }
        for panel in ("A", "B"):
            series = data["scenes"][panel] = []
            for step in range(STEPS):
                if series:
                    time.sleep(max(0, (series[-1]["deadline"] + 5 - clock()) / 1000))
                batch = items(panel, step)
                actual = ask("terms", **terms(panel, step))
                require(ask("pwindow", items=batch, write=True) == {"saved": 5})
                public = ask("bounds", panel=panel)
                start = clock()
                meter = cli([ids[x["sku"]] for x in batch])
                require(meter["products"] == public["products"])
                require(
                    actual["fee"] == meter["fee"]
                    and actual["minimum"] == meter["threshold"]
                )
                r = {
                    "step": step,
                    "begin": start,
                    "observedAt": start,
                    "deadline": start + TTL,
                    "meter": meter,
                    "html": public["html"],
                }
                if not step:
                    require(call("register", prior=r))
                r["now"] = clock()
                r["decision"] = call("plan", current=r)
                r["planned"] = clock()
                requests = {
                    x["sku"]: pool.submit(ask, "rest", id=ids[x["sku"]]) for x in batch
                }
                r["carts"] = {sku: q.result() for sku, q in requests.items()}
                r["cartMs"] = clock()
                r["screen"] = call(
                    "show",
                    carts={"rows": r["carts"], "at": r["cartMs"]},
                    elapsed=r["cartMs"] - r["now"],
                )
                r["cleared"] = clock()
                require(r["cleared"] < r["deadline"])
                print(
                    panel,
                    step,
                    r["planned"] - start,
                    r["cartMs"] - start,
                    r["deadline"] - r["cleared"],
                    flush=True,
                )
                series.append(r)
        data["network"] = call("finish")
        data["orders"] = ask("orders")["count"]
        return data


def validate(data):
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["network"] == 0
        and data["orders"] == 0
    )
    require(list(data["scenes"]) == ["A", "B"])
    for panel, series in data["scenes"].items():
        require(len(series) == STEPS)
        for i, r in enumerate(series):
            require(
                r["step"] == i
                and r["observedAt"] == r["begin"] == r["deadline"] - TTL
                and r["begin"]
                <= r["now"]
                <= r["planned"]
                <= r["cartMs"]
                <= r["cleared"]
                < r["deadline"]
            )
            require(not i or r["begin"] >= series[i - 1]["deadline"])
            policy = terms(panel, i)
            s = r["meter"]
            require(
                s["fee"] == policy["cost"] and s["threshold"] == policy["threshold"]
            )
            for item, p in zip(items(panel, i), s["products"], strict=True):
                sku = item["sku"]
                require(
                    p["sku"] == sku
                    and p["prices"]["price"] == str(item["price"])
                    and p["is_in_stock"] == item["stock"]
                )
                c = r["carts"][sku]
                if not item["stock"]:
                    require(c["status"] == "unavailable")
                    continue
                fee = s["fee"] * int(item["price"] < s["threshold"])
                require(
                    c
                    == {
                        "status": "ready",
                        "sku": sku,
                        "currency": "KRW",
                        "decimals": 0,
                        "count": 1,
                        "coupon_applied": False,
                        "shipping": fee,
                        "discount": 0,
                        "tax": 0,
                        "total": item["price"] + fee,
                    }
                )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", choices=("live", "repeat"))
    args = p.parse_args()
    for path, pin, run in zip((OUT, REPEAT), PINS, ("live", "repeat"), strict=True):
        if args.capture and args.capture != run:
            continue
        if args.capture:
            require(not path.exists())
            data = capture()
            validate(data)
            with path.open("xb") as f:
                f.write((json.dumps(data, separators=(",", ":")) + "\n").encode())
        raw = path.read_bytes()
        print(path.name, sha256(raw).hexdigest())
        if not args.capture:
            require(sha256(raw).hexdigest() == pin)
        validate(json.loads(raw))


if __name__ == "__main__":
    main()

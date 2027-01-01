"""Two isolated WooCommerce price series, fresh receipts and Chromium frames."""

import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import voucher_store as lab
from .postage_store import worker
from .relaytime_live import clock_ms

SCRIPT = Path(__file__).with_suffix(".cjs")
OUT = lab.ROOT / "results/measured/pricewindow-live.json"
PIN = "3e3eda51ca3a5468fd7a3c5d12ffd7898b7df67c9449c8c4d572bb4c462835e4"
REPEAT = OUT.with_name("pricewindow-repeat.json")
REPEAT_PIN = "35d173dc1fe2bc1de84da33419afc6a6c909cb6561a3a9572ee0e885f878891d"
PRICES = {
    "A": [
        [96, 96, 110, 110],
        [94, 96, 97, 110],
        [97, 110, 110, 110],
        [110, 110, 95, 95],
        [96, 96, 110, 110],
    ],
    "B": [
        [110, 105, 110, 110],
        [98, 98, 98, 98],
        [96, 96, 96, 110],
        [110, 100, 100, 100],
        [99, 99, 97, 97],
    ],
}
PERIOD = 3000


def items(panel, step):
    return [
        {
            "sku": panel + str(i),
            "price": (110, *line, 110)[step] * 1000,
            "stock": not (panel == "A" and i == 4 and step == 1),
        }
        for i, line in enumerate(PRICES[panel])
    ]


def validate(data, *, products=items, rates=None, steps=6):
    require(data["orders"] == 0 and data["network"] == 0)
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and list(data["scenes"]) == list(PRICES)
    )
    for key, series in data["scenes"].items():
        require(len(series) == steps)
        for step, r in enumerate(series):
            require(r["step"] == step and r["deadline"] == r["begin"] + PERIOD)
            if step:
                require(r["begin"] >= series[step - 1]["deadline"])
            require(
                r["begin"]
                <= r["observedAt"]
                <= r["now"]
                <= r["planned"]
                <= r["cartMs"]
                <= r["cleared"]
            )
            require(r["cleared"] < r["deadline"])
            fee = rates[key][step] if rates else 3000
            if rates:
                require(
                    r["terms"]
                    == {"fee": fee, "minimum": 100000, "before_coupon": False}
                )
            for row, base in zip(r["rows"], products(key, step), strict=True):
                sku = base["sku"]
                price = base["price"]
                require(
                    row["id"] == sku
                    and row["price"] == str(price)
                    and row["stock"] == base["stock"]
                )
                require(row["sale"] == (sku != "B2" and price < 110000))
                cart = r["carts"][sku]
                if not base["stock"]:
                    require(cart["status"] == "unavailable")
                    continue
                require(
                    cart
                    == {
                        "status": "ready",
                        "sku": sku,
                        "currency": "KRW",
                        "decimals": 0,
                        "count": 1,
                        "coupon_applied": False,
                        "shipping": fee * int(price < 100000),
                        "discount": 0,
                        "tax": 0,
                        "total": price + fee * int(price < 100000),
                    }
                )
    return data


def capture(*, products=items, rates=None, script=SCRIPT, steps=6):
    hook = """if ($role==='pwindow') {{
    require {};
    exit(1);
}}
""".format(json.dumps(str(SCRIPT.with_suffix(".php"))))
    with (
        patch.object(lab, "HOOK", hook + lab.HOOK),
        lab.lab() as ask,
        worker(script) as call,
        ThreadPoolExecutor(5) as pool,
    ):
        ids = ask(
            "seed",
            items=products("A", 0) + products("B", 0),
            cost=3000,
            threshold=100000,
        )["ids"]
        result = {
            "versions": ask("versions"),
            "screen": call("open", baseline="UTC", ttl=2000),
            "scenes": {},
        }
        for key in PRICES:
            series = []
            result["scenes"][key] = series
            for step in range(steps):
                if series:
                    time.sleep(
                        max(0, (series[-1]["deadline"] + 10 - clock_ms()) / 1000)
                    )
                batch = products(key, step)
                start = clock_ms()
                if rates:
                    terms = ask("terms", cost=rates[key][step], threshold=100000)
                require(ask("pwindow", items=batch, write=True) == {"saved": 5})
                rows = ask("pwindow", items=batch, write=False)
                observed = clock_ms()
                r = {
                    "step": step,
                    "begin": start,
                    "observedAt": observed,
                    "deadline": start + PERIOD,
                    "rows": rows,
                }
                if rates:
                    r["terms"] = terms
                if not step:
                    require(call("register", prior=r) is True)
                r["now"] = clock_ms()
                decision = call("plan", current=r)
                planned = clock_ms()
                jobs = {
                    x["id"]: pool.submit(ask, "rest", id=ids[x["id"]]) for x in rows
                }
                carts = {sku: job.result() for sku, job in jobs.items()}
                cart_ms = clock_ms()
                screen = call(
                    "show",
                    carts={"rows": carts, "at": cart_ms},
                    elapsed=cart_ms - r["now"],
                )
                cleared = clock_ms()
                print(
                    key,
                    step,
                    observed - start,
                    cart_ms - start,
                    cleared - start,
                    sum(bool(d) for d in decision),
                    flush=True,
                )
                series.append(
                    {
                        **r,
                        "decision": decision,
                        "planned": planned,
                        "carts": carts,
                        "cartMs": cart_ms,
                        "cleared": cleared,
                        "screen": screen,
                    }
                )
        result["network"] = call("finish")
        result["orders"] = ask("orders")["count"]
        return validate(result, products=products, rates=rates, steps=steps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = capture()
        subprocess.run(
            ["node", SCRIPT, "--pipe"], input=json.dumps(data).encode(), check=True
        )
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
                f.write("\n")
    for path, pin in ((OUT, PIN), (REPEAT, REPEAT_PIN)):
        raw = path.read_bytes()
        print(path.name, sha256(raw).hexdigest())
        require(sha256(raw).hexdigest() == pin)
        validate(json.loads(raw))


if __name__ == "__main__":
    main()

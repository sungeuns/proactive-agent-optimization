"""Real coupon expiration, three guest checks, and offline Chromium display probes."""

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

SCRIPT = Path(__file__).with_suffix(".cjs")
OUT = lab.ROOT / "results/measured/relaytime-live.json"
PIN = "d398d4120c9edb7e6dbddaebfe0ee7d59a1d7e1fa9d3d191d717537e126afca3"
STEPS = (0, 3, 5, 10)
CASES = ("early", "loss", "restricted")


def validate(data):
    require(data["orders"] == 0 and data["network"] == 0)
    require(data["versions"]["woocommerce"] == "11.4.1")
    require(tuple(data["scenes"]) == CASES)
    for case, s in data["scenes"].items():
        info = s["terms"]
        t = info["registered"]
        require(
            info["rules"] == {"minimum": 100000, "fee": 3000, "before_coupon": False}
        )
        require(
            info["offers"]
            == [
                {"id": k, "amount": str(d), "start": t, "end": t + e}
                for k, d, e in [
                    ("A", 2000 if case == "loss" else 5000, 5),
                    ("B", 1000, 10),
                ]
            ]
        )
        require(len(s["checks"]) == 4)
        for delay, row in zip(STEPS, s["checks"], strict=True):
            require(row["now"] == t + delay and row["ms"] // 1000 == row["now"])
            require(row["ms"] <= row["planMs"] <= row["cartMs"] <= row["clearMs"])
            carts = row["carts"]
            lab.cart(carts["plain"], 0, 0, 101000)
            for key, deadline, amount in [
                ("A", 5, 2000 if case == "loss" else 5000),
                ("B", 10, 1000),
            ]:
                if delay >= deadline or (case == "restricted" and key == "A"):
                    require(
                        carts[key]["status"] == "coupon_rejected"
                        and carts[key]["coupon_applied"] is False
                    )
                else:
                    lab.cart(carts[key], amount, 3000 * int(amount > 1000), 101000)
    return data


def clock_ms():
    return time.time_ns() // 1000000


def capture():
    hook = """if ($role==='relaytime') {{
    require {};
    exit(1);
}}
""".format(json.dumps(str(SCRIPT.with_suffix(".php"))))
    with (
        patch.object(lab, "HOOK", hook + lab.HOOK),
        lab.lab() as ask,
        worker(SCRIPT) as call,
        ThreadPoolExecutor(3) as pool,
    ):
        uid = ask("seed", items=[{"sku": "UTC", "price": 101000}])["ids"]["UTC"]
        product = ask("pages", ids=[uid])[0]
        require(product["sku"] == "UTC" and product["stock"] is True)
        data = {
            "versions": ask("versions"),
            "priceHtml": product["html"],
            "screen": call("open", baseline=product["html"], ttl=2000),
            "scenes": {},
        }
        for case in CASES:
            # Synchronize to the next wall second without changing the clock.
            time.sleep(1.025 - time.time() % 1)
            info = ask("relaytime", id=uid, scenario=case)
            start = info["registered"]
            private = {"exclude": "A"} if case == "restricted" else {}
            require(call("register", prior={"terms": info, "private": private}) is True)
            checks = []
            for delay in STEPS:
                time.sleep(max(0, start + delay + 0.03 - time.time()))
                ms = clock_ms()
                now = ms // 1000
                require(now == start + delay)
                decision = call("plan", current=now)
                plan_ms = clock_ms()
                calls = {
                    k: pool.submit(ask, "rest", id=uid, coupon=name)
                    for k, name in [("plain", ""), ("A", "save10"), ("B", "one")]
                }
                carts = {k: f.result() for k, f in calls.items()}
                end = clock_ms()
                screen = call(
                    "show", carts={"rows": carts, "at": end // 1000}, elapsed=end - ms
                )
                clear = clock_ms()
                checks.append(
                    {
                        "ms": ms,
                        "now": now,
                        "decision": decision,
                        "planMs": plan_ms,
                        "carts": carts,
                        "cartMs": end,
                        "clearMs": clear,
                        "screen": screen,
                    }
                )
                print(
                    case,
                    delay,
                    end - ms,
                    clear - ms,
                    [x["status"] for x in carts.values()],
                    flush=True,
                )
            data["scenes"][case] = {"terms": info, "checks": checks}
        data["network"] = call("finish")
        data["orders"] = ask("orders")["count"]
        return validate(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = capture()
        subprocess.run(
            ["node", SCRIPT, "--pipe"], input=json.dumps(data).encode(), check=True
        )
        if not OUT.exists():
            with OUT.open("x") as fp:
                json.dump(data, fp, separators=(",", ":"))
                fp.write("\n")
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == PIN)
    validate(json.loads(raw))


if __name__ == "__main__":
    main()

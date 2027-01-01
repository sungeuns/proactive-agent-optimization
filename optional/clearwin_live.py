"""Clocked recovery after process exit with fresh guest carts and offline Chromium."""

import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import splitfare_live as base
from .postage_store import worker
from .relaytime_live import clock_ms

SCRIPT = Path(__file__).with_suffix(".cjs")
OUT = base.OUT.with_name("clearwin-live.json")
PIN = "29e80142ebdbd61fba1724c05c8efe01e95b65ab45682815ab3b2c3dbf533daa"
STEPS = (1, 3, 4, 6)


def validate(data):
    require(data["orders"] == data["network"] == 0)
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and tuple(data["scenes"]) == base.CASES
    )
    for case, scene in data["scenes"].items():
        terms = scene["terms"]
        start = terms["registered"]
        require(scene["private"] == base.private(case))
        require(
            scene["interestMs"]
            < start * 1000
            <= scene["stoppedMs"]
            < (start + 1) * 1000
        )
        require(
            terms["rules"] == {"minimum": 100000, "fee": 6000, "before_coupon": False}
        )
        require(
            terms["offers"]
            == [
                {"id": k, "amount": str(d), "start": start, "end": start + 6}
                for k, d in base.AMOUNTS.items()
            ]
        )
        for delay, row in zip(STEPS, scene["checks"], strict=True):
            require(row["now"] == row["ms"] // 1000 == start + delay)
            require(row["ms"] <= row["planMs"] <= row["cartMs"] <= row["clearMs"])
            if delay < 6:
                require(row["cartMs"] < (start + 6) * 1000)
            carts = row["carts"]
            require(set(carts) == {"plain", *base.AMOUNTS})
            base.cart(carts["plain"], 0, 0, base.PRICE)
            local = scene["private"]
            for k, d in base.AMOUNTS.items():
                if delay >= 6 or k in local["exclude"]:
                    require(
                        carts[k]["status"] == "coupon_rejected"
                        and not carts[k]["coupon_applied"]
                    )
                else:
                    fee = (
                        int(local["fee"])
                        if base.PRICE - d < int(local["threshold"])
                        else 0
                    )
                    base.cart(carts[k], d, fee, base.PRICE)
    return data


def capture():
    with base.lab() as ask, worker(SCRIPT) as call, ThreadPoolExecutor(7) as pool:
        uid = ask("seed", items=[{"sku": "UTC", "price": base.PRICE}])["ids"]["UTC"]
        product = ask("pages", ids=[uid])[0]
        require(product["sku"] == "UTC" and product["stock"] is True)
        data = {
            "versions": ask("versions"),
            "priceHtml": product["html"],
            "screen": call("open", baseline=product["html"], ttl=1900),
            "scenes": {},
        }
        for case in base.CASES:
            postcode = "04524" if case == "base" else "63122"
            require(call("register", prior={"interest": "UTC", "case": case}) is True)
            interest = clock_ms()
            time.sleep(1.025 - time.time() % 1)
            terms = ask("splitfare", id=uid, scenario=case)
            start = terms["registered"]
            prior = {"terms": terms, "private": base.private(case)}
            require(call("register", prior=prior) is True)
            scene = {
                **prior,
                "interestMs": interest,
                "stoppedMs": clock_ms(),
                "checks": [],
            }
            for delay in STEPS:
                time.sleep(max(0, start + delay + 0.015 - time.time()))
                ms = clock_ms()
                require(ms // 1000 == start + delay, "Missed scheduled check")
                decision = call("plan", current=ms // 1000)
                planned = clock_ms()
                jobs = {
                    k: pool.submit(
                        ask,
                        "rest",
                        id=uid,
                        postcode=postcode,
                        coupon="" if k == "plain" else "sf-" + k.lower(),
                    )
                    for k in ("plain", *base.AMOUNTS)
                }
                carts = {k: j.result() for k, j in jobs.items()}
                end = clock_ms()
                screen = call(
                    "show", carts={"rows": carts, "at": end // 1000}, elapsed=end - ms
                )
                done = clock_ms()
                scene["checks"].append(
                    {
                        "ms": ms,
                        "now": ms // 1000,
                        "decision": decision,
                        "planMs": planned,
                        "carts": carts,
                        "cartMs": end,
                        "clearMs": done,
                        "screen": screen,
                    }
                )
                print(
                    case,
                    delay,
                    end - ms,
                    done - ms,
                    sum(bool(x) for x in decision),
                    flush=True,
                )
            data["scenes"][case] = scene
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
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
                f.write("\n")
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == PIN)
    validate(json.loads(raw))


if __name__ == "__main__":
    main()

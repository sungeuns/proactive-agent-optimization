"""Two KR postal zones, six fixed test coupons, fresh carts and local screen checks."""

import argparse
import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sale_times import require

from .postage_store import worker
from .relaytime_live import clock_ms
from .voucher_store import cart
from .woo import runtime
from .woo.basket_store import insert

SCRIPT = Path(__file__).with_suffix(".cjs")
OUT = runtime.ROOT / "results/measured/splitfare-live.json"
PIN = "cc5744ac19197b6a4884dcb13aef8abc9972b8902fe84d2e7fa1598bb5ee55f6"
STEPS = (0, 4, 6)
CASES = ("base", "remote", "blockDE", "blockAB", "lower")
AMOUNTS = dict(zip("ABCDEF", (18000, 17000, 16000, 10000, 9000, 8000), strict=True))
PRICE = 110000


def private(case):
    require(case in CASES)
    return {
        "fee": "6000" if case == "base" else "12000",
        "threshold": "94000" if case == "lower" else "100000",
        "exclude": {"blockDE": ["D", "E"], "blockAB": ["A", "B"]}.get(case, []),
    }


@contextmanager
def lab():
    with TemporaryDirectory(prefix="ow-splitfare-live-") as tmp:
        dest = Path(tmp)
        shutil.copyfile(runtime.HERE / "fixture.php", dest / "fixture.php")
        hook = """if ($role==='splitfare') {{
    require {};
    exit(1);
}}
""".format(json.dumps(str(SCRIPT.with_suffix(".php"))))
        src = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(insert(src, "if ($role==='rest') {", hook))
        rest = (runtime.HERE / "rest.php").read_text()
        location = "['JP', '1000001', 'JP13']"
        coupons = "'one', 'save10'"
        require(rest.count(location) == 1 and rest.count(coupons) == 2)
        rest = rest.replace(location, "['KR', '63122', '']").replace(
            coupons, ", ".join(repr("sf-" + k.lower()) for k in AMOUNTS)
        )
        (dest / "rest.php").write_text(rest)
        with patch.object(runtime, "HERE", dest), runtime.store(bytecode=True) as ask:
            yield ask


def validate(data):
    require(data["orders"] == 0 and data["network"] == 0)
    require(data["versions"]["woocommerce"] == "11.4.1")
    require(tuple(data["scenes"]) == CASES)
    for case, s in data["scenes"].items():
        info = s["terms"]
        t = info["registered"]
        require(s["private"] == private(case))
        require(
            info["rules"] == {"minimum": 100000, "fee": 6000, "before_coupon": False}
        )
        require(
            info["offers"]
            == [
                {"id": k, "amount": str(d), "start": t, "end": t + 6}
                for k, d in AMOUNTS.items()
            ]
        )
        require(len(s["checks"]) == len(STEPS))
        for delay, row in zip(STEPS, s["checks"], strict=True):
            require(row["now"] == t + delay and row["ms"] // 1000 == row["now"])
            require(row["ms"] <= row["planMs"] <= row["cartMs"] <= row["clearMs"])
            if delay < 6:
                require(
                    row["cartMs"] < (t + 6) * 1000,
                    "Coupon expired during cart observation",
                )
            carts = row["carts"]
            require(set(carts) == {"plain", *AMOUNTS})
            cart(carts["plain"], 0, 0, PRICE)
            for k, d in AMOUNTS.items():
                if delay >= 6 or k in s["private"]["exclude"]:
                    require(
                        carts[k]["status"] == "coupon_rejected"
                        and carts[k]["coupon_applied"] is False
                    )
                else:
                    fee = (
                        int(s["private"]["fee"])
                        if PRICE - d < int(s["private"]["threshold"])
                        else 0
                    )
                    cart(carts[k], d, fee, PRICE)
    return data


def capture():
    with lab() as ask, worker(SCRIPT) as call, ThreadPoolExecutor(7) as pool:
        uid = ask("seed", items=[{"sku": "UTC", "price": PRICE}])["ids"]["UTC"]
        product = ask("pages", ids=[uid])[0]
        require(product["sku"] == "UTC" and product["stock"] is True)
        data = {
            "versions": ask("versions"),
            "priceHtml": product["html"],
            "screen": call("open", baseline=product["html"], ttl=2000),
            "scenes": {},
        }
        for case in CASES:
            postcode = "04524" if case == "base" else "63122"
            time.sleep(1.025 - time.time() % 1)
            info = ask("splitfare", id=uid, scenario=case)
            start = info["registered"]
            prior = {"terms": info, "private": private(case)}
            require(call("register", prior=prior) is True)
            checks = []
            for delay in STEPS:
                time.sleep(max(0, start + delay + 0.03 - time.time()))
                ms = clock_ms()
                now = ms // 1000
                require(now == start + delay, "Missed scheduled check")
                decision = call("plan", current=now)
                plan_ms = clock_ms()
                calls = {
                    k: pool.submit(
                        ask,
                        "rest",
                        id=uid,
                        postcode=postcode,
                        coupon="" if k == "plain" else "sf-" + k.lower(),
                    )
                    for k in ("plain", *AMOUNTS)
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
                    [r["status"] for r in carts.values()],
                    flush=True,
                )
            data["scenes"][case] = {**prior, "checks": checks}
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

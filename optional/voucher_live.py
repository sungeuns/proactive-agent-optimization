"""Recheck both live totals and screenshot the same eight seller edits."""

import argparse
import json
import time
from hashlib import sha256

from tools.sale_times import require

from .postage_store import worker
from .voucher_store import OUT as REF
from .voucher_store import PIN as REF_PIN
from .voucher_store import ROOT, lab, verify

OUT = ROOT / "results/measured/voucher-live.json"
PIN = "2e1511da3de22fbd090a28d511d96b7b1bb26560a442d06981803edad7854d4e"
SEQUENCE = (
    "current",
    "small",
    "smallLess",
    "raise",
    "raiseLess",
    "before",
    "lower",
    "lowerLess",
)


def capture():
    raw = REF.read_bytes()
    require(sha256(raw).hexdigest() == REF_PIN)
    reference = verify(json.loads(raw))["cases"][2]
    require(reference["price"] == 101000 and reference["ceiling"] == 100000)
    with lab() as ask, worker(ROOT / "optional/voucher_live.cjs") as call:
        uid = ask("seed", items=[{"sku": "UTC", "price": 101000}])["ids"]["UTC"]
        ask("voucher", id=uid, close=True)
        require(ask("rest", id=uid, coupon="save10")["status"] == "coupon_rejected")
        data = {"ttl": 5000, "versions": ask("versions"), "scenes": {}}
        data["screen"] = call("open", baseline=101000, ttl=data["ttl"])
        for k in SEQUENCE:
            v = reference["variants"][k]
            s = v["settings"]
            require(call("register", prior=None) is True)
            settings = ask(
                "voucher",
                id=uid,
                close=False,
                threshold=s["minimum"],
                amount=s["amount"],
                before_coupon=s["before"],
            )
            begin = time.monotonic_ns()

            def elapsed(t=begin):
                return (time.monotonic_ns() - t) // 1000000

            product = ask("pages", ids=[uid])[0]
            require(product["sku"] == "UTC" and product["stock"] is True)
            current = {"priceHtml": product["html"], "settings": settings}
            decision = call("plan", current=current)
            plan = elapsed()
            carts = {
                "plain": ask("rest", id=uid),
                "coupon": ask("rest", id=uid, coupon="save10"),
            }
            carts_ms = elapsed()
            require(dict(settings=settings, **carts, closed="coupon_rejected") == v)
            screen = call("show", carts=carts, elapsed=carts_ms)
            paint = elapsed()
            require(ask("voucher", id=uid, close=True)["expired"] is True)
            close = elapsed()
            rejected = ask("rest", id=uid, coupon="save10")["status"]
            require(rejected == "coupon_rejected")
            data["scenes"][k] = {
                "current": current,
                "decision": decision,
                "planMs": plan,
                "cartsMs": carts_ms,
                "paintMs": paint,
                "closeMs": close,
                "carts": carts,
                "screen": screen,
                "rejected": rejected,
            }
            print(k, plan, carts_ms, paint, flush=True)
        data["network"] = call("finish")
        data["orders"] = ask("orders")["count"]
        require(data["network"] == data["orders"] == 0)
        return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = capture()
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
                f.write("\n")
        else:
            import subprocess

            subprocess.run(
                ["node", ROOT / "optional/voucher_live.cjs", "--pipe"],
                input=json.dumps(data).encode(),
                check=True,
            )
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == PIN)
    require(list(json.loads(raw)["scenes"]) == list(SEQUENCE))


if __name__ == "__main__":
    main()

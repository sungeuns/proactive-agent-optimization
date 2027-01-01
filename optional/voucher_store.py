"""Compare exact minimum coupon and threshold edits with disposable guest quotes."""

import argparse
import json
import shutil
import tempfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from .woo import runtime
from .woo.basket_store import insert

ROOT = runtime.ROOT
OUT = ROOT / "results/measured/voucher-store.json"
PIN = "57689b435243738e632f3db5012073c428b4cdd57b4b3958b6929428bba0c270"
CASES = [(p, 100000) for p in range(99000, 104000, 1000)] + [
    (101000, 99999),
    (100000, 99000),
    (100000, 96000),
]
HOOK = """if ($role==='voucher') {
    require __DIR__.'/voucher_store.php';
    exit(1);
}
"""


@contextmanager
def lab():
    with tempfile.TemporaryDirectory(prefix="ow-voucher-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "rest", "patch"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        shutil.copyfile(Path(__file__).with_suffix(".php"), dest / "voucher_store.php")
        src = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(insert(src, "if ($role==='rest') {", HOOK))
        with patch.object(runtime, "HERE", dest), runtime.store(bytecode=True) as ask:
            yield ask


def experiments(p, cap):
    # Independent integer enumeration, not the JS interval solver.
    target = min(cap, p + (3000 if p < 100000 else 0) - 1)

    def feasible(d, t=100000):
        return p - d + (3000 if p - d < t else 0) <= target

    small = next(d for d in range(1, p + 1) if feasible(d))
    raised = next(d for d in range(2000, p + 1) if feasible(d))
    lower = next((v for v in range(100000) if feasible(2000, 100000 - v)), None)
    initial = (2000, 100000, False)
    scenarios = {"current": initial, "before": (2000, 100000, True)}
    for title, amount in [("small", small), ("raise", raised)]:
        scenarios[title] = (amount, 100000, False)
        if amount > (1 if title == "small" else 2000):
            scenarios[title + "Less"] = (amount - 1, 100000, False)
    if lower is not None:
        scenarios["lower"] = (2000, 100000 - lower, False)
        if lower:
            scenarios["lowerLess"] = (2000, 100000 - lower + 1, False)
    return scenarios


def cart(r, discount, fee, price):
    require(
        r
        == {
            "status": "ready",
            "sku": "UTC",
            "currency": "KRW",
            "decimals": 0,
            "count": 1,
            "coupon_applied": bool(discount),
            "shipping": fee,
            "discount": discount,
            "tax": 0,
            "total": price - discount + fee,
        }
    )


def verify(data):
    require(data["orders"] == 0 and data["versions"]["woocommerce"] == "11.4.1")
    require(len(data["cases"]) == len(CASES))
    for (p, cap), group in zip(CASES, data["cases"], strict=True):
        require(group["price"] == p and group["ceiling"] == cap)
        expected = experiments(p, cap)
        require(group["variants"].keys() == expected.keys())
        for k, (d, t, b) in expected.items():
            row = group["variants"][k]
            require(
                row["settings"] == {"amount": d, "minimum": t, "before": b, "fee": 3000}
            )
            cart(row["plain"], 0, 3000 * int(p < t), p)
            cart(row["coupon"], d, 3000 * int((p if b else p - d) < t), p)
            require(row["closed"] == "coupon_rejected")
            valid = (
                row["coupon"]["total"] < row["plain"]["total"]
                and row["coupon"]["total"] <= cap
            )
            if k not in ("current", "before"):
                require(valid != k.endswith("Less"))
    return data


def capture():
    with lab() as ask:
        uid = ask("seed", items=[{"sku": "UTC", "price": 100000}])["ids"]["UTC"]
        data = {"versions": ask("versions"), "cases": []}
        for p, cap in CASES:
            ask("update", id=uid, price=p)
            group = {"price": p, "ceiling": cap, "variants": {}}
            for key, (amount, threshold, before) in experiments(p, cap).items():
                settings = ask(
                    "voucher",
                    id=uid,
                    close=False,
                    amount=amount,
                    threshold=threshold,
                    before_coupon=before,
                )
                plain = ask("rest", id=uid)
                coupon = ask("rest", id=uid, coupon="save10")
                require(ask("voucher", id=uid, close=True) == {"expired": True})
                closed = ask("rest", id=uid, coupon="save10")
                require(
                    closed["status"] == "coupon_rejected"
                    and closed["coupon_applied"] is False
                )
                group["variants"][key] = {
                    "settings": settings,
                    "plain": plain,
                    "coupon": coupon,
                    "closed": closed["status"],
                }
            print(p, cap, len(group["variants"]), flush=True)
            data["cases"].append(group)
        data["orders"] = ask("orders")["count"]
        return verify(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        actual = capture()
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(actual, f, separators=(",", ":"))
                f.write("\n")
        else:
            require(actual["cases"] == json.loads(OUT.read_bytes())["cases"])
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == PIN)
    measured = verify(json.loads(raw))
    print(
        sum(len(r["variants"]) for r in measured["cases"]),
        "sets of independent guest requests",
    )


if __name__ == "__main__":
    main()

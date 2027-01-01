"""Loopback comparison on the same products and saved guest carts."""

import json
import time
from hashlib import sha256
from pathlib import Path

from . import catch_renew_watchlist_native_live as lab
from .catch_renew_watchlist_native_live import (
    FIELDS,
    STORE,
    WATCH,
    base,
    need,
    request,
    shop,
)


def pins():
    return {
        str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            Path(lab.__file__),
            lab.ROOT / "research/catch-renew-watchlist-native-plan.ko.md",
            lab.PHP,
            lab.PLUGIN,
            lab.HERE / "catch_renew_watchlist_native_run.sh",
            Path(base.__file__),
            base.BOOT,
            base.SERVER,
            Path(base.runtime.__file__),
        )
    }


def carts(run, port, key, ids):
    cases = {}
    run("terms", ids=ids, sale=None, stock=7, status="publish")
    for name in ("draft", "expiredCoupon"):
        if name == "expiredCoupon":
            run("terms", status="publish")
            run("coupon")
        c = base.Client(port, key)
        need(not c.call()["cart"]["items"])
        address = {"country": "KR", "postcode": "04524", "city": "", "state": ""}
        c.call(
            "/update-customer",
            {"billing_address": address, "shipping_address": address},
        )
        c.call("/add-item", {"id": ids[0], "quantity": 1})
        if name == "expiredCoupon":
            c.call("/apply-coupon", {"code": "sim3000"})
            run("invalidate")
        else:
            run("terms", status="draft")
        initial = run("sessions")
        reads = []
        for hdr in ({}, c.headers):
            status, size, private, doc = request(port, key, headers=hdr)
            after = run("sessions")
            reads.append(
                {
                    "status": status,
                    "body": size,
                    "privateHeaders": private,
                    "items": [row[0] for row in doc["items"]],
                    "unchanged": initial == after,
                }
            )
        cart = c.call()["cart"]
        final = run("sessions")
        cases[name] = {
            "calls": c.calls,
            "before": initial["shape"],
            "reads": reads,
            "after": final["shape"],
            "changed": final != initial,
            "errors": [x["code"] for x in cart["errors"]],
            "returned": [len(cart["items"]), len(cart["coupons"])],
        }
    return cases


def product(item):
    p = item["prices"]
    need([p["currency_code"], p["currency_minor_unit"]] == ["KRW", 0])
    return [
        item["id"],
        item["sku"],
        int(p["regular_price"]),
        int(p["price"]),
        item["is_in_stock"],
    ]


def boundary(run, port, key, ids):
    path = STORE + f"products/{ids[0]}?_fields={FIELDS}"
    need(request(port, key, path)[0] == 200)
    need(request(port, key)[0] == 200)
    t = int(time.time()) + 3
    run("terms", sale=95000, start=t, end=t + 2)
    observations = []
    for at in range(t - 1, t + 4):
        time.sleep(max(0, at + 0.1 - time.time()))
        start = base.ms()
        status, _, private, doc = request(port, key, path)
        done = base.ms()
        s, _, h, watch = request(port, key)
        finish = base.ms()
        need(status == s == 200 and private == h == 0)
        need(start // 1000 == done // 1000 == watch["at"] == finish // 1000 == at)
        prices = run("prices")
        observations.append(
            {
                "sent": start,
                "detailDone": done,
                "watchDone": finish,
                "store": product(doc),
                "watch": watch["items"][0],
                "stored": prices[0],
            }
        )
    return observations


def cost(run, port, key, ids):
    t = int(time.time())
    run("terms", ids=ids[:50], sale=95000, start=t - 300, end=t + 3600)
    run("terms", ids=ids[50:80], sale=89000, start=t + 900, end=t + 3600)
    run("terms", ids=ids[::10], stock=0)
    paths = {
        "detail": [STORE + f"products/{i}?_fields={FIELDS}" for i in ids],
        "collection": [
            STORE
            + "products?per_page=100&include="
            + ",".join(map(str, ids))
            + "&_fields="
            + FIELDS
        ],
        "watch": [WATCH],
    }
    for route in paths.values():
        need(request(port, key, route[0])[0] == 200)
    initial = run("sessions")
    need(initial["shape"] == [])
    offset = len(run("metrics"))
    samples = []
    for client in range(3):
        order = list(paths)
        for arm in order[client:] + order[:client]:
            rows = []
            observations = []
            start = time.monotonic_ns()
            for route in paths[arm]:
                status, size, private, doc = request(port, key, route)
                observations.append([status, size, private])
                if arm == "watch":
                    need(doc["v"] == 1 and t <= doc["at"] < t + 900)
                    rows = doc["items"]
                else:
                    rows.extend(product(x) for x in ([doc] if arm == "detail" else doc))
            elapsed = (time.monotonic_ns() - start) // 1000
            after = run("sessions")
            metrics = run("metrics")[offset:]
            need(len(metrics) == len(observations))
            offset += len(metrics)
            samples.append(
                {
                    "client": client,
                    "arm": arm,
                    "observations": observations,
                    "metrics": metrics,
                    "wallUs": elapsed,
                    "rows": sorted(rows),
                    "sessionCount": len(after["shape"]),
                    "unchanged": initial == after,
                }
            )
    return {"base": t, "samples": samples}


def trial():
    inputs = pins()
    with shop(100) as (run, port, key, ids):
        guards = [request(port, "wrong")[0], request(port, key, WATCH + "?ids=1")[0]]
        need(guards == [404, 404])
        result = {
            "inputs": inputs,
            "packages": base.runtime.PACKAGES,
            "versions": run("versions"),
            "ids": ids,
            "guards": guards,
            "boundary": boundary(run, port, key, ids),
            "cost": cost(run, port, key, ids),
            "carts": carts(run, port, key, ids),
        }
    need(inputs == pins())
    return result


if __name__ == "__main__":
    print(json.dumps(trial(), separators=(",", ":")))

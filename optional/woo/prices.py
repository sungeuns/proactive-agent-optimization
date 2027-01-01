"""Install the local-only merchant ZIP and compare guest price candidates in disposable stores."""

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from tools import woo_list, woo_watch
from tools.pack_woo import price_package

from .batch import SALES, panel
from .lean import sizes
from .probe import ROOT, guest
from .watch import watch

REPORT = ROOT / "results/woo-prices.json"
SIZES = (1, 6, 12, 40, 60, 100)
BLOCK = (
    "login",
    "session",
    "cookie",
    "cart-token",
    "authorization",
    "x-wp-nonce",
    "filter",
    "body",
    "currency",
    "closed",
    "tax",
    "expiry",
    "slow",
    "missing",
    "duplicate",
    "zero",
    "wrong_sku",
    "wrong_flag",
)
VISIBILITY = ("hidden", "search", "catalog", "password", "draft", "private", "renamed")
BAD = (
    "",
    "OW-0\nOW-0",
    "ow-0",
    "OW-0\n!",
    "OW-0\nOW-900",
    "O" * 65,
    "A" * 8193,
    "OW-0\n" + "\n".join(f"OW-{n}" for n in range(1, 101)),
)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def price(ask, op, **inputs):
    return ask("prices", op=op, **inputs)


def publish(ask, names):
    form = price(ask, "admin", ko=True)
    require(form["menu"] and "30분 동안 공개" in form["html"], "Missing form")
    submitted = price(ask, "admin", token=form["token"], skus="\r\n".join(names))
    require(
        "Stop sharing" in submitted["html"]
        and "/offerwatch/v1/prices.txt" in submitted["html"],
        "Not active",
    )
    return submitted["token"]


def stop(ask, token):
    reply = price(ask, "admin", token=token)
    require("Share for 30 minutes" in reply["html"], "Failed to stop")


def closed(reply):
    require(
        reply["status"] == 404
        and reply["data"] == {"code": "unavailable"}
        and "no-store" in reply["cache"],
        "Unexpected exposure",
    )


def checks(ask):
    closed(price(ask, "read"))
    form = price(ask, "admin")
    token = form["token"]
    for args in ({"subscriber": True}, {"production": True}):
        reply = price(ask, "admin", **args)
        require(reply["denied"] and not reply["menu"], "Unauthorized form")
    require(price(ask, "admin", token="invalid", skus="OW-0")["denied"], "Bad nonce")
    for skus in BAD:
        reply = price(ask, "admin", token=token, skus=skus)
        require(
            "List rejected" in reply["html"]
            and (len(skus) < 5 or skus not in reply["html"]),
            "Bad selection",
        )
    require(
        "List rejected"
        in price(ask, "admin", token=token, skus="OW-0", deny=True)["html"],
        "No edit permission",
    )
    closed(price(ask, "read"))
    # A deterministic shared-read interleaving, then two competing admin POST processes.
    race = price(ask, "race")
    require(race == {"first": True, "second": False, "kept": True}, "Lost update")
    stale = price(ask, "admin")["token"]
    stop(ask, stale)
    latest = price(ask, "admin")["token"]
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(
                lambda sku: price(ask, "admin", token=latest, skus=sku),
                ("OW-0", "OW-1"),
            )
        )
    require(sum(r["denied"] for r in replies) == 1, "Two writers succeeded")
    winner = next(i for i, r in enumerate(replies) if not r["denied"])
    require(price(ask, "read")["data"]["items"][0][1] == f"OW-{winner}", "Wrong winner")
    require(price(ask, "admin", token=stale)["denied"], "Stale stop")
    stop(ask, replies[winner]["token"])
    publish(ask, ["OW-1", "OW-0"])
    require(price(ask, "read", production=True)["status"] == 404, "Production enabled")
    reference = price(ask, "read", case="plain")["data"]
    require(price(ask, "serve")["items"] == reference["items"], "REST serialization")
    require(
        price(ask, "serve", plain=True)["items"] == reference["items"],
        "Text serialization",
    )
    closed(price(ask, "read", plain=True, case="cookie"))
    last = price(ask, "read", case="last")["data"]
    require(0 < last["until"] - last["observed"] <= 5, "Expiry clamp")
    with ThreadPoolExecutor(4) as pool:
        for blocked in pool.map(lambda key: price(ask, "read", case=key), BLOCK):
            closed(blocked)
    closed(price(ask, "read", case="replace"))
    require(
        price(ask, "read")["data"]["items"] == reference["items"], "Replacement missing"
    )
    modes = {}
    for name in VISIBILITY:
        price(ask, "visibility", mode=name)
        closed(price(ask, "read"))
        if name == "password":
            native = price(ask, "native", ids=[reference["items"][0][0]])["data"]
            require(
                len(native) == 1
                and native[0]["prices"]["price"] == str(reference["items"][0][2]),
                "Native password control",
            )
        modes[name] = "withheld"
    price(ask, "visibility", mode="visible")
    require(
        price(ask, "read")["data"]["items"] == reference["items"],
        "Restored product missing",
    )
    stop(ask, price(ask, "admin")["token"])
    closed(price(ask, "read"))
    return {
        "rejected_reads": list(BLOCK) + ["replace"],
        "withheld": modes,
        "password_price_in_native": True,
        "invalid_lists": len(BAD),
        "competing_writers": 2,
        "winners": 1,
        "stale_stop_denied": True,
        "subscriber_denied": True,
        "missing_edit_denied": True,
        "bad_nonce_denied": True,
        "production_off": True,
        "serialized": True,
        "text_serialized": True,
        "expiry_clamped": True,
        "stop_verified": True,
    }


def sweep(pair):
    payload = json.dumps(pair).encode()
    raw = subprocess.check_output(
        ["node", "optional/fetch_prices.cjs", shutil.which("openclaw")],
        cwd=ROOT,
        input=payload,
        timeout=80,
    )
    return json.loads(raw)


def compare(ask, watches):
    ids = sorted(w["id"] for w in watches)
    native = price(ask, "native", ids=ids)
    compact = price(ask, "read")
    require(
        native["status"] == compact["status"] == 200 and "no-store" in compact["cache"],
        "Missing price response",
    )
    page, doc = native["data"], compact["data"]
    plain = price(ask, "read", plain=True, case="plain")
    require(
        plain["media"] == "text/plain; charset=utf-8"
        and plain["status"] == 200
        and plain["data"]["items"] == doc["items"]
        and plain["bytes"] == compact["bytes"]
        and plain["batches"] == 1,
        "Text channel mismatch",
    )
    require(
        doc["until"] == doc["observed"] + 30
        and doc == woo_list.build([page], "lab-kr", doc["observed"], doc["until"]),
        "Guest mismatch",
    )
    picked = woo_list.review(doc, watches, "lab-kr", int(time.time()), 30)
    require(
        not picked["unknown"] and picked == woo_watch.shortlist(watches, [page]),
        "Candidate mismatch",
    )
    result = {"decisions": picked, "items": doc["items"]}
    for key, response in (("native", native), ("prices", compact)):
        body = sizes([response["data"]])
        require(
            body["body_bytes"] == response["bytes"] and response["batches"] == 1,
            "Serialization or work changed",
        )
        result[key] = {
            "bytes": response["bytes"],
            "gzip": body["gzip_bytes"],
            "queries": response["queries"],
            "batches": response["batches"],
        }
    return result, {"native": page, "prices": doc}


def catalog(sales):
    from .runtime import store

    products, _ = panel(sales)
    with store(prices=True) as ask:
        versions = ask("versions")
        ask("batch", seed=products)
        price(ask, "activate")
        ids = ask("watch", op="ids")
        evidence = {}
        if sales == SALES[0]:
            evidence["controls"] = checks(ask)
            print("access and state controls passed", flush=True)
        sets = []
        for count in SIZES:
            rows = [watch(key, f"OW-{i}") for i, key in enumerate(ids[:count])]
            token = publish(ask, [w["sku"] for w in reversed(rows)])
            cell, pair = compare(ask, rows)
            sets.append({"size": count, "before": cell})
            if count == 100:
                # Leave the merchant selection unchanged across real WooCommerce edits.
                price(ask, "mutate")
                after, updated = compare(ask, rows)
                sets[-1]["after"] = after
                for phase, values in (("before", pair), ("after", updated)):
                    trial = sweep(values)
                    sets[-1][phase]["reader"] = trial
                    print(
                        sales,
                        phase,
                        {
                            limit: {k: r["complete"] for k, r in stats.items()}
                            for limit, stats in trial["limits"].items()
                        },
                        flush=True,
                    )
            stop(ask, token)
        for cell in sets[:-1]:
            rows = [watch(key, f"OW-{i}") for i, key in enumerate(ids[: cell["size"]])]
            token = publish(ask, [w["sku"] for w in reversed(rows)])
            cell["after"], _ = compare(ask, rows)
            stop(ask, token)
        publish(ask, ["OW-0"])
        require(
            price(ask, "deactivate") == {"removed": True},
            "Deactivation retained selection",
        )
        require(price(ask, "read")["status"] == 404, "Inactive route still present")
        require(ask("orders")["count"] == 0, "Order created")
        return evidence | {
            "versions": versions,
            "sales": sales,
            "sets": sets,
            "removed": True,
            "orders": 0,
        }


def checkout():
    from .runtime import store

    with store(prices=True) as ask:
        items = [
            {"sku": sku, "price": amount, "regular": 150000, "stock": sku != "GONE"}
            for sku, amount in (
                ("QUALIFY", 100000),
                ("FEE", 99999),
                ("HIGH", 110001),
                ("GONE", 85000),
                ("ZERO", 0),
            )
        ]
        ids = ask("seed", items=items, before_coupon=True)["ids"]
        price(ask, "activate")
        token = price(ask, "admin")["token"]
        require(
            "List rejected"
            in price(ask, "admin", token=token, skus="QUALIFY\nZERO")["html"],
            "Free product accepted",
        )
        closed(price(ask, "read"))
        items = items[:-1]
        publish(ask, [r["sku"] for r in items])
        watches = [watch(ids[r["sku"]], r["sku"], 100000, 10000) for r in items]
        cell, _ = compare(ask, watches)
        candidate = cell["decisions"]["confirm_cart"]
        totals = {}
        for w in watches:
            if w["id"] in candidate:
                quote = guest(ask, w["id"])
                require(
                    quote["status"] == "ready"
                    and quote["sku"] == w["sku"]
                    and quote["currency"] == "KRW"
                    and quote["count"] == 1
                    and quote["coupon_applied"]
                    and quote["discount"] == 10000,
                    "Guest quote invalid",
                )
                totals[w["sku"]] = quote["total"]
        require(
            totals == {"QUALIFY": 90000, "FEE": 104999} and ask("orders")["count"] == 0,
            "Cart control",
        )
        return {"cell": cell, "totals": totals, "orders": 0, "zero_rejected": True}


def run():
    release = price_package()
    with ThreadPoolExecutor(3) as pool:
        sample = pool.submit(checkout)
        stores = list(pool.map(catalog, SALES))
    require(release == price_package(), "Plugin changed during collection")
    return {
        "plugin_sha256": hashlib.sha256(release).hexdigest(),
        "checkout": sample.result(),
        "stores": stores,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = run()
    if args.save:
        REPORT.write_text(
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    print("All price checks passed.", result["plugin_sha256"])

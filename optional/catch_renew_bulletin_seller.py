"""Recompute the public projections of the standalone seller fixture offline."""

import json
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_bulletin_seller_live as lab
from . import catch_renew_bulletin_seller_pair_live as twin

OUT = lab.ROOT / "results/catch-renew-bulletin-seller.json"
TRACE = OUT.parent / "measured" / OUT.name
PIN = "381f1e43eb960dfb5b1c8765b0ca8c7056d017d6d77d136665d12059dddf5b41"
PAIR = TRACE.with_name("catch-renew-bulletin-seller-pair.json")
PAIR_PIN = "d819d888ec27098ed3c37e4fcc2c80dfa34efaae11bf0620968d89cac76c5ed7"
need = lab.need


def same(a, b):
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def replay(doc):
    """Rebuild all seller actions independently of the observed REST responses."""
    queue = iter(doc["events"].values())

    def call(role, **params):
        if role == "versions":
            return doc["version"]
        if params["op"] == "seed":
            return doc["ids"]
        if params["op"] == "activate":
            return {"digest": sha256(lab.PLUGIN.read_bytes()).hexdigest()}
        row = next(queue, None)
        need(row is not None)
        same(row["input"], params)
        return row

    with patch.object(lab, "time") as clock, patch.object(lab, "stamp"):
        clock.time.side_effect = [doc["future"] - 7200, doc["start"] - 3]
        same(lab.measure(call), doc)
        need(next(queue, None) is None)


class Terms:
    """A small oracle over only the inputs changed in the synthetic shop."""

    def __init__(self, ids):
        self.skus = {
            pid: {"sku": f"BU-{i:03d}", "virtual": i == 3}
            for i, pid in enumerate(ids, 1)
        }
        self.zone = {"cost": "5000"}
        self.settings = {}

    def apply(self, inputs):
        self.zone.update(inputs.get("shipping", {}))
        if "setting" in inputs:
            key, value = inputs["setting"]
            self.settings[key] = value
        for ids, changes in inputs["set"]:
            for pid in ids:
                self.skus[pid].update(changes)

    def goods(self, inputs, at):
        ids = inputs.get("ids")
        settings = self.settings
        hook = inputs.get("filter", [None])[0]
        if (
            not isinstance(ids, list)
            or len(ids) > 1000
            or len(ids) != len(set(ids))
            or any(type(k) is not int or not 0 < k < 2**31 for k in ids)
            or any(settings.get(k) == "yes" for k in ("calc_taxes", "enable_coupons"))
            or hook
            in (
                "woocommerce_currency",
                "woocommerce_cart_calculate_fees",
                "woocommerce_product_get_price",
            )
        ):
            return [], None
        cost = self.zone["cost"]
        can_ship = (
            hook != "woocommerce_package_rates"
            and settings.get("ship_to_countries") != "disabled"
            and not self.zone.get("class_cost_1")
            and cost.isdigit()
            and int(cost) > 0
        )
        rows = []
        starts = []
        for pid in sorted(set(ids) & self.skus.keys()):
            p = self.skus[pid]
            if (
                p.get("status", "publish") != "publish"
                or p.get("post_password")
                or p.get("catalog_visibility", "visible") != "visible"
                or p.get("tax_status") == "taxable"
                or p.get("backorders") == "yes"
                or " " in p["sku"]
                or (not p["virtual"] and not can_ship)
            ):
                continue
            sku = p["sku"]
            fee = 0 if p["virtual"] else int(cost)
            available = (
                p.get("stock_quantity", 7) > 0
                and hook != "woocommerce_product_is_in_stock"
            )
            start = p.get("date_on_sale_from")
            end = p.get("date_on_sale_to")
            price = int(p.get("sale_price") or 0)
            live = (
                price
                if price and (not start or at >= start) and (not end or at <= end)
                else 120000
            )
            window = [None] * 3
            if start and end and price and at < end:
                if start > at:
                    starts.append(start)
                else:
                    window = [price, start, end]
            rows.append([pid, sku, 120000, live, fee, available, *window])
        return rows, min(starts, default=None)

    def expected(self, inputs, at, path):
        rows, next_time = self.goods(inputs, at)
        more = False
        if path == "bulletin":
            live = [r for r in rows if r[7] is not None]
            more = len(live) > 300
            selected = sorted(live, key=lambda r: -r[7])[:300]
            rows = sorted(selected, key=lambda r: r[0])
        return {"v": 1, "at": at, "items": rows, "next": next_time, "more": more}


def verify(doc):
    replay(doc)
    ids = doc["ids"]
    need(len(ids) == 305 and sorted(set(ids)) == ids)
    need(all(type(pid) is int and 0 < pid < 2**31 for pid in ids))
    need(doc["version"]["woocommerce"] == "11.4.1")
    terms = Terms(ids)
    events = doc["events"]
    mark = 0
    future_reads = 0
    for name, e in events.items():
        terms.apply(e["input"])
        for path in ["bulletin", "catalog"]:
            r = e[path]
            need(mark <= r["at"] <= r["done"])
            mark = r["done"]
            same(r["customerTableQueries"], 0)
            if name == "before":
                same(r["status"], 404)
                same(r["body"], None)
                continue
            same(r["status"], 200)
            same(r["cache"], "private, no-store, max-age=0")
            at = r["body"]["at"]
            need(type(at) is int and r["at"] // 1000 <= at <= r["done"] // 1000)
            same(r["body"], terms.expected(e["input"], at, path))
            future_reads += int(r["body"]["next"] is not None)
    for path in ["bulletin", "catalog"]:
        plans = [
            {k: v for k, v in events[key][path]["body"].items() if k != "at"}
            for key in ("aOnly", "aRevised", "bInstead")
        ]
        same(plans[0], plans[1])
        same(plans[1], plans[2])
    start, end = doc["start"], doc["end"]
    need(events["announced"]["catalog"]["done"] < start * 1000)
    for key, t in [
        ("first", start),
        ("last", end - 1),
        ("edge", end),
        ("lag", end + 1),
    ]:
        e = events[key]
        need(t * 1000 <= e["bulletin"]["at"] <= e["catalog"]["done"] < (t + 1) * 1000)
        same(e["price"], [120000, 95000 if t <= end else 120000])
    capacity = {}
    for key in (
        "active299",
        "active300",
        "active301",
        "mixed",
        "withdraw",
        "backTo300",
    ):
        e = events[key]
        b = e["bulletin"]["body"]
        rows = e["catalog"]["body"]["items"]
        accepted = [r for r in rows if r[7] is not None]
        omitted = [r[1] for r in accepted if r not in b["items"]]
        same(b["more"], bool(omitted))
        capacity[key] = {
            "active": len(accepted),
            "published": len(b["items"]),
            "more": b["more"],
            "recoveredSku": omitted,
        }
    return {
        "requests": len(events) * 2,
        "pairedCases": len(events),
        "nextExposed": future_reads,
        "futurePlansWithEqualPublicFields": 3,
        "capacity": capacity,
    }


def paired(doc):
    """Compare guest prices and scheduled fields, keeping every observation in its phase."""
    same(doc["inputs"], twin.sources())
    same(doc["packages"], lab.runtime.PACKAGES)
    same(
        doc["plugins"],
        {
            "watchlist": sha256(twin.LEGACY.read_bytes()).hexdigest(),
            "bulletin": sha256(lab.PLUGIN.read_bytes()).hexdigest(),
        },
    )
    same(doc["version"]["woocommerce"], "11.4.1")
    ids = doc["ids"]
    start = doc["start"]
    need(len(ids) == 100 and ids == sorted(set(ids)))
    need(all(type(i) is int and 0 < i < 2**31 for i in ids))
    same(doc["stored"], twin.terms(ids, start))
    windows = {
        "before": (-10, 0),
        "first": (0, 1),
        "second": (4, 5),
        "third": (8, 9),
        "after": (13, 14),
    }
    same(list(doc["pieces"]), list(windows))
    observed = {}
    matches = 0
    for key, (low, high) in windows.items():
        event = doc["pieces"][key]
        at = start + low
        marker = at * 1000
        for route in ("watchlist", "bulletin", "catalog", "store"):
            resp = event[route]
            need(marker <= resp["at"] <= resp["done"] < (start + high) * 1000)
            marker = resp["done"]
            if route != "store":
                same(resp["status"], 200)
                same(resp["customerTableQueries"], 0)
                same(resp["cache"], "private, no-store, max-age=0")
                t = resp["body"]["at"]
                need(type(t) is int and resp["at"] // 1000 <= t <= resp["done"] // 1000)
        old = []
        full = []
        active = []
        upcoming = []
        store = []
        for i, (pid, price, begin, end) in enumerate(doc["stored"]):
            live = begin <= at < end
            sku = f"BU-{i + 1:03d}"
            unit = price if live else 120000
            row = [pid, sku, 120000, unit, 0 if i == 2 else 5000, True]
            plain = row + [None] * 3
            with_dates = row + [price, begin, end]
            store.append([pid, sku, live, str(unit), str(unit)])
            if at < begin:
                upcoming.append(begin)
            old.append(with_dates if at < end else plain)
            full.append(with_dates if live else plain)
            if live:
                active.append(with_dates)
        same(event["store"]["rows"], store)
        for route, rows in [
            ("watchlist", old),
            ("catalog", full),
            ("bulletin", active),
        ]:
            body = event[route]["body"]
            target = {"v": 1, "at": body["at"], "items": rows}
            if route != "watchlist":
                target.update({"next": min(upcoming, default=None), "more": False})
            same(body, target)
        matches += len(store)
        counts = {}
        for route in ("watchlist", "catalog", "bulletin"):
            counts[route] = sum(
                row[7] is not None and row[7] > at
                for row in event[route]["body"]["items"]
            )
        observed[key] = {
            "directFutureRows": counts,
            "active": len(active),
            "nextSecondsFromFirst": min(upcoming) - start if upcoming else None,
        }
    return {
        "traceSha256": PAIR_PIN,
        "requests": 4 * len(windows),
        "catalogAndStoreMatches": matches,
        "observed": observed,
    }


def study():
    raw = TRACE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    pair = PAIR.read_bytes()
    need(sha256(pair).hexdigest() == PAIR_PIN)
    return {
        "traceSha256": PIN,
        **verify(json.loads(raw)),
        "paired": paired(json.loads(pair)),
    }


def check():
    result = study()
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print("Bulletin seller", check())

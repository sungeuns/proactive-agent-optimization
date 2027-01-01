"""Audit individual quotes, exact basket matches and checkout boundary controls."""

import json
import re
import sys
from hashlib import sha256

from . import catch_renew_firstbasket_native_audit as audit
from . import catch_renew_firstbasket_native_trial as lab

need = lab.need
OUT = lab.ROOT / "results/catch-renew-firstbasket-native.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "209eb9bbfde52e54838bef98467c04022fe2053fc843cfe9b099a49077b63dc9"


def strict(value, expected):
    def encode(v):
        return json.dumps(v, sort_keys=True, allow_nan=False, separators=(",", ":"))

    need(encode(value) == encode(expected))


def numbers(values):
    need(all(type(n) is int and n > 0 for n in values))


def listing(record, slots, prices, stock=True, late=False):
    start, end, status, body, n, pages, gz, digest, rows = record
    numbers([start, end, body, gz, n, pages])
    need(start <= end and gz <= body and re.fullmatch("[a-f0-9]{64}", digest))
    strict([status, n, pages], [[200], len(slots), 1])
    strict(rows, [[i, prices[i], stock or i != 0, not late] for i in slots])
    return body, gz


def money(prices, slots, discount, fee, threshold):
    base = sum(prices[i] for i in slots)
    shipping = 0 if base - discount >= threshold else fee
    return [base, discount, shipping, base - discount + shipping]


def basket(
    record,
    key,
    slots,
    prices,
    *,
    prime=False,
    discount=0,
    fee=5000,
    threshold=110000,
    stock=True,
):
    index, start, end, codes, bytes_, items, totals, method, *report = record
    numbers([start, end, bytes_])
    need(start <= end)
    if report:
        (sizes,) = report
        numbers(sizes)
        need(len(sizes) == 2 and sizes[1] < sizes[0] <= bytes_)
        need((bytes_ > sizes[0]) == prime)
    else:
        need(prime)
        sizes = None
    status = (
        [200, 200] + [201] * len(slots) + [200] * bool(discount) + [200]
        if prime
        else [200]
    )
    strict([index, codes], [key, status])
    strict([item[0] for item in items], list(dict.fromkeys(slots)))
    for i, count, p, net in items:
        strict([count, p], [slots.count(i), prices[i]])
        need(type(net) is int and 0 < net <= count * p)
    subtotal = sum(x[3] for x in items)
    desired = money(prices, slots, discount, fee, threshold)
    errors = [] if stock else ["woocommerce_rest_product_out_of_stock"]
    strict(totals, [*desired, errors])
    need(subtotal == desired[0] - discount)
    need(method == ("flat_rate" if desired[2] else "free_shipping"))
    return totals[3], sizes


def aggregate(*pairs):
    return [sum(x) for x in zip(*pairs, strict=True)]


def controls(out):
    slots = [0, 1, 2]
    basket(out["coupon"], 200, slots, lab.PRICES, prime=True, discount=3000)
    basket(out["wrong"], 201, [0, 1, 3], lab.PRICES, prime=True)
    basket(out["double"], 202, [0, 0, 1], lab.PRICES, prime=True)
    basket(out["singleExtra"], 203, [0, 1, 2, 4], lab.PRICES, prime=True)
    return {k: out[k][6][3] for k in ("coupon", "wrong", "double", "singleExtra")}


def groups(out):
    prices = lab.PRICES
    all_slots = list(range(10))
    full = listing(out["full"], all_slots, prices)
    compact = listing(out["compact"], all_slots, prices)
    need(compact[0] < full[0])
    single = []
    charges = []
    for slot, (prime, check) in zip(all_slots, out["singles"], strict=True):
        basket(prime, slot, [slot], prices, prime=True)
        amount, transfer = basket(check, slot, [slot], prices)
        need(prime[2] <= check[1])
        single.append(transfer)
        charges.append(amount)
    stats = {}
    matches = sorted(out["groups"], key=lambda g: g["n"])
    for n, group in zip(lab.SIZES, matches, strict=True):
        strict(group["n"], n)
        slots = list(range(n))
        key = 100 + n
        basket(group["setup"], key, slots, prices, prime=True)
        subset = listing(group["included"], slots, prices)
        total, current = basket(group["fullCart"], key, slots, prices)
        _, filtered = basket(group["reducedCart"], key, slots, prices)
        need(
            group["setup"][2] <= group["fullCart"][1]
            and group["fullCart"][2] <= group["reducedCart"][1]
        )
        need(filtered[0] < current[0])
        stats[str(n)] = {
            "sumOfSeparateCarts": sum(charges[:n]),
            "basketTotal": total,
            "excess": sum(charges[:n]) - total,
            "items": sum(prices[:n]),
            "separateRepeatedFull": aggregate(*([full] * n), *single[:n]),
            "separateSharedCompact": aggregate(compact, *single[:n]),
            "fullBasket": aggregate(full, current),
            "compactPublicBasket": aggregate(compact, current),
            "compactIncludedBasket": aggregate(subset, current),
            "compactBoth": aggregate(compact, filtered),
            "compactIncludedBoth": aggregate(subset, filtered),
            "basketGET": current,
            "basketFieldsGET": filtered,
            "catalogIncludeGET": list(subset),
            "catalogFieldsGET": list(compact),
            "catalogFullGET": list(full),
        }
    return stats


def scenarios(store):
    observed = {}
    slots = [0, 1, 2]
    last = store["singleExtra"][2]
    current = None
    page_hash = store["compact"][7]
    need(set(store["scenarios"]) == {s[0] for s in lab.STEPS})
    for i, (name, change, fee, threshold, stock) in enumerate(lab.STEPS):
        run = store["scenarios"][name]
        added = {"fresh"} if stock else {"hidden", "again"}
        need(set(run) == {"term", "page", "cart", "coupon"} | added)
        term = run["term"]
        if name in ("threshold", "delivery", "thresholdBack"):
            strict(term, [fee, threshold])
        else:
            need(last <= term["at"] <= run["page"][0])
            need(
                term["until"] - term["at"]
                in ((4, 5) if name == "short" else (299, 300))
            )
            current = term["until"]
        prices = [lab.PRICES[0] + change, *lab.PRICES[1:]]
        listing(run["page"], range(10), prices, stock)
        need((run["page"][7] == page_hash) == (stock and not change))
        need(last <= run["page"][0] <= run["page"][1] <= run["cart"][1])
        need(run["cart"][2] <= run["coupon"][1])
        args = {"fee": fee, "threshold": threshold, "stock": stock}
        amount, _ = basket(run["cart"], 103, slots, prices, **args)
        discounted, _ = basket(run["coupon"], 200, slots, prices, discount=3000, **args)
        if stock:
            fresh, _ = basket(run["fresh"], 300 + i, slots, prices, prime=True, **args)
            need(fresh == amount and run["coupon"][2] <= run["fresh"][1])
            last = run["fresh"][2]
        else:
            listing(run["hidden"], range(1, 10), prices, stock)
            need(
                run["coupon"][2]
                <= run["hidden"][0]
                <= run["hidden"][1]
                <= run["again"][1]
            )
            basket(run["again"], 103, slots, prices, **args)
            last = run["again"][2]
        need(last < current)
        observed[name] = {
            "items": sum(prices[:3]),
            "fee": fee,
            "threshold": threshold,
            "cart": amount,
            "couponCart": discounted,
            "couponEffect": discounted - amount,
            "available": stock,
            "samePublicBody": run["page"][7] == page_hash,
        }
    late = store["late"]
    prices = [120000] * 10
    listing(late["page"], range(10), prices, True, True)
    need(current < late["page"][0] <= late["page"][1] <= late["cart"][1])
    need(late["cart"][2] <= late["fresh"][1])
    amount, _ = basket(late["cart"], 103, slots, prices)
    fresh, _ = basket(late["fresh"], 400, slots, prices, prime=True)
    need(amount == fresh)
    return {"scenarios": observed, "afterExpiry": amount}


def single(store, zone):
    version = store["version"]
    strict(
        [version["wordpress"], version["woocommerce"], version["timezone"]],
        ["7.2", "11.4.1", zone],
    )
    strict(store["orders"], [0])
    ids = store["ids"]
    numbers(ids)
    need(len(ids) == 10 and ids == sorted(set(ids)))
    initial = store["initial"]
    need(299 <= initial["until"] - initial["at"] <= 300)
    need(initial["at"] <= store["full"][0] <= store["full"][1] <= store["compact"][0])
    last = store["compact"][1]
    for prime, check in store["singles"]:
        need(last <= prime[1] <= prime[2] <= check[1])
        last = check[2]
    widths = list(lab.SIZES)
    strict([x["n"] for x in store["groups"]], widths if zone == "UTC" else widths[::-1])
    for g in store["groups"]:
        need(
            last
            <= g["setup"][1]
            <= g["setup"][2]
            <= g["included"][0]
            <= g["included"][1]
            <= g["fullCart"][1]
        )
        last = g["reducedCart"][2]
    for key in ("coupon", "wrong", "double", "singleExtra"):
        need(last <= store[key][1] <= store[key][2] < initial["until"])
        last = store[key][2]
    return {"groups": groups(store), "controls": controls(store), **scenarios(store)}


def summarize(data):
    strict(data["sources"], lab.sources())
    a, b = data["stores"]
    result = single(a, "UTC")
    strict(result, single(b, "Asia/Seoul"))
    return {
        "scope": "Per-store body sizes [raw,gzip6]. Two local fixtures agreed. Repeated requests use measured per-read sizes. No human display or push.",
        "orders": 0,
        **result,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    result = summarize(frozen())
    result["timing"] = audit.summarize(audit.frozen(), sys.modules[__name__])
    strict(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    checked = check()
    print(
        json.dumps(
            {
                "three": checked["scenarios"]["edge"],
                "ten": checked["groups"]["10"]["basketTotal"],
                "timingEdits": checked["timing"]["edits"],
            }
        )
    )

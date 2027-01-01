"""Reconcile issued periods, native cart totals and independent control sessions."""

import json
import sys
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstcover_native_cache as cache
from . import catch_renew_firstcover_native_trial as lab

need = lab.need
OUT = lab.ROOT / "results/catch-renew-firstcover-native.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "b44041876b5f971d9f4338ad19819220e86ecdef9ca85b27d3fe2cb70bc46603"
PRICES = [60000, 50000, 50000]


def strict(actual, expected):
    def encode(value):
        return json.dumps(value, allow_nan=False, sort_keys=True)

    need(encode(actual) == encode(expected))


def number(value, minimum=0):
    need(type(value) is int and value >= minimum)
    return value


def cart(
    trace,
    key,
    slots=(0, 1),
    prices=PRICES,
    *,
    fee=0,
    discount=0,
    stock=True,
    method=None,
):
    rows = []
    names = list(dict.fromkeys(slots))
    gross = sum(prices[i] for i in slots)
    for i in names:
        n = slots.count(i)
        rows.append([i, n, prices[i], prices[i] * n])
    items = trace[5]
    if discount:
        strict([row[:3] for row in items], [row[:3] for row in rows])
        need(
            all(
                0 < number(row[-1]) <= base[-1]
                for row, base in zip(items, rows, strict=True)
            )
        )
        need(sum(item[-1] for item in items) == gross - discount)
    else:
        strict(items, rows)
    errors = [] if stock else ["woocommerce_rest_product_out_of_stock"]
    strict(trace[0], key)
    strict(trace[6], [gross, discount, fee, gross + fee - discount, errors])
    strict(trace[7], method or ("flat_rate" if fee else "free_shipping"))
    return gross + fee - discount


def offered(
    record, key, slots=(0, 1), prices=PRICES, *, ok, period, saved=None, **terms
):
    money = cart(record["cart"], key, slots, prices, **terms)
    strict([record["issued_ms"], record["until_ms"]], period)
    strict(record["ok"], ok)
    if saved is not None:
        at = number(record["at_ms"], 1)
        if ok:
            need(period[0] <= at < period[1])
        strict(record["saved"], saved)
    return money


def timeline(store, zone):
    version = store["version"]
    strict(
        [version["wordpress"], version["woocommerce"], version["timezone"]],
        ["7.2", "11.4.1", zone],
    )
    last = 0
    records = {}
    sale = 0
    expected = (row for row in lab.script(zone) if row[1] != "wait")
    http = 0
    for (name, op, params), event in zip(expected, store["entries"], strict=True):
        label, action, args, start, end, result = event
        if name == "deadline":
            need(2999 <= args["deadline_ms"] - start <= 3000)
            params["deadline_ms"] = args["deadline_ms"]
        strict([label, action, args], [name, op, params])
        need(last <= number(start, 1) <= number(end, 1))
        last = end
        records[name] = result
        if op == "seed":
            ids = result["ids"]
            need(len(ids) == 3 and ids == sorted(set(ids)))
            for i in ids:
                number(i, 1)
        elif op == "commit":
            need(start // 1000 <= result["at"] <= end // 1000)
            sale = result["until"]
            need(179 <= sale - result["at"] <= 180)
        elif op == "rates":
            strict(result, [args["fee"], args["threshold"]])
        elif op == "end":
            strict(result, [0])
        else:
            need(end < sale * 1000)
            codes = [200]
            if op == "basket":
                trace = result
                codes += (
                    [200]
                    + [201] * len(args["slots"])
                    + [200] * bool(args.get("coupon"))
                    + [200]
                )
            else:
                trace = result["cart"]
                mandatory = {"cart", "issued_ms", "until_ms", "ok"}
                if op == "cover":
                    if result["ok"]:
                        at = number(result["issued_ms"])
                        need(start <= at <= end)
                        expected_end = min(
                            sale * 1000,
                            at + args["ttl_ms"],
                            args.get("deadline_ms", sale * 1000),
                        )
                        strict(result["until_ms"], expected_end)
                else:
                    mandatory.update({"at_ms", "saved"})
                    need(start <= number(result["at_ms"]) <= end)
                    if op == "adjust":
                        codes.append(201 if "extra" in args else 200)
                need(set(result) == mandatory)
            need(
                len(trace) == 8
                and start // 1000 <= number(trace[1]) <= number(trace[2]) <= end // 1000
            )
            number(trace[4], 1)
            strict(trace[3], codes)
            http += len(codes)
    return records, http


def grant(result, key):
    period = [number(result["issued_ms"], 1), number(result["until_ms"], 1)]
    need(period[0] < period[1])
    offered(result, key, ok=True, period=period)
    return period


def pairs(rows):
    for i in (0, 1):
        cart(rows[f"pair{i}"], i)
    period = grant(rows["issue"], 0)
    offered(rows["repeat"], 0, ok=False, period=period)
    observations = {}
    totals = Counter()
    for name, p, q, threshold, rate, stock in lab.SCENARIOS:
        normal = p + q >= threshold
        shipping = 0 if normal else rate
        allowed = stock and p <= 60000 and q <= 50000 and (normal or 0 < rate <= 5000)
        saved = shipping if allowed else 0
        prices = [p, q]
        a = rows[name + "/0"]
        b = rows[name + "/1"]
        need(period[0] <= a["at_ms"] < period[1])
        baseline = offered(
            b,
            1,
            prices=prices,
            ok=False,
            period=[0, 0],
            saved=0,
            fee=shipping,
            stock=stock,
            method="free_shipping" if normal else "flat_rate",
        )
        amount = offered(
            a,
            0,
            prices=prices,
            ok=allowed,
            period=period,
            saved=saved,
            fee=shipping - saved,
            stock=stock,
            method="free_shipping" if normal or saved else "flat_rate",
        )
        need(baseline - amount == saved)
        observations[name] = {
            "covered": amount,
            "untouched": baseline,
            "credit": saved,
            "valid": allowed,
            "stock": stock,
        }
        totals.update(
            windows=1,
            accepted=int(allowed),
            independentWithinLimit=int(stock and baseline <= 110000),
            protectedWithinLimit=int(stock and amount <= 110000),
            extraWithinLimit=int(stock and amount <= 110000 < baseline),
            creditEvents=int(saved > 0),
            potentialCredit=saved,
        )
    return totals, observations


def guards(rows):
    offered(rows["move"], 5, ok=False, period=[0, 0], saved=0)
    for key, slots in [
        (2, [0, 2]),
        (3, [0, 0, 1]),
        (4, [0, 1]),
        (5, [0, 1]),
        (6, [0, 1]),
    ]:
        kw = {"discount": 3000, "fee": 5000} if key == 4 else {}
        cart(rows[f"bad{key}"], key, slots, **kw)
        offered(rows[f"denied{key}"], key, slots, ok=False, period=[0, 0], **kw)
    for key, slots in [(7, [0, 1]), (8, [0, 0, 1]), (9, [0, 1, 2]), (10, [0, 1])]:
        cart(rows[f"start{key}"], key)
        period = grant(rows[f"attached{key}"], key)
        offered(rows[f"before{key}"], key, ok=True, period=period, saved=5000)
        for label in ("edit", "after"):
            item = rows[label + str(key)]
            need(period[0] <= item["at_ms"] < period[1])
            offered(
                item,
                key,
                slots,
                ok=False,
                period=period,
                saved=0,
                fee=5000,
                discount=3000 if key == 10 else 0,
            )
        if key == 7:
            for label in ("return", "resume"):
                offered(rows[label], key, ok=True, period=period, saved=5000)
    for key, label in [(11, "deadline"), (12, "short")]:
        cart(rows[f"window{key}"], key)
        period = grant(rows[label], key)
        for moment in ("valid", "again"):
            saved = 0 if key == 12 and moment == "again" else 5000
            offered(rows[moment + str(key)], key, ok=True, period=period, saved=saved)
        for moment in ("expired", "fresh"):
            row = rows[moment + str(key)]
            need(row["at_ms"] >= period[1])
            stale = key == 12 and moment == "expired"
            offered(
                row, key, ok=False, period=period, saved=0, fee=0 if stale else 5000
            )
        offered(rows[f"noRenew{key}"], key, ok=False, period=period)
    return Counter(
        deniedIssues=5,
        deniedRenewals=3,
        unsupportedEdits=4,
        restored=1,
        expiredFresh=2,
        expiredCachedWrong=1,
    )


def summarize(data):
    strict(data["sources"], lab.sources())
    totals = Counter()
    controls = Counter()
    cases = None
    for shop, zone in zip(data["stores"], lab.ZONES, strict=True):
        rows, http = timeline(shop, zone)
        group, observations = pairs(rows)
        if cases is None:
            cases = observations
        strict(observations, cases)
        totals.update(group)
        controls.update(guards(rows))
        controls.update(cartRequests=http, stores=1, orders=0)
    return {
        "scope": "Two isolated stores. Potential support per observed quote, no purchases or deliveries. The same sessions recur.",
        "total": totals,
        "perStore": cases,
        "controls": controls,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    result = summarize(frozen())
    result["matchedExpiry"] = cache.summarize(cache.frozen(), sys.modules[__name__])
    strict(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    result = check()
    print(json.dumps({k: result[k] for k in ("total", "controls", "matchedExpiry")}))

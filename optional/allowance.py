"""Compare a fixed coupon's delivery cutoff with anonymous catalog and cart reads."""

import argparse
import hashlib
import html
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

from tools.sale_times import require, unique

from . import bookmark as b
from . import fold

BOOT = """
if ($role==='url_woo' && isset($input['approval'])) {
    define('OFFERWATCH_DELIVERY',$input['approval']);
    if (!empty($input['optin'])) define('OFFERWATCH_ALLOWANCE','KR-one-fixed-1');
    if (!empty($input['cookie'])) $_COOKIE['local_test']='present';
}
"""
FEE = 15000
DISCOUNT = 10000
BUDGET = 99000
PRICES = [100200 + i * 800 for i in range(12)]
PROFILE = "KR-one-fixed-1"


def setup(ask, req):
    ids = req("seed", seeds=b.u.seeds(12))
    ask("seed", items=[], before_coupon=False)
    req("style", style="normal")
    req("theme", theme="ipsum")
    ids = {k: v for k, v in ids.items() if k.startswith("bulk")}
    for i, price in zip(ids.values(), PRICES, strict=True):
        ask("update", id=i, price=price)
    idx = req("index", ids=ids)
    idx["approval"] = {
        "until": int(time.time()) + 7200,
        "profile": "KR-single-no-extras-v1",
        "items": {str(v["id"]): v["sku"] for v in idx["rows"].values()},
    }
    return idx


ROOT = b.runtime.ROOT
OUT = ROOT / "results/measured/allowance.json"
LABEL = "offerwatch-allowance"
MODES = ["unit", "shipping", "high", "table", "rule", "extension"]
WINDOW = 3800
TRIALS = [
    (f"step{i}", PRICES[i] - DISCOUNT, FEE, False)
    for i in (5, 11, 3, 8, 2, 0, 7, 10, 4, 1, 9, 6)
] + [
    ("outside", 100000, FEE, False),
    ("free", 90000, FEE, False),
    ("before", 100000, FEE, True),
    ("cheaper", 100000, 5000, False),
    ("between", 95001, FEE, False),
]


def sources():
    return {
        n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest()
        for n in [
            "research/allowance-plan.ko.md",
            "tools/bookmark.cjs",
            "tools/allowance.cjs",
            "optional/allowance.cjs",
            "woocommerce/offerwatch-allowance/offerwatch-allowance.php",
            "woocommerce/offerwatch-delivery/offerwatch-delivery.php",
            "optional/woo/fixture.php",
            "optional/woo/rest.php",
            "optional/bookmark.php",
        ]
    }


def table(rows):
    def cells(tag, values):
        return (
            "<tr>"
            + "".join(f"<{tag}>" + html.escape(str(v)) + f"</{tag}>" for v in values)
            + "</tr>"
        )

    return (
        "<table><thead>"
        + cells("th", rows[0].keys())
        + "</thead><tbody>"
        + "".join(cells("td", r.values()) for r in rows)
        + "</tbody></table>"
    )


def now():
    return time.time_ns() // 1000000


def measure():
    with (
        b.shop(allowance=True) as (ask, req),
        fold.observer(allowance=True) as (browser, send, get),
        ThreadPoolExecutor(max_workers=6) as pool,
    ):
        require(
            req("install_allowance") == ["offerwatch-delivery", "offerwatch-allowance"]
        )
        idx = setup(ask, req)
        items = []
        for row in idx["rows"].values():
            page = req("page", uri=b.uri(row["url"]))
            send({"op": "capture", "url": row["url"], "html": page["html"]})
            item = get()
            require(all(item[k] == row[k] for k in ("sku", "id", "url")))
            items.append(item)
        ids = [x["id"] for x in items]

        def fetch(url, optin=True, **kwargs):
            return req(
                "rest",
                uri=b.uri(url),
                approval=kwargs.pop("approval", idx["approval"]),
                optin=optin,
                **kwargs,
            )

        def quote(i):
            return b.guest(ask, i)

        trials = {}
        for label, threshold, cost, before in TRIALS:
            fees = ask("terms", cost=cost, threshold=threshold, before_coupon=before)
            require(
                fees == {"fee": cost, "minimum": threshold, "before_coupon": before}
            )
            tag = secrets.token_hex(16)
            start = now()
            end = start + WINDOW
            rule = {
                "mode": "required",
                "budget": BUDGET,
                "discount": DISCOUNT,
                "authorized": True,
                "end": (end + 999) // 1000,
            }
            send(
                {"op": "start", "items": items, "rule": rule, "end": end, "check": tag}
            )
            urls = get()
            raw = dict(
                zip(
                    urls,
                    pool.map(
                        lambda k, urls=urls: fetch(urls[k], k == "extension"), urls
                    ),
                    strict=True,
                )
            )
            replies = {
                k: {"url": urls[k], "status": v["status"], "rows": v["rows"]}
                for k, v in raw.items()
            }
            require(all(x["status"] == 200 for x in raw.values()))
            rates = [p["extensions"][LABEL] for p in raw["extension"]["rows"]]
            baseline = [
                p["extensions"]["offerwatch-delivery"] for p in raw["shipping"]["rows"]
            ]
            markup = table(rates)
            send(
                {
                    "op": "select",
                    **replies,
                    "html": markup,
                    "fees": {"before": before, "threshold": threshold, "fee": cost},
                }
            )
            choice = get()
            chosen = [k for k, id in choice.items() if id is not None]

            def receipt(k, choice=choice, tag=tag):
                return {
                    "id": choice[k],
                    "cart": quote(choice[k]),
                    "checked": int(time.time()),
                    "check": tag,
                }

            receipts = dict(zip(chosen, pool.map(receipt, chosen), strict=True))
            send({"op": "show", "receipts": receipts})
            require(get()["ok"])
            sent = now() - start
            send({"op": "finish"})
            screen = get()
            truth = list(pool.map(quote, ids))
            trials[label] = {
                "fees": fees,
                "start": start,
                "tag": tag,
                "rates": rates,
                "prior": baseline,
                "bytes": {k: v["bytes"] for k, v in raw.items()}
                | {"tableOnly": len(markup.encode())},
                "choice": choice,
                "receipts": receipts,
                "sent": sent,
                "screen": screen,
                "truth": truth,
            }
            print(label, choice["extension"], len(screen["writes"]), sent, flush=True)
        controls = {}
        url = urls["extension"]

        def count(resp):
            require(resp["status"] == 200 and len(resp["rows"]) == len(items))
            return sum(
                bool((x.get("extensions") or {}).get(LABEL)) for x in resp["rows"]
            )

        for label, kwargs in [
            ("disabled", {"optin": False}),
            ("cookie", {"cookie": True}),
            (
                "expired",
                {"approval": idx["approval"] | {"until": int(time.time()) - 1}},
            ),
            ("unlisted", {"approval": idx["approval"] | {"items": {}}}),
        ]:
            controls[label] = count(fetch(url, **kwargs))
        controls["untagged"] = count(fetch(url.split("&offerwatch_check=")[0]))
        ask("update", id=ids[0], stock=False)
        controls["stock"] = count(fetch(url))
        controls["invalid"] = ask(
            "rest", id=ids[1], coupon="notissued", postcode="04524"
        )["status"]
        controls["orders"] = ask("orders")["count"]
        print(controls, flush=True)
        return {
            "sources": sources(),
            "browser": browser,
            "items": items,
            "trials": trials,
            "controls": controls,
        }


def comparison(trial):
    """Replay sequential searches against all separate ground-truth carts."""
    carts = trial["truth"]
    candidates = [i for i, c in enumerate(carts) if c["total"] <= BUDGET]
    winner = min(candidates, key=lambda i: (carts[i]["total"], i), default=None)
    # Evaluate by public lower bounds until no remaining subtotal can improve.
    order = sorted(
        range(len(carts)),
        key=lambda i: PRICES[i] - DISCOUNT + trial["prior"][i]["shipping"],
    )
    count = 0
    best = None
    for i in order:
        limit = PRICES[i] - DISCOUNT + trial["prior"][i]["shipping"]
        if limit > BUDGET or best is not None and limit >= carts[best]["total"]:
            break
        count += 1
        if carts[i]["total"] <= BUDGET and (
            best is None or carts[i]["total"] < carts[best]["total"]
        ):
            best = i
    require(best == winner)
    # For this shop, all paid methods cost the same. Find first free index.
    lo, hi = 0, len(carts)
    seen = set()
    while lo < hi:
        mid = (lo + hi) // 2
        seen.add(mid)
        if carts[mid]["shipping"] == 0:
            hi = mid
        else:
            lo = mid + 1
    if PRICES[0] - DISCOUNT + trial["fees"]["fee"] <= BUDGET:
        seen.add(0)
    require(winner is None or winner in seen)
    return {"winner": winner, "ordered": count, "binary": len(seen)}


def check(data):
    require(data["sources"] == sources())
    items = data["items"]
    require(len(items) == 12 and len({x["id"] for x in items}) == 12)
    for i, item in enumerate(items, 1):
        require(
            item
            == {
                "origin": b.HOST,
                "root": b.HOST + "/wp-json/",
                "url": b.HOST + f"/product/light-{i:03}/",
                "sku": f"L-BULK{i:03}",
                "id": 19 + i,
            }
        )
    require(
        data["controls"]
        == {
            "disabled": 0,
            "cookie": 0,
            "expired": 0,
            "unlisted": 0,
            "untagged": 0,
            "stock": 11,
            "invalid": "coupon_rejected",
            "orders": 0,
        }
    )
    require(list(data["trials"]) == [x[0] for x in TRIALS])
    tags = set()
    last = 0
    for label, t, fee, before in TRIALS:
        tr = data["trials"][label]
        start = tr["start"]
        require(start >= last and 0 < tr["sent"] < WINDOW)
        last = start + WINDOW
        require(tr["fees"] == {"fee": fee, "minimum": t, "before_coupon": before})
        tag = tr["tag"]
        require(len(tag) == 32 and int(tag, 16) >= 0 and tag not in tags)
        tags.add(tag)
        require(
            set(tr["bytes"]) == {"unit", "shipping", "extension", "tableOnly"}
            and min(tr["bytes"].values()) > 0
        )
        for price, item, rate, prior, cart in zip(
            PRICES, items, tr["rates"], tr["prior"], tr["truth"], strict=True
        ):
            require(
                all(
                    x["id"] == item["id"]
                    and x["sku"] == item["sku"]
                    and x["check"] == tag
                    and x["unit"] == price
                    and x["shipping"] == 0
                    and start // 1000
                    <= x["read"]
                    <= (start + tr["sent"]) // 1000
                    < x["until"]
                    for x in (rate, prior)
                )
            )
            require(
                prior["profile"] == "KR-single-no-extras-v1" and prior["total"] == price
            )
            require(
                rate["profile"] == PROFILE
                and rate["flat"] == fee
                and rate["through"] == (price if before else price - t)
                and rate["until"] == rate["read"] + 60
            )
            ship = 0 if (price if before else price - DISCOUNT) >= t else fee
            require(
                cart
                == {
                    "status": "ready",
                    "sku": item["sku"],
                    "currency": "KRW",
                    "decimals": 0,
                    "count": 1,
                    "coupon_applied": True,
                    "shipping": ship,
                    "discount": DISCOUNT,
                    "tax": 0,
                    "total": price + ship - DISCOUNT,
                }
            )
        winner = comparison(tr)["winner"]
        require(set(tr["choice"]) == set(MODES))
        expected = []
        screen = tr["screen"]
        require(
            screen["late"] == 0
            and screen["frames"] >= 38
            and set(screen["first"]) == set(screen["visible"]) == set(MODES)
        )
        require(
            set(tr["receipts"]) == {m for m, i in tr["choice"].items() if i is not None}
        )
        for m in MODES:
            selected = {"unit": 0, "shipping": 0, "high": 11}.get(m, winner)
            require(
                tr["choice"][m]
                == (items[selected]["id"] if selected is not None else None)
            )
            if selected is not None:
                receipt = tr["receipts"][m]
                require(
                    receipt["id"] == tr["choice"][m]
                    and receipt["cart"] == tr["truth"][selected]
                    and receipt["check"] == tag
                    and start // 1000
                    <= receipt["checked"]
                    <= (start + tr["sent"]) // 1000
                )
            visible = screen["visible"][m]
            first = screen["first"][m]
            if selected is not None and tr["truth"][selected]["total"] <= BUDGET:
                require(500 <= visible and start <= first and first + visible < last)
                expected.append(
                    {
                        "mode": m,
                        "sku": items[selected]["sku"],
                        "total": tr["truth"][selected]["total"],
                    }
                )
            else:
                require(visible == 0 and first is None)
        require(screen["writes"] == expected)
    return data


def totals(data):
    rows = [data["trials"][f"step{i}"] for i in range(len(PRICES))]
    comps = [comparison(row) for row in rows]
    result = {k: sum(x[k] for x in comps) for k in ("ordered", "binary")}
    for m in MODES:
        result[m] = {
            "best": sum(
                r["screen"]["visible"][m] >= 500
                and r["choice"][m] == data["items"][c["winner"]]["id"]
                for r, c in zip(rows, comps, strict=True)
            ),
            "any": sum(r["screen"]["visible"][m] >= 500 for r in rows),
            "carts": sum(m in r["receipts"] for r in rows),
        }
    return result


def load():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return check(json.loads(raw, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = check(measure()) if args.measure else load()
    print(totals(data))


PIN = "fb168fc24efebf0b134778dd2ffc27eae5f04b03b5314ca5e3abce39126f5e80"
if __name__ == "__main__":
    main()

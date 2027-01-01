"""Coupon changes invisible to anonymous delivery quotes in an isolated Woo shop."""

import argparse
import json
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/recheck-coupon.json"
PLAN = ROOT / "research/recheck-coupon-plan.ko.md"
PHP = Path(__file__).with_suffix(".php")
THRESHOLD = 94200
BUDGET = 99000
STAGES = [
    "open",
    "block6",
    "block67",
    "last",
    "both",
    "again",
    "expired",
    "restricted",
    "restored",
]
PIN = "9dfb2d83de538800685a8066df1b2edfbbba757d42c1ae32938d94092dab7bcc"

# Extends only the lab's temporary bootstrap string, before WP loads.
HOOK = """
if ($role==='rc_coupon') {
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($input) {
            require _LAB_PHP_;
            ow_reply(rc_fixture_coupon($input['stage']));
        },'accepted_args'=>0];
}
""".replace("_LAB_PHP_", json.dumps(str(PHP)))

JS = """
const a=require('./tools/allowance.cjs');
const {items,check,input,receipt,now}=JSON.parse(require('fs').readFileSync(0,'utf8'));
if (!input) console.log(JSON.stringify(a.plan(items,check)));
else console.log(JSON.stringify({chosen:a.next(input,now),accepted:a.confirm(input,receipt,now)}));
"""


def agent(**kwargs):
    p = subprocess.run(
        ["node", "-e", JS],
        cwd=ROOT,
        input=json.dumps(kwargs),
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return json.loads(p.stdout, object_pairs_hook=unique)


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            PLAN,
            PHP,
            ROOT / "tools/allowance.cjs",
            ROOT / "tools/bookmark.cjs",
            ROOT / "woocommerce/offerwatch-allowance/offerwatch-allowance.php",
            ROOT / "woocommerce/offerwatch-delivery/offerwatch-delivery.php",
            ROOT / "optional/woo/fixture.php",
            ROOT / "optional/woo/rest.php",
        ]
    }


def project(r, sku):
    if r["status"] == "coupon_rejected":
        require(r["total"] is None and not r["coupon_applied"])
        return None
    require(
        r["status"] == "ready"
        and r["sku"] == sku
        and r["count"] == 1
        and r["currency"] == "KRW"
        and r["decimals"] == 0
        and r["tax"] == 0
        and r["coupon_applied"] == (r["discount"] > 0)
    )
    return [r["discount"], r["shipping"], r["total"]]


def winner(rows):
    best = min(
        ((r[2], i) for i, r in enumerate(rows, 1) if r and r[2] <= BUDGET), default=None
    )
    return best[1] if best else None


def measure():
    from . import allowance as a
    from . import bookmark as b

    data = {"sources": sources(), "states": {}, "changes": []}
    with (
        patch.object(a, "BOOT", a.BOOT + HOOK),
        b.shop(allowance=True) as (ask, req),
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        require(
            req("install_allowance") == ["offerwatch-delivery", "offerwatch-allowance"]
        )
        data["versions"] = ask("versions")
        idx = a.setup(ask, req)
        data["defaults"] = ask("rc_coupon", stage="describe")
        data["terms"] = ask(
            "terms", cost=15000, threshold=THRESHOLD, before_coupon=False
        )
        items = [
            {
                "origin": b.HOST,
                "root": idx["root"],
                "id": r["id"],
                "url": r["url"],
                "sku": r["sku"],
            }
            for r in idx["rows"].values()
        ]
        require(
            len(items) == 12
            and [x["sku"] for x in items] == [f"L-BULK{i:03d}" for i in range(1, 13)]
        )

        def guest(i):
            return b.guest(ask, items[i - 1]["id"])

        def cart(i):
            return project(guest(i), items[i - 1]["sku"])

        def plain(item):
            return project(ask("rest", id=item["id"]), item["sku"])

        data["plain"] = list(pool.map(plain, items))
        baseline = None
        prior_request = None
        for index, stage in enumerate(STAGES):
            if index:
                # Re-quote just before the change. Keep the original read and
                # quote timestamp unchanged when asking the client after it.
                previous = data["states"][STAGES[index - 1]]["carts"]
                selected = winner(previous) or 6
                item = items[selected - 1]
                actual = guest(selected)
                checked = time.time_ns() // 1000000
                receipt = {
                    "id": item["id"],
                    "cart": actual,
                    "checked": checked // 1000,
                    "check": prior_request["check"],
                }
                old = project(actual, item["sku"])
                require(old == previous[selected - 1])
                require(ask("rc_coupon", stage=stage) == {"stage": stage})
                changed = time.time_ns() // 1000000
                decision = agent(
                    input=prior_request, receipt=receipt, now=changed // 1000
                )
                answered = time.time_ns() // 1000000
                fresh = cart(selected)
                require(decision["chosen"]["id"] == items[5]["id"])
                if decision["accepted"]:
                    require(
                        decision["accepted"]
                        == {"id": item["id"], "sku": item["sku"], "total": old[2]}
                    )
                data["changes"].append(
                    {
                        "to": stage,
                        "selected": selected,
                        "before": old,
                        "after": fresh,
                        "accepted": bool(decision["accepted"]),
                        "writeMs": changed - checked,
                        "decisionMs": answered - checked,
                    }
                )
            tag = secrets.token_hex(16)
            url = agent(items=items, check=tag)
            read = req("rest", uri=b.uri(url), approval=idx["approval"], optin=True)
            reply = {"url": url, "status": read["status"], "rows": read["rows"]}
            now = int(time.time())
            prior_request = {
                "items": items,
                "check": tag,
                "reply": reply,
                "rule": {
                    "mode": "required",
                    "budget": BUDGET,
                    "discount": 10000,
                    "authorized": True,
                    "end": now + 60,
                },
            }
            require(reply["status"] == 200 and len(reply["rows"]) == 12)
            stable = json.loads(json.dumps(reply["rows"]))
            for r in stable:
                require(a.LABEL in r["extensions"])
                for key, ext in r["extensions"].items():
                    if key == a.LABEL:
                        require(ext["until"] <= ext["read"] + 60)
                    require(key in (a.LABEL, "offerwatch-delivery"))
                    require(
                        ext.pop("check") == tag
                        and ext.pop("read") <= now < ext.pop("until")
                    )
                    require(r["extensions"][key]["id"] == r["id"])
            if baseline is None:
                baseline = stable
                data["rates"] = [r["extensions"][a.LABEL] for r in stable]
            require(stable == baseline)
            fingerprint = sha256(
                json.dumps(stable, sort_keys=True).encode()
            ).hexdigest()
            carts = list(pool.map(cart, range(1, 13)))
            data["states"][stage] = {
                "public": fingerprint,
                "carts": carts,
                "winner": winner(carts),
            }
            print(stage, winner(carts), flush=True)
        data["orders"] = ask("orders")["count"]
    return data


def order(rates):
    """Only this profile with one valid 10,000 won fixed-cart coupon."""
    pairs = []
    for i, r in enumerate(rates, 1):
        needed = r["unit"] - 10000 + (0 if r["through"] >= 10000 else r["flat"])
        if needed <= BUDGET:
            pairs.append((needed, i))
    return sorted(pairs)


def replay(rates, carts, limit):
    """Counterfactual only: eligibility is held fixed during an entire search.

    Null is a measured coupon rejection for this product, never a timeout.
    A different quote is an unresolved condition, not permission to skip.
    """
    seen = 0
    for amount, i in order(rates):
        if seen >= limit:
            return {"state": "hold", "item": None, "reads": seen}
        seen += 1
        cart = carts[i - 1]
        if cart is None:
            continue
        expected = [10000, amount + 10000 - rates[i - 1]["unit"], amount]
        if cart != expected:
            return {"state": "hold", "item": None, "reads": seen}
        return {"state": "quoted", "item": i, "reads": seen}
    return {"state": "exhausted", "item": None, "reads": seen}


def report(data):
    rates = data["rates"]
    states = data["states"]
    winners = [v["winner"] for v in states.values()]
    policy = {}
    for limit in (1, 2, 3, 7):
        results = [replay(rates, v["carts"], limit) for v in states.values()]
        require(
            all(
                r["state"] == "hold" or r["item"] == w
                for r, w in zip(results, winners, strict=True)
            )
        )
        policy[str(limit)] = {
            "readCarts": sum(r["reads"] for r in results),
            "winners": sum(r["item"] is not None for r in results),
            "held": sum(r["state"] == "hold" for r in results),
            "exhausted": sum(r["state"] == "exhausted" for r in results),
        }
    valid = [c for c in data["changes"] if c["before"] is not None]
    return {
        "actualCarts": len(states) * len(rates)
        + len(data["plain"])
        + 2 * len(data["changes"]),
        "staticWinners": sum(w is not None for w in winners),
        "staticEligibleReads": len(states) * len(order(rates)),
        "staticReplay": policy,
        "beforeValid": len(valid),
        "nowRejected": sum(c["after"] is None for c in valid),
        "unchangedButNotCheapest": sum(
            c["before"] == c["after"] and c["selected"] != states[c["to"]]["winner"]
            for c in valid
        ),
        "oldCartAcceptedAfterExclusion": [
            c["to"] for c in valid if c["accepted"] and c["after"] is None
        ],
    }


def check(data):
    require(data["sources"] == sources() and data["orders"] == 0)
    require(
        data["terms"] == {"fee": 15000, "minimum": THRESHOLD, "before_coupon": False}
    )
    require(data["versions"]["woocommerce"] == "11.4.1")
    rates = data["rates"]
    require(len(rates) == 12 and len({r["id"] for r in rates}) == 12)
    for i, r in enumerate(rates, 1):
        unit = 100200 + 800 * (i - 1)
        require(
            (r["profile"], r["sku"], r["unit"], r["shipping"], r["flat"], r["through"])
            == ("KR-one-fixed-1", f"L-BULK{i:03d}", unit, 0, 15000, unit - THRESHOLD)
        )
    require(data["plain"] == [[0, 0, r["unit"]] for r in rates])
    states = data["states"]
    require(list(states) == STAGES and len({s["public"] for s in states.values()}) == 1)
    all_items = set(range(1, 13))
    supported = {
        "block6": all_items - {6},
        "block67": all_items - {6, 7},
        "last": {12},
        "both": {6, 12},
        "expired": set(),
        "restricted": set(),
    }
    for name, v in states.items():
        allowed = supported.get(name, all_items)
        for i, (r, c) in enumerate(zip(rates, v["carts"], strict=True), 1):
            if i not in allowed:
                require(c is None)
            else:
                subtotal = r["unit"] - 10000
                fee = 15000 if subtotal < THRESHOLD else 0
                require(c == [10000, fee, subtotal + fee])
        require(v["winner"] == winner(v["carts"]))
    for before, after, c in zip(STAGES[:-1], STAGES[1:], data["changes"], strict=True):
        require(c["to"] == after and c["selected"] == (states[before]["winner"] or 6))
        j = c["selected"] - 1
        require(
            c["before"] == states[before]["carts"][j]
            and c["after"] == states[after]["carts"][j]
        )
        require(0 < c["writeMs"] <= c["decisionMs"] < 5000)
        require(c["accepted"] is (j == 5 and c["before"] is not None))
    require(data["summary"] == report(data))


def load():
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    check(data)
    return data


def facts(data):
    # Wall times vary between runs. Every decision and amount must agree.
    copy = deepcopy(data)
    for c in copy["changes"]:
        del c["writeMs"], c["decisionMs"]
    return copy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Rerun isolated local stores and compare decisions",
    )
    args = parser.parse_args()
    saved = load()
    if args.measure:
        current = measure()
        current["summary"] = report(current)
        check(current)
        require(facts(current) == facts(saved))
    print(json.dumps(saved["summary"], indent=2))


if __name__ == "__main__":
    main()

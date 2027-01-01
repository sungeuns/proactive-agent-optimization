"""One static 100-item Woo shop. Coupon targeting changes between rounds."""

import argparse
import json
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/recheck-hundred-plan.ko.md"
OUT = ROOT / "results/measured/recheck-hundred.json"
PHP = Path(__file__).with_suffix(".php")
PIN = "90ba54cab9ec62cd98c4b6a23d5b3a801aeafc5e5d84a47a6217f5b15ccd0acb"
CASES = {
    "first": [1],
    "last": [100],
    "twentieth": [20],
    "cluster": list(range(91, 101)),
    "none": [],
}
UNITS = [100000 + 9000 * i // 99 for i in range(100)]
HOOK = """
if ($role==='rh') {
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($input) {
            require _LAB_PHP_;
            ow_reply(rh_configure($input['stage']));
        },'accepted_args'=>0];
}
""".replace("_LAB_PHP_", json.dumps(str(PHP)))

JS = """
const rank=require('./tools/recheck_rank.cjs');
const {x,receipt}=JSON.parse(require('fs').readFileSync(0,'utf8'));
const now=Math.floor(Date.now()/1000);
const result=receipt ? rank.confirm(x,receipt,now) : rank.choose(x,now);
console.log(JSON.stringify(result));
"""


def agent(x, receipt=None):
    p = subprocess.run(
        ["node", "-e", JS],
        cwd=ROOT,
        input=json.dumps({"x": x, "receipt": receipt}),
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
            ROOT / "tools/recheck_rank.cjs",
            ROOT / "tools/allowance.cjs",
            ROOT / "tools/bookmark.cjs",
            ROOT / "woocommerce/offerwatch-coverage/offerwatch-coverage.php",
            ROOT / "woocommerce/offerwatch-allowance/offerwatch-allowance.php",
            ROOT / "woocommerce/offerwatch-delivery/offerwatch-delivery.php",
            ROOT / "optional/woo/fixture.php",
            ROOT / "optional/woo/rest.php",
        ]
    }


def measure():
    from . import recheck_rank as rk

    a, b = rk.a, rk.b
    unpack = b.runtime.unpack

    def prepare(dest):
        unpack(dest)
        rk.coverage_plugin.pack._install(
            dest, rk.coverage_plugin.ZIP, rk.coverage_plugin.FILES
        )

    data = {"sources": sources(), "rounds": {}}
    with (
        patch.object(a, "BOOT", a.BOOT + rk.NEW_HOOK + HOOK),
        patch.object(b.runtime, "unpack", prepare),
        b.shop(allowance=True) as (ask, req),
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        require(
            req("install_allowance") == ["offerwatch-delivery", "offerwatch-allowance"]
        )
        data["versions"] = ask("versions")
        ids = req("seed", seeds=b.u.seeds(100))
        ask("seed", items=[], threshold=90000, cost=15000, before_coupon=False)
        req("style", style="normal")
        req("theme", theme="ipsum")
        ids = {k: v for k, v in ids.items() if k.startswith("bulk")}
        require(ask("rh", stage="prices") == {"updated": 100})
        idx = req("index", ids=ids)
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
            [item["sku"] for item in items] == [f"L-BULK{i:03d}" for i in range(1, 101)]
        )
        approval = {
            "until": int(time.time()) + 7200,
            "profile": "KR-single-no-extras-v1",
            "items": {str(x["id"]): x["sku"] for x in items},
        }
        promo = dict(
            ask("rank_promo"), profile="KR-one-public-1", label=rk.LABEL, amount=10000
        )
        require(promo["coupon_id"] > 0)
        pos = {item["id"]: n for n, item in enumerate(items, 1)}
        print("Prepared", len(items), flush=True)

        def fetch(kind):
            tag = secrets.token_hex(16)
            url = rk.worker("plan", items=items, check=tag)[
                "allowance" if kind == "base" else "coverage"
            ]
            require(
                "per_page=100" in url
                and "save10" not in url
                and "99000" not in url.split("&offerwatch_check=")[0]
            )
            kw = {"promo": promo} if kind == "enabled" else {}
            r = req("rest", uri=b.uri(url), approval=approval, optin=True, **kw)
            rows = r["rows"]
            require(
                r["status"] == 200
                and len(rows) == 100
                and {row["id"] for row in rows} == set(pos)
            )
            require(
                not any(
                    z in json.dumps(rows).lower()
                    for z in [
                        "save10",
                        "coupon_id",
                        "email_restrictions",
                        "budget",
                        "@",
                        "usage_limit",
                    ]
                )
            )
            rule = {
                "mode": "required",
                "budget": 99000,
                "discount": 10000,
                "authorized": True,
                "end": int(time.time()) + 60,
            }
            x = {
                "items": items,
                "check": tag,
                "label": rk.LABEL,
                "rule": rule,
                "reply": {"url": url, "status": 200, "rows": rows},
            }
            return x, r["bytes"]

        def quote(item):
            return rk.rc.project(b.guest(ask, item["id"]), item["sku"])

        def scan(x):
            order = []
            signals = []
            for row in x["reply"]["rows"]:
                n = pos[row["id"]]
                rate = row["extensions"][a.LABEL]
                require(
                    (rate["unit"], rate["shipping"], rate["through"], rate["flat"])
                    == (UNITS[n - 1], 0, UNITS[n - 1] - 90000, 15000)
                )
                require(
                    rate["check"] == x["check"] and rate["sku"] == items[n - 1]["sku"]
                )
                cost = (
                    rate["unit"]
                    - 10000
                    + (0 if rate["through"] >= 10000 else rate["flat"])
                )
                order.append((cost, n))
                info = row["extensions"].get(rk.KEY)
                if info:
                    require(
                        info["amount"] == 10000
                        and info["check"] == x["check"]
                        and type(info["applies"]) is bool
                    )
                    signals.append((n, info["applies"]))
            return [n for _, n in sorted(order)], dict(signals)

        missing, _ = fetch("missing")
        require(not scan(missing)[1])
        data["missing"] = agent(missing)
        require(data["missing"] == {"state": "hold"})
        for stage in CASES:
            require(ask("rh", stage=stage) == {"stage": stage})
            base, base_bytes = fetch("base")
            live, full_bytes = fetch("enabled")
            order, unknown = scan(base)
            all_items, signals = scan(live)
            require(
                not unknown
                and order == all_items == list(range(1, 101))
                and len(signals) == 100
            )
            eligible = [n for n in order if signals[n]]
            picked = agent(live)
            candidate = None
            if picked["state"] == "verify":
                candidate = pos[picked["id"]]
                q = b.guest(ask, picked["id"])
                receipt = {
                    "id": picked["id"],
                    "label": rk.LABEL,
                    "check": live["check"],
                    "cart": q,
                    "checked": int(time.time()),
                }
                result = agent(live, receipt)
                require(
                    result
                    == {
                        "state": "matched",
                        "sku": items[candidate - 1]["sku"],
                        "id": picked["id"],
                        "total": picked["minimum"],
                    }
                )
                projection = rk.rc.project(q, items[candidate - 1]["sku"])
            else:
                require(picked == {"state": "outside"})
                projection = None
            print(stage, candidate, base_bytes, full_bytes, len(eligible), flush=True)
            truth = list(pool.map(quote, items))
            require(eligible == [n for n, q in enumerate(truth, 1) if q])
            data["rounds"][stage] = {
                "baseBytes": base_bytes,
                "coverageBytes": full_bytes,
                "items": len(order),
                "signals": len(signals),
                "eligible": eligible,
                "agent": candidate,
                "quote": projection,
                "sameInfo": next(iter(eligible), None),
                "truth": truth,
            }
        data["orders"] = ask("orders")["count"]
    return data


def compare(record):
    """Replay a fixed list. No time or concurrency benefits are inferred."""
    positions = [n for n, q in enumerate(record["truth"], 1) if q is not None]
    expected = next(iter(positions), None)
    require(record["agent"] == record["sameInfo"] == expected)
    sequential = expected or len(record["truth"])
    candidate = int(expected is not None)
    return {
        "firstMatch": expected,
        "sequentialCarts": sequential,
        "candidateCarts": candidate,
        "sameInfoCarts": candidate,
        # Every traced guest path completes through apply-coupon. A rejection
        # takes that final operation as well. See optional/woo/rest.php.
        "sequentialCalls": 1 + 5 * sequential,
        "candidateCalls": 1 + 5 * candidate,
        "sameInfoCalls": 1 + 5 * candidate,
        "extraListBytes": record["coverageBytes"] - record["baseBytes"],
    }


def report(data):
    comparison = {name: compare(r) for name, r in data["rounds"].items()}
    successes = [c for c in comparison.values() if c["firstMatch"] is not None]
    return {
        "perRound": comparison,
        "successfulRounds": {
            field: sum(r[field] for r in successes)
            for field in (
                "sequentialCarts",
                "candidateCarts",
                "sameInfoCarts",
                "sequentialCalls",
                "candidateCalls",
                "sameInfoCalls",
            )
        },
        "actualVerificationCarts": sum(
            len(r["truth"]) for r in data["rounds"].values()
        ),
        "actualAgentCarts": sum(r["candidateCarts"] for r in comparison.values()),
        "actualLists": 1 + len(comparison) * 2,
    }


def check(data):
    require(data["orders"] == 0 and data["sources"] == sources())
    require(data["versions"]["woocommerce"] == "11.4.1")
    require(data["missing"] == {"state": "hold"})
    require(list(data["rounds"]) == list(CASES))
    for name, r in data["rounds"].items():
        require(r["items"] == r["signals"] == len(r["truth"]) == 100)
        require(0 < r["baseBytes"] < r["coverageBytes"])
        require(r["eligible"] == CASES[name])
        for n, (unit, actual) in enumerate(zip(UNITS, r["truth"], strict=True), 1):
            require(
                actual == ([10000, 0, unit - 10000] if n in r["eligible"] else None)
            )
        if r["eligible"]:
            require(r["quote"] == r["truth"][r["eligible"][0] - 1])
        else:
            require(r["quote"] is None)
    require(data["summary"] == report(data))


def load():
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Replay all five conditions on a disposable private Woo shop",
    )
    args = parser.parse_args()
    data = load()
    if args.measure:
        measured = measure()
        measured["summary"] = report(measured)
        check(measured)
        require(measured == data)
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()

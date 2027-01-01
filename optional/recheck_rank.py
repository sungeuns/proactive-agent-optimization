"""Measure changes between a first cart and a second read in an isolated Woo shop."""

import argparse
import json
import secrets
import sqlite3
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import coverage_plugin
from tools.sale_times import require, unique

from . import allowance as a
from . import bookmark as b
from . import fold
from . import recheck_coupon as rc

KEY = "offerwatch-coverage"
LABEL = "LAB-LIGHTS"
NEW_HOOK = """
if ($role==='url_woo' && isset($input['promo'])) define('OFFERWATCH_COVERAGE',$input['promo']);
if ($role==='rank_promo') {
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() {
            require _LAB_GUARD_;
            require_once ABSPATH.'wp-admin/includes/plugin.php';
            $file='offerwatch-coverage/offerwatch-coverage.php';
            $result=activate_plugin($file);
            if (is_wp_error($result) || !is_plugin_active($file)) exit(1);
            ow_reply(['coupon_id'=>wc_get_coupon_id_by_code('save10')]);
        },'accepted_args'=>0];
}
""".replace("_LAB_GUARD_", json.dumps(str(Path(rc.PHP))))


@contextmanager
def shop():
    unpack = b.runtime.unpack

    def prepare(dest):
        unpack(dest)
        coverage_plugin.pack._install(dest, coverage_plugin.ZIP, coverage_plugin.FILES)

    with (
        patch.object(a, "BOOT", a.BOOT + rc.HOOK + NEW_HOOK),
        patch.object(b.runtime, "unpack", prepare),
        b.shop(allowance=True) as (ask, req),
    ):
        require(
            req("install_allowance") == ["offerwatch-delivery", "offerwatch-allowance"]
        )
        idx = a.setup(ask, req)
        promo = dict(
            ask("rank_promo"), profile="KR-one-public-1", label=LABEL, amount=a.DISCOUNT
        )
        require(promo["coupon_id"] > 0)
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
        require([i["sku"] for i in items] == [f"L-BULK{n:03d}" for n in range(1, 13)])
        yield ask, req, items, idx["approval"], promo


ROOT = b.runtime.ROOT
OUT = ROOT / "results/measured/recheck-rank.json"
PLAN = "research/recheck-rank-plan.ko.md"
CASES = [
    "same",
    "unrelated",
    "entrant",
    "rise",
    "lower",
    "higher",
    "fee",
    "block6",
    "block67",
    "last",
    "both",
    "empty",
    "restricted",
    "expired",
    "revoked",
]
MODES = ["old", "cart", "shipping", "reuse", "late", "fresh"]
INITIAL = ["old", "cart", "reuse", "fresh"]
WINDOW = 4500
PIN = "ae8fd05b2876a69c48a07617985b50189c9b217acd16dcd010c9758463c92e3a"


def sources():
    return a.sources() | {
        s: fold.digest(ROOT / s)
        for s in (
            PLAN,
            "tools/recheck_rank.cjs",
            "optional/recheck_worker.cjs",
            "optional/recheck_rank.cjs",
            "optional/recheck_coupon.php",
            "woocommerce/offerwatch-coverage/offerwatch-coverage.php",
        )
    }


def ms():
    return time.time_ns() // 1000000


def worker(op, **data):
    p = subprocess.run(
        ["node", "optional/recheck_worker.cjs"],
        cwd=ROOT,
        input=json.dumps(dict(op=op, **data)),
        text=True,
        capture_output=True,
        timeout=8,
        check=False,
    )
    require(p.returncode == 0, p.stderr)
    return json.loads(p.stdout, object_pairs_hook=unique)


def save(path, record):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
        )
        db.execute("INSERT OR REPLACE INTO state VALUES (1,?)", (json.dumps(record),))


def read(path):
    with closing(sqlite3.connect(path)) as db:
        return json.loads(
            db.execute("SELECT body FROM state WHERE id=1").fetchone()[0],
            object_pairs_hook=unique,
        )


def measure():
    with (
        shop() as (ask, req, items, approval, promo),
        ThreadPoolExecutor(max_workers=5) as pool,
        tempfile.TemporaryDirectory() as tmp,
        fold.observer(recheck_rank=True) as (browser, send, get),
    ):
        data = {
            "sources": sources(),
            "versions": ask("versions"),
            "chromium": browser,
            "trials": [],
            "controls": {},
        }
        db = Path(tmp) / "watch.sqlite"

        def screen(op, **kw):
            send(dict(op=op, **kw))
            return get()

        def retrieve(
            tag, rule, *, base=False, config=promo, grant=approval, optin=True
        ):
            urls = worker("plan", items=items, check=tag)
            url = urls["allowance" if base else "coverage"]
            require(
                not any(
                    s in url.split("&offerwatch_check=")[0]
                    for s in ["99000", "save10", LABEL]
                )
                and url.startswith(b.HOST + "/")
            )
            args = {} if base or config is None else {"promo": config}
            r = req("rest", uri=b.uri(url), approval=grant, optin=optin, **args)
            require(r["status"] == 200 and len(r["rows"]) == len(items))
            require(
                not any(
                    s in json.dumps(r["rows"]).lower()
                    for s in [
                        "save10",
                        "coupon_id",
                        "@",
                        "budget",
                        "email_restrictions",
                        "usage_limit",
                    ]
                )
            )
            return {
                "items": items,
                "check": tag,
                "label": LABEL,
                "rule": rule,
                "reply": {"status": 200, "rows": r["rows"], "url": url},
            }

        for name, kw in {
            "missing": {"config": None},
            "optout": {"optin": False},
            "wrongAmount": {"config": dict(promo, amount=10001)},
            "aliasIsCode": {"config": dict(promo, label="SAVE10")},
            "wrongProfile": {"config": dict(promo, profile="other")},
            "expiredGrant": {"grant": dict(approval, until=1)},
        }.items():
            reply = retrieve(secrets.token_hex(16), None, **kw)["reply"]
            count = sum(
                bool((r.get("extensions") or {}).get(KEY)) for r in reply["rows"]
            )
            require(count == 0)
            data["controls"][name] = count

        def prices(n, price):
            identity = items[n - 1]["id"]
            require(ask("update", id=identity, price=price) == {"id": identity})

        def terms(threshold, fee=a.FEE):
            return ask("terms", cost=fee, threshold=threshold, before_coupon=False)

        def coupon(stage):
            require(ask("rc_coupon", stage=stage) == {"stage": stage})

        def quotes(selection, checks):
            def one(k):
                i = selection[k]
                q = b.guest(ask, i)
                return k, {
                    "id": i,
                    "checked": int(time.time()),
                    "check": checks[k],
                    "label": LABEL,
                    "cart": q,
                }

            return dict(pool.map(one, selection))

        def cart(item):
            return rc.project(b.guest(ask, item["id"]), item["sku"])

        for name in CASES:
            print(name, flush=True)
            coupon("last" if name == "both" else "again")
            terms(94000 if name == "entrant" else 94200)
            begin = ms()
            end = begin + WINDOW
            rule = {
                "mode": "required",
                "discount": a.DISCOUNT,
                "budget": a.BUDGET,
                "authorized": True,
                "end": (end + 999) // 1000,
            }
            require(screen("start", end=end)["ok"])
            first = retrieve(secrets.token_hex(16), rule)
            choice = worker("before", first=first)
            require(
                choice["state"] == "verify", "initial observation failed for " + name
            )
            prior = quotes(
                dict.fromkeys(INITIAL, choice["id"]),
                dict.fromkeys(INITIAL, first["check"]),
            )
            require(
                all(r["cart"]["total"] == choice["minimum"] for r in prior.values())
            )
            save(db, {"first": first, "prior": prior})
            previous = [int(prior["old"]["cart"]["sku"][-3:]), choice["minimum"]]
            saved = ms()
            del first, prior
            change = {
                "unrelated": (12, 108900),
                "entrant": (1, 104000),
                "rise": (6, 106200),
            }.get(name)
            if change:
                prices(*change)
            if name in ["lower", "higher", "empty", "fee"]:
                terms(
                    {"lower": 90200, "higher": 97400, "empty": 100000, "fee": 94200}[
                        name
                    ],
                    1000 if name == "fee" else a.FEE,
                )
            if name in ["block6", "block67", "last", "both", "restricted", "expired"]:
                coupon(name)
            changed = ms()
            active = name != "revoked"
            state = read(db) if active else {"revoked": True}
            coverage = None
            if active:
                async_read = pool.submit(
                    retrieve, secrets.token_hex(16), rule, base=True
                )
                current = retrieve(secrets.token_hex(16), rule)
                state.update(current=current, delivery=async_read.result())
                coverage = [
                    (r["extensions"].get(KEY) or {}).get("applies")
                    for r in current["reply"]["rows"]
                ]
            selection = worker("select", **state)
            checks = {
                k: state["delivery" if k == "shipping" else "current"]["check"]
                for k in selection
            }
            receipts = quotes(selection, checks)
            entries = worker("show", **state, receipts=receipts)
            require(ms() < end - 600 and screen("show", entries=entries)["ok"])
            written = ms()
            send({"op": "finish"})
            # Reference carts run outside the six policies, while the store is frozen.
            truth_rows = list(pool.map(cart, items)) if active else []
            winner = rc.winner(truth_rows)
            truth = [winner, truth_rows[winner - 1][2]] if winner else None
            result = get()
            require(result["late"] == 0 and len(result["writes"]) == len(entries))
            modes = {}
            for k in MODES:
                entry = next((r for r in result["writes"] if r["mode"] == k), None)
                shown = [int(entry["sku"][-3:]), entry["total"]] if entry else None
                modes[k] = {
                    "shown": shown,
                    "carts": int(k in INITIAL) + int(k in receipts),
                    "reads": int(k in INITIAL)
                    + int(active and k in ["shipping", "reuse", "late", "fresh"]),
                    "visible": result["visible"][k],
                }
            t = {
                "name": name,
                "previous": previous,
                "truth": truth,
                "reference": truth_rows,
                "coverage": coverage,
                "modes": modes,
                "elapsed": [v - begin for v in [saved, changed, written]],
                "frames": result["frames"],
                "late": result["late"],
            }
            data["trials"].append(t)
            print(truth, [m["shown"] for m in modes.values()], t["elapsed"], flush=True)
            if change:
                prices(change[0], a.PRICES[change[0] - 1])
        return data


def reference(name):
    if name == "revoked":
        return None, []
    targets = {
        "block6": set(range(1, 13)) - {6},
        "block67": set(range(1, 13)) - {6, 7},
        "both": {6, 12},
        "last": {12},
        "restricted": set(),
        "expired": set(),
    }.get(name, set(range(1, 13)))
    flags = [i in targets for i in range(1, 13)] if targets else [None] * 12
    prices = a.PRICES.copy()
    if name == "entrant":
        prices[0] = 104000
    if name == "unrelated":
        prices[11] = 108900
    if name == "rise":
        prices[5] = 106200
    threshold = {
        "entrant": 94000,
        "lower": 90200,
        "higher": 97400,
        "empty": 100000,
    }.get(name, 94200)
    rows = []
    for i, p in enumerate(prices, 1):
        discounted = p - 10000
        cost = 0 if discounted >= threshold else 1000 if name == "fee" else 15000
        rows.append([10000, cost, discounted + cost] if i in targets else None)
    return flags, rows


def check(data):
    require(data["sources"] == sources())
    require(data["versions"]["woocommerce"] == "11.4.1" and data["chromium"])
    require(
        data["controls"]
        == dict.fromkeys(
            [
                "missing",
                "optout",
                "wrongAmount",
                "aliasIsCode",
                "wrongProfile",
                "expiredGrant",
            ],
            0,
        )
    )
    require([t["name"] for t in data["trials"]] == CASES)
    summary = dict.fromkeys(MODES)
    for key in MODES:
        summary[key] = {"right": 0, "wrong": 0, "miss": 0, "reads": 0, "carts": 0}
    for t in data["trials"]:
        name = t["name"]
        active = name != "revoked"
        flags, rows = reference(name)
        require(
            rows == t["reference"]
            and flags == t["coverage"]
            and (
                flags is None
                or all(v is None or type(v) is bool for v in t["coverage"])
            )
        )
        winner = rc.winner(rows)
        truth = [winner, rows[winner - 1][2]] if winner else None
        require(
            truth == t["truth"]
            and t["previous"] == ([12, 99000] if name == "both" else [6, 94200])
        )
        a0, a1, a2 = t["elapsed"]
        require(
            0 < a0 <= a1 <= a2 < WINDOW - 600 and t["late"] == 0 and t["frames"] > 0
        )
        require(set(t["modes"]) == set(MODES))
        for key, m in t["modes"].items():
            result = summary[key]
            require(
                m["reads"]
                == int(key in INITIAL)
                + int(active and key in ["shipping", "reuse", "late", "fresh"])
            )
            extra = {
                "old": False,
                "cart": active,
                "shipping": active and name != "empty",
                "reuse": bool(truth and truth != t["previous"]),
                "late": bool(truth),
                "fresh": bool(truth),
            }
            require(m["carts"] == int(key in INITIAL) + int(extra[key]))
            result["reads"] += m["reads"]
            result["carts"] += m["carts"]
            if m["shown"] is None:
                require(m["visible"] == 0)
                result["miss"] += int(bool(truth))
            else:
                require(active and 500 <= m["visible"] <= WINDOW - a2 + 100)
                result["right" if m["shown"] == truth else "wrong"] += 1
            if key in ["reuse", "late", "fresh"]:
                require(m["shown"] == truth)
    require(
        [
            [r[k] for k in ("right", "wrong", "miss", "reads", "carts")]
            for r in summary.values()
        ]
        == [
            [2, 12, 0, 15, 15],
            [2, 5, 4, 15, 29],
            [8, 0, 3, 14, 13],
            [11, 0, 0, 29, 24],
            [11, 0, 0, 14, 11],
            [11, 0, 0, 29, 26],
        ]
    )
    return summary


def load():
    require(fold.digest(OUT) == PIN, "measurement digest changed")
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="run a new isolated store without replacing the pinned record",
    )
    args = parser.parse_args()
    data = measure() if args.measure else load()
    print(json.dumps(check(data)))


if __name__ == "__main__":
    main()

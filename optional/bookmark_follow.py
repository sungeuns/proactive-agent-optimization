"""Actual active-tab export to fresh reader processes and timed local frames."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from tools.sale_times import require, unique

from . import bookmark as b
from . import fold
from .woo.probe import guest

ROOT = b.runtime.ROOT
OUT = b.OUT.with_name("bookmark-follow.json")
PLAN = ROOT / "research/bookmark-follow-plan.ko.md"
MODES = ("drop", "change", "always")
LENGTH = 4500
# Previous and new unit, shipping fee before and after, expected delivered amount.
CASES = {
    "drop": (150000, 100000, 15000, 15000, 90000),
    "rise": (99999, 100000, 15000, 15000, 90000),
    "fee": (99999, 99999, 15000, 5000, 94999),
    "revoked": (150000, 100000, 15000, 15000, None),
    "reused": (150000, 100000, 15000, 15000, None),
}


def run_node(script, flag, payload):
    raw = subprocess.run(
        ["node", ROOT / "optional" / script, flag],
        input=json.dumps(payload).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=45,
    ).stdout
    return json.loads(raw, object_pairs_hook=unique)


def now():
    return time.time_ns() // 1_000_000


def sources():
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            PLAN,
            ROOT / "optional/bookmark_tick.cjs",
            ROOT / "optional/bookmark_screen.cjs",
            ROOT / "optional/bookmark_popup.cjs",
            ROOT / "tools/bookmark.cjs",
        ]
    }


def measure():
    with (
        b.shop() as (ask, req),
        tempfile.TemporaryDirectory() as tmp,
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        ids = req("seed", seeds=b.u.seeds(0))
        ask("seed", items=[], before_coupon=True)
        req("style", style="normal")
        req("theme", theme="ipsum")
        idx = req("index", ids=ids)
        ask("update", id=ids["ascii"], price=150000)
        page = req("page", uri=b.uri(idx["rows"]["ascii"]["url"]))
        popup = run_node(
            "bookmark_popup.cjs",
            "--capture-lab",
            {
                "store": {
                    "theme": idx["theme"],
                    "wordpress": idx["wp"],
                    "woocommerce": idx["woo"],
                },
                "html": page["html"],
            },
        )
        item = popup["saved"]
        require(item["id"] == ids["ascii"] and item["sku"] == "L-ASCII")
        db = Path(tmp) / "state.sqlite"

        def persist(records):
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS state (mode TEXT PRIMARY KEY, entry TEXT)"
                )
                conn.executemany(
                    "INSERT OR REPLACE INTO state VALUES (?,?)",
                    [(r["mode"], json.dumps(r)) for r in records],
                )

        def load_state():
            with closing(sqlite3.connect(db)) as conn:
                return [
                    json.loads(
                        conn.execute(
                            "SELECT entry FROM state WHERE mode=?", (m,)
                        ).fetchone()[0]
                    )
                    for m in MODES
                ]

        def wake(r):
            payload = {"record": r, "end": end}

            def step():
                return run_node("bookmark_tick.cjs", "--lab", payload)

            action = step()
            log = {"reads": 0, "cart": None}
            if action["op"] == "read":
                raw = req("rest", uri=b.uri(action["url"]))
                payload["reply"] = {
                    "url": action["url"],
                    "rows": raw["rows"],
                    "status": raw["status"],
                }
                log["reads"] = 1
                action = step()
            if action["op"] == "cart":
                payload["cart"] = log["cart"] = guest(ask, action["id"])
                action = step()
            if "unit" in action:
                r["last"] = action["unit"]
            if action["op"] == "show":
                r["done"] = True
            return log | {"decision": action}

        with fold.observer(bookmark_screen=True) as (version, send, get):
            trials = {}
            for case, (old, new, before, fee, total) in CASES.items():
                ask("update", id=item["id"], price=old)
                ask("terms", cost=before, before_coupon=True)
                previous = guest(ask, item["id"])
                require(previous["total"] > 100000)
                persist(
                    [
                        {
                            "mode": m,
                            "item": item,
                            "authorized": case != "revoked",
                            "done": False,
                            "last": old,
                        }
                        for m in MODES
                    ]
                )
                ask("update", id=item["id"], price=new)
                ask("terms", cost=fee, before_coupon=True)
                if case == "reused":
                    ask("update", id=ids["dashes"], price=new)
                    req("rename")
                start = now()
                end = start + LENGTH
                send({"op": "start", "end": end})
                require(get()["ready"])
                passes = []
                for _ in range(2):
                    records = load_state()
                    logs = list(pool.map(wake, records))
                    persist(records)
                    hits = [
                        r["mode"]
                        for r, l in zip(records, logs, strict=True)
                        if l["decision"]["op"] == "show"
                    ]
                    if hits:
                        require(
                            all(
                                l["decision"].get("total") == total
                                for l in logs
                                if l["decision"]["op"] == "show"
                            )
                        )
                        observed = next(
                            l["decision"] for l in logs if l["decision"]["op"] == "show"
                        )
                        send(
                            {
                                "op": "show",
                                "modes": hits,
                                "sku": observed["sku"],
                                "total": observed["total"],
                            }
                        )
                        require(get()["ok"])
                    passes.append(
                        {
                            "ms": now() - start,
                            "modes": dict(zip(MODES, logs, strict=True)),
                        }
                    )
                send({"op": "finish"})
                screen = get()
                trials[case] = {
                    "prior": previous,
                    "start": start,
                    "passes": passes,
                    "screen": screen,
                }
                print(case, screen, flush=True)
        return {
            "sources": sources(),
            "popup": popup,
            "screenBrowser": version,
            "window": LENGTH,
            "cases": trials,
            "orders": ask("orders")["count"],
        }


PIN = "034eb0cf599e9722356bfc3b1c655d8e26f41e43de13e42a522a27123f2baa20"


def quote(unit, shipping):
    return {
        "status": "ready",
        "sku": "L-ASCII",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": True,
        "shipping": shipping,
        "discount": 10000,
        "tax": 0,
        "total": unit + shipping - 10000,
    }


def check(data):
    require(
        data["sources"] == sources()
        and data["orders"] == 0
        and data["window"] == LENGTH
    )
    require(
        data["popup"]
        == json.loads(
            OUT.with_name("bookmark-popup.json").read_bytes(), object_pairs_hook=unique
        )
    )
    require(list(data["cases"]) == list(CASES))
    last = 0
    for name, (old, new, before, fee, total) in CASES.items():
        trial = data["cases"][name]
        require(trial["start"] > last and len(trial["passes"]) == 2)
        last = trial["start"] + LENGTH
        require(trial["prior"] == quote(old, 0 if old >= 100000 else before))
        require(trial["prior"]["total"] > 100000)
        screen = trial["screen"]
        require(
            screen["late"] == 0
            and screen["frames"] >= 45
            and set(screen["first"]) == set(screen["visible"]) == set(MODES)
        )
        hits = MODES[{"drop": 0, "rise": 1, "fee": 2}.get(name, 3) :]
        require(
            screen["writes"]
            == [{"mode": m, "sku": "L-ASCII", "total": total} for m in hits]
        )
        for mode in MODES:
            first = screen["first"][mode]
            seen = screen["visible"][mode]
            if mode in hits:
                require(trial["start"] <= first and 500 <= seen and first + seen < last)
            else:
                require(first is None and seen == 0)
        elapsed = 0
        for index, p in enumerate(trial["passes"]):
            require(elapsed < p["ms"] < LENGTH and list(p["modes"]) == list(MODES))
            elapsed = p["ms"]
            for mode, entry in p["modes"].items():
                cart = None
                if name == "revoked" or index and mode in hits:
                    action = {"op": "stop"}
                elif name == "reused":
                    action = {"op": "hold"}
                elif mode in hits:
                    cart = quote(new, 0 if new >= 100000 else fee)
                    require(cart["total"] == total)
                    action = {
                        "op": "show",
                        "sku": "L-ASCII",
                        "unit": new,
                        "total": total,
                    }
                else:
                    action = {"op": "skip", "unit": new}
                require(
                    entry
                    == {
                        "reads": int(action["op"] != "stop"),
                        "cart": cart,
                        "decision": action,
                    }
                )
    return data


def load():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return check(json.loads(raw, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = check(measure()) if args.measure else load()
    print(
        "Verified 3 offers + 2 controls, 2 wakeups per case",
        {k: r["screen"]["visible"] for k, r in data["cases"].items()},
    )


if __name__ == "__main__":
    main()

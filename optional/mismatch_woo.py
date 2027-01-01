"""Compare native product modified dates to actual guest totals after seller REST writes."""

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tools.sale_times import require

from . import lead_woo as native

ROLE = "if ($role==='mismatch_woo') {require __DIR__.'/../mismatch_woo.php';exit(1);}\n"
REPORT = native.REPORT.with_name("mismatch-woo.json")
IDS = ("11", "13")
STEPS = (
    "before",
    "sale",
    "cheaper",
    "same",
    "title",
    "minimum",
    "disable",
    "enable",
    "dearer",
    "raise_minimum",
    "fee-on",
    "fee-off",
    "description",
    "instant_drop",
    "instant_restore",
    "again",
    "end",
)


FLIP = STEPS[:3] + ("fee-on", "fee-off") + STEPS[3:10] + STEPS[12:]


def measure(steps):
    phases = {}
    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        native.shop() as (ask, _, _),
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        versions = ask("versions")

        def cart(k):
            row = ask("lead_woo", op="cart", id=int(k))
            require(
                row["id"] == int(k)
                and row["status"] == "added"
                and row["currency"] == "KRW"
                and row["tax"] == 0
            )
            return {field: row[field] for field in ("unit", "shipping", "fee", "total")}

        last = 0
        for step in steps:
            if step != "instant_restore":
                time.sleep(max(0, last // 1000 + 1.02 - time.time()))
            if step == "before":
                event = None
            elif step.startswith("fee-"):
                start = native.now()
                require(
                    ask("lead_woo", op=step)["fee"] == (2200 if step == "fee-on" else 0)
                )
                event = {
                    "started_ms": start,
                    "completed_ms": native.now(),
                    "events": None,
                }
            else:
                event = ask("mismatch_woo", op=step)
            state = pool.submit(ask, "mismatch_woo", op="snapshot")
            carts = dict(zip(IDS, pool.map(cart, IDS), strict=True))
            entry = phases[step] = {
                "write": event,
                **state.result(),
                "carts": carts,
                "ready_ms": native.now(),
            }
            last = entry["at_ms"]
            print(
                step,
                entry["terms"],
                [c["total"] for c in carts.values()],
                entry["products"]["11"]["modified_gmt"],
                entry["shipping_cache"],
                flush=True,
            )
        orders = ask("orders")["count"]
    return {"versions": versions, "phases": phases, "orders": orders}


def estimate(entry, key):
    terms = entry["terms"]
    unit = entry["products"][key]["unit"]
    free = terms["enabled"] and unit >= terms["minimum"]
    return unit + (0 if free else terms["cost"])


def signs(old, new, key):
    a = old["products"][key]
    b = new["products"][key]
    price = a["unit"] != b["unit"]
    events = new["write"]["events"] or []
    return {
        "modified": a["modified_gmt"] != b["modified_gmt"],
        "date_modified": a["date_modified_gmt"] != b["date_modified_gmt"],
        "store": a["store_sha256"] != b["store_sha256"],
        "unit": price,
        "unit_shipping_cache": price or old["shipping_cache"] != new["shipping_cache"],
        "unit_full_methods": price or old["methods_sha256"] != new["methods_sha256"],
        "unit_selected_terms": price or old["terms"] != new["terms"],
        "product_hooks": f"update_product:{key}" in events,
        "shipping_and_product_hooks": any(
            e == f"update_product:{key}"
            or e.startswith("updated_option:")
            or e == "status_toggled"
            for e in events
        ),
        "estimated_total": estimate(old, key) != estimate(new, key),
    }


def analyze(data):
    totals = Counter()
    counters = {}
    require(tuple(data) == ("above", "cross"))
    for run, steps in (("above", STEPS), ("cross", FLIP)):
        trial = data[run]
        phases = trial["phases"]
        require(tuple(phases) == steps and trial["orders"] == 0)
        prev = None
        for step, entry in phases.items():
            require(entry["guest_methods_status"] in (401, 403))
            require(not any("modified" in field for field in entry["methods_fields"]))
            require(
                entry["at_ms"] <= entry["ready_ms"] and entry["terms"]["flat_enabled"]
            )
            require(tuple(entry["products"]) == tuple(entry["carts"]) == IDS)
            if prev:
                write = entry["write"]
                require(
                    prev["ready_ms"]
                    <= write["started_ms"]
                    <= write["completed_ms"]
                    <= entry["at_ms"]
                )
            else:
                require(entry["write"] is None)
            for key in IDS:
                p = entry["products"][key]
                c = entry["carts"][key]
                require(p["store_time_keys"] == [] and c["unit"] == p["unit"])
                stamp = datetime.fromtimestamp(p["wc_unix"], timezone.utc)
                require(
                    p["modified_gmt"]
                    == p["date_modified_gmt"]
                    == stamp.strftime("%Y-%m-%dT%H:%M:%S")
                )
                require(
                    p["modified"]
                    == p["date_modified"]
                    == (stamp + timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%S")
                )
                require(c["fee"] == (2200 if step == "fee-on" else 0))
                require(
                    c["total"]
                    == c["shipping"] + c["fee"] + c["unit"]
                    == estimate(entry, key) + c["fee"]
                )
                if prev is None:
                    continue
                earlier = prev["carts"][key]["total"]
                changed = earlier != c["total"]
                shipping = changed and entry["terms"] != prev["terms"]
                crossing = (earlier <= 100000) != (c["total"] <= 100000)
                totals.update(
                    pairs=1,
                    changes=int(changed),
                    shipping=int(shipping),
                    crossings=int(crossing),
                )
                for method, hit in signs(prev, entry, key).items():
                    stats = counters.setdefault(method, Counter())
                    stats.update(
                        checks=int(hit),
                        correct=int(hit and changed),
                        extra=int(hit and not changed),
                        shipping_hits=int(hit and shipping),
                        crossing_hits=int(hit and crossing),
                    )
            prev = entry
    return {
        "totals": dict(totals),
        "strategies": {k: dict(v) for k, v in counters.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {"above": measure(STEPS), "cross": measure(FLIP)}
        analyze(data)
        REPORT.write_text(json.dumps(data, indent=1) + "\n")
    print(json.dumps(analyze(json.loads(REPORT.read_bytes())), indent=2))

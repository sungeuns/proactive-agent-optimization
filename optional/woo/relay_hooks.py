"""Observe actual WP shipping and item actions. Temporary private CLI store only."""

import argparse
import importlib.util
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .prices import require
from .probe import ROOT

REPORT = ROOT / "results/relay-hooks.json"
CASES = [
    "description",
    "open",
    "other",
    "description",
    "schedule",
    "move",
    "cancel",
    "short",
    "tick",
    "tick",
    "cancel",
    "cut",
    "caption",
    "caption",
    "lower",
    "lower",
    "free",
    "raise",
    "flip",
    "both",
    "before",
    "after",
    "cheap",
    "coupon",
    "restore",
    "reset",
    "close",
    "cut",
    "before",
]


@contextmanager
def lab():
    # Load a private runtime module so no other worker's HERE is changed.
    spec = importlib.util.spec_from_file_location("ow_lab_local", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-observe-") as folder:
        files = Path(folder)
        for source in (
            "fixture",
            "discovery",
            "rest",
            "patch",
            "terms_signal",
            "relay_hooks",
        ):
            shutil.copyfile(runtime.HERE / (source + ".php"), files / (source + ".php"))
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "if ($role==='discovery') {"
        require(template.count(marker) == 1, "Unknown harness")
        route = """if ($role==='relay_hooks') {
    require __DIR__.'/relay_hooks.php';
    ow_reply(relay_observe($input['op'], $input['extra']));
}
"""
        (files / "bootstrap.php").write_text(template.replace(marker, route + marker))
        private.HERE = files
        with private.store(bytecode=True) as ask:
            yield ask


def observe(*, extra=False):
    rows = []
    with lab() as ask, ThreadPoolExecutor(2) as pool:
        version = ask("versions")
        seed = ask(
            "seed",
            items=[{"sku": "UTC", "price": 150000}, {"sku": "BASE", "price": 100000}],
            before_coupon=False,
        )
        item = seed["ids"]["UTC"]
        for op in CASES:
            if op == "tick":
                field = "end" if rows[-1]["op"] == "tick" else "from"
                due = rows[-1]["view"]["item"][field]
                time.sleep(max(0, due + 0.2 - time.time()))
            r = ask("relay_hooks", op=op, extra=extra)
            checks = [
                pool.submit(ask, "rest", id=item, coupon=c) for c in ("save10", "one")
            ]
            carts = [c.result() for c in checks]
            rows.append({"op": op, **r, "carts": carts, "checked": int(time.time())})
            print(
                op,
                r["hooks"],
                r["event"],
                r["view"]["item"]["now"],
                [c["total"] for c in carts],
                flush=True,
            )
        orders = ask("orders")["count"]
    return {"versions": version, "rows": rows, "orders": orders}


def expected_cart(price, discount, rule):
    basis = price if rule["before_coupon"] else price - discount
    shipping = 0 if basis >= rule["minimum"] else rule["fee"]
    return {
        "status": "ready",
        "sku": "UTC",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": True,
        "discount": discount,
        "tax": 0,
        "shipping": shipping,
        "total": price - discount + shipping,
    }


def verify(d):
    version = d["versions"]
    require(
        version["wordpress"] == "7.2"
        and version["woocommerce"] == "11.4.1"
        and version["timezone"] == "Asia/Seoul"
        and d["orders"] == 0,
        "Wrong environment",
    )
    rows = d["rows"]
    require([r["op"] for r in rows] == CASES, "Wrong session")
    regular = 150000
    rule = {"minimum": 100000, "before_coupon": False, "fee": 15000}
    state = {}
    first = end = None
    previous = seq = 0
    for i, r in enumerate(rows):
        op = r["op"]
        require(
            previous <= r["start"] <= r["stop"] <= r["checked"], "Nonmonotone sample"
        )
        previous = r["checked"]
        enabled = 1 <= i <= 25
        require(r["enabled"] is enabled, "Approval scope mismatch")
        if op in ("schedule", "move", "short"):
            shift = {"schedule": 60, "move": 90, "short": 4}[op]
            first = r["view"]["item"]["from"]
            require(
                r["start"] + shift <= first <= r["stop"] + shift
                and r["checked"] < first,
                "Date not saved in advance",
            )
            end = first + 5
        elif op == "cancel":
            first = end = None
        elif op == "tick":
            require(
                first <= r["start"] and r["checked"] < end
                if i == 8
                else end <= r["start"],
                "Wrong scheduled instant",
            )
        elif op == "cut":
            regular = 100000
        elif op == "reset":
            regular = 150000
        elif op == "lower":
            rule["minimum"] = 95000
        elif op == "free":
            rule["minimum"] = 90000
        elif op == "raise":
            rule["fee"] = 18000
        elif op == "both":
            rule.update(fee=15000, minimum=100000)
        elif op in ("before", "after"):
            rule["before_coupon"] = op == "before"
        elif op == "cheap":
            rule["fee"] = 5000
        current = 100000 if first and first <= r["start"] < end else regular
        require(
            r["view"]
            == {
                "item": {
                    "regular": regular,
                    "now": current,
                    "sale": 100000 if first else 0,
                    "from": first,
                    "end": end,
                },
                "shipping": rule,
            },
            "Merchant state diverged",
        )
        discounts = (3000 if op == "coupon" else 10000, 1)
        require(
            r["carts"] == [expected_cart(current, x, rule) for x in discounts],
            "Guest price mismatch",
        )
        if op == "open":
            state = r["view"].copy()
        expected = []
        if enabled:
            if op in ("schedule", "move", "cancel", "short", "cut", "reset"):
                expected = ["item"]
            elif op == "description":
                expected = ["item", "item"]
            elif i in (12, 14, 16, 20, 21):
                expected = ["free_shipping"]
            elif op == "flip":
                expected = ["free_shipping", "free_shipping"]
            elif op == "both":
                expected = ["free_shipping", "flat_rate"]
            elif op in ("raise", "cheap"):
                expected = ["flat_rate"]
        require(r["hooks"] == expected, "Unexpected saved setting")
        scopes = []
        for key, name, types in (
            ("item", "UTC", {"item"}),
            ("shipping", "shipping", {"free_shipping", "flat_rate"}),
        ):
            if types.intersection(expected) and state[key] != r["view"][key]:
                scopes.append(name)
                state[key] = r["view"][key]
        if scopes:
            seq += 1
        event = {"revision": seq, "refresh": scopes} if scopes else None
        require(r["event"] == event, "Unexpected public payload")
    return [r for r in rows if r["enabled"]]


def replay(rows, lane, *, period=0, phase=0, drop=0):
    last = rows[0]
    times = []
    queries = 0
    missing = []
    transitions = opportunities = steps = quotes = useful = noted = hits = 0
    for i, r in enumerate(rows[1:], start=1):
        changed = [
            c["total"] != p["total"]
            for c, p in zip(r["carts"], last["carts"], strict=True)
        ]
        became = sum(
            c["total"] <= 100000 < p["total"]
            for c, p in zip(r["carts"], last["carts"], strict=True)
        )
        transitions += int(any(changed))
        opportunities += became
        event = r["event"] and r["event"]["revision"] != drop
        timer = any(last["start"] < edge <= r["start"] for edge in times)
        if lane in ("alarm", "coupon") and event and "UTC" in r["event"]["refresh"]:
            queries += 1
            item = r["view"]["item"]
            times = [t for t in (item["from"], item["end"]) if t and t > r["start"]]
        fired = {
            "product": "item" in r["hooks"],
            "either": bool(r["hooks"]),
            "compact": bool(event),
            "snapshot": r["view"] != last["view"],
            "always": True,
            "alarm": bool(event) or timer,
            "coupon": bool(event) or timer or r.get("hint", False),
        }[lane] or bool(period and i % period == phase)
        if fired:
            steps += 1
            quotes += 2
            useful += sum(changed)
            noted += int(any(changed))
            hits += became
        elif any(changed):
            missing.append(i + 1)
        last = r
    return {
        "steps": steps,
        "carts": quotes,
        "unchanged_carts": quotes - useful,
        "item_reads": queries,
        "changed_steps": transitions,
        "observed_changes": noted,
        "opportunities": opportunities,
        "hit": hits,
        "missed_steps": missing,
    }


def summarize(d):
    rows = verify(d)
    events = [r["event"] for r in rows if r["event"]]
    comparisons = {
        k: replay(rows, k)
        for k in ("product", "either", "compact", "snapshot", "alarm", "always")
    }
    lost = []
    for j, row in enumerate(rows):
        if row["event"]:
            following = next(
                (i - j for i, later in enumerate(rows) if i > j and later["event"]),
                None,
            )
            key = row["event"]["revision"]
            res = replay(rows, "compact", drop=key)
            lost.append(
                {"missing": key, "steps_to_notice": following, "hit": res["hit"]}
            )
    periods = {}
    for p in (2, 3, 4, 5):
        outcomes = [replay(rows, "alarm", period=p, phase=i) for i in range(p)]
        periods[p] = [[r["hit"], r["observed_changes"], r["carts"]] for r in outcomes]
    return {
        "callbacks": sum(len(r["hooks"]) for r in rows),
        "product_callbacks": sum(r["hooks"].count("item") for r in rows),
        "signals": len(events),
        "comparisons": comparisons,
        "loss": lost,
        "phase_replay": periods,
    }


def paired(primary, second):
    a, b = verify(primary), verify(second)
    for r in second["rows"]:
        require(
            r["control"] is (r["op"] == "other")
            and r["hint"] is (r["op"] in ("coupon", "restore")),
            "Coupon approval mismatch",
        )
    for first, repeat in zip(a, b, strict=True):
        require(
            all(first[k] == repeat[k] for k in ("carts", "event", "hooks")),
            "Replication mismatch",
        )
    return replay(b, "coupon")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    record = observe() if args.record else json.loads(REPORT.read_bytes())
    if args.record:
        record["supplement"] = observe(extra=True)
    result = summarize(record)
    result["supplement"] = paired(record, record["supplement"])
    if args.record:
        with args.record.open("x") as f:
            json.dump(record, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    print(json.dumps(result))

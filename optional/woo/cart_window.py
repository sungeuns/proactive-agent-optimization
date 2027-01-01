"""Prospective cart-line experiment in temporary WordPress. Never uses a live store."""

import argparse
import hashlib
import json
import secrets
import time
from collections import Counter
from datetime import datetime
from itertools import product

from tools import pack_woo
from tools.cart_window import DEMO, allowed, evaluate, within_budget

from .runtime import ROOT, store

REPORT = ROOT / "results/cart-window.json"
ANCHOR = 1800000000
# Seconds on the merchant timeline. Sales are already active when read.
END = (59, 119, 120, 121, 300)
CASES = {
    "unchanged": 120,
    "extend": 300,
    "shorten": 59,
    "119": 119,
    "121": 121,
    "cancel": 300,
    "relist": 300,
    "retag": 300,
    "freight": 300,
    "empty": 300,
    "reused": 300,
}
EXTRA = (
    "open",
    "hidden",
    "future",
    "ended",
    "unlisted",
    "invalid",
    "missing",
    "production",
    "private_tag",
)
METHODS = (
    "price",
    "saved",
    "native_before_change",
    "native_current",
    "tag_only",
    "line",
)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def trial(ask):
    item = {"sku": "WINDOW-1", "price": 100000, "regular": 150000}
    key = ask("seed", items=[item])["ids"]["WINDOW-1"]
    check(ask("cart_window", op="install")["activated"], "Activation failed")
    base = int(time.time())
    rows = {}

    def edit(mode, end, start=-600):
        saved = ask(
            "cart_window",
            op="edit",
            allowed={key: "lamp-jan" if mode == "retag" else "lamp-dec"},
            mode=mode,
            start=base + start,
            stop=base + end,
        )
        check(saved["id"] == key, "Wrong product")

    def read(mode):
        tag = {"retag": "lamp-jan", "private_tag": "INVALID VALUE"}.get(
            mode, "lamp-dec"
        )
        token = secrets.token_hex(16)
        args = {
            "allowed": {} if mode == "unlisted" else {key: tag},
            "production": mode == "production",
        }
        if mode != "missing":
            args["check"] = "bad" if mode == "invalid" else token
        data = ask("cart_window", op="read", **args)
        if data.get("window"):
            check(data["window"]["check"] == token, "Wrong request")
            data["window"]["check"] = "a" * 32
        return data

    for name, end in CASES.items():
        if name in ("relist", "retag", "reused"):
            edit("cancel", 300)
            check(read("cancel")["window"] is None, "Sale not stopped")
        edit(name, end, -300 if name == "relist" else -600)
        data = read(name)
        check(data["arrival"] < base + 59, "Expired fixture")
        rows[name] = data
    controls = {}
    for name in EXTRA:
        edit(name, -1 if name == "ended" else 300, 600 if name == "future" else -600)
        data = read(name)
        check(not data.get("window"), "Ineligible extension " + name)
        controls[name] = {
            "exposed": False,
            "cart": data["quote"]["status"],
            "calls": len(data["calls"]),
        }
    check(ask("orders")["count"] == 0, "Unexpected order")
    return {
        "base": base,
        "id": key,
        "rows": rows,
        "controls": controls,
        "orders": 0,
        "versions": ask("versions"),
    }


def example(run, name, lead):
    row = run["rows"][name]
    now = row["arrival"]
    return {
        "watch": {
            "permission": "local-lamp-1",
            "sku": "WINDOW-1",
            "id": run["id"],
            "start": run["base"] - 600,
            "campaign": "lamp-dec",
            "instance": run["rows"]["unchanged"]["window"]["instance"],
            "active": True,
            "expires": run["base"] + 400,
            "lead": lead,
            "budget": 100000,
            "expected": "a" * 32,
        },
        "data": {
            k: row.get(k) for k in ("line_id", "unit", "window", "request", "quote")
        },
        "now": now,
        "display": now + 1,
    }


def native(pair, item):
    start, end = (int(datetime.fromisoformat(d).timestamp()) if d else 0 for d in pair)
    return (
        start == item["watch"]["start"]
        and item["display"] + item["watch"]["lead"] <= end
    )


def observations(run):
    stats = {m: Counter(eligible=0, correct=0, false=0, missed=0) for m in METHODS}
    log = []
    base = run["base"]
    for name, lead in product(CASES, (90, 180)):
        row = run["rows"][name]
        args = example(run, name, lead)
        expected = (
            name in ("unchanged", "extend", "119", "121")
            and args["display"] + lead <= base + CASES[name]
        )
        checkout = within_budget(args["watch"], args["data"])
        status = evaluate(**args)
        results = {
            "price": checkout,
            "saved": checkout and args["display"] + lead <= base + 120,
            "native_before_change": checkout
            and native(run["rows"]["unchanged"]["public"], args),
            "native_current": checkout and native(row["public"], args),
            "tag_only": checkout
            and native(row["public"], args)
            and row["window"]["campaign"] == "lamp-dec",
            "line": status == "candidate",
        }
        for key, hit in results.items():
            stats[key]["eligible"] += expected
            stats[key]["correct"] += hit and expected
            stats[key]["false"] += hit and not expected
            stats[key]["missed"] += expected and not hit
        log.append(
            {
                "case": name,
                "lead": lead,
                "expected": expected,
                "line_status": status,
                "decisions": results,
            }
        )
    return {"stats": stats, "log": log}


def grid(run):
    """Replay clocks over observed endpoints, holding the synthetic quote constant."""
    cells = Counter()
    mapping = {CASES[n]: n for n in ("shorten", "119", "unchanged", "121", "extend")}
    for end, expires, offset, lead, lag, revoke in product(
        END,
        (59, 120, 300, 4200),
        (-1, 0, 1, 59, 120, 301),
        (0, 59, 60),
        (1, 59, 60, 61),
        (False, True),
    ):
        args = example(run, mapping[end], lead)
        base = run["base"]
        now = base + offset + 1
        args["now"] = now
        args["display"] = now + lag
        args["watch"].update(active=not revoke and offset >= 0, expires=base + expires)
        args["data"]["request"] = now - 1
        args["data"]["window"] = dict(args["data"]["window"], read=now)
        if now >= base + end:
            args["data"]["window"] = None
        due = offset + 1 + lag + max(1, lead)
        truth = offset >= 0 and not revoke and due <= min(expires, end)
        eligible = allowed(args["watch"], now, args["display"])
        found = evaluate(**args) == "candidate"
        check(
            found == truth,
            f"Window mismatch at {end} ({offset}, {lead}, {lag}) {evaluate(**args)}",
        )
        cells["pairs"] += 1
        cells["permitted"] += eligible
        cells["actionable"] += truth
        cells["prior_screen"] += truth and due - 1 <= 120
        cells["prior_time"] += truth and due <= 120
        cells["line"] += found
        cells["line_false"] += found and not truth
    return cells


def demo(run):
    cases = {}
    for name in (
        "extend",
        "unchanged",
        "shorten",
        "cancel",
        "relist",
        "retag",
        "freight",
        "empty",
        "reused",
        "revoked",
        "expired",
        "replay",
    ):
        args = example(
            run, name if name in CASES else "extend", 90 if name == "shorten" else 180
        )
        base = run["base"]
        # Normalized local exercise. Never publish an actual guest token, date or address.
        args["now"] = ANCHOR
        args["display"] = ANCHOR + 1
        args["watch"].update(start=ANCHOR - 600, expires=ANCHOR + 400)
        original = args["watch"]["instance"]
        args["watch"]["instance"] = "00000000-0000-4000-8000-000000000001"
        args["data"]["request"] = ANCHOR
        line = args["data"]["window"]
        if line:
            args["data"]["window"] = dict(
                line,
                read=ANCHOR,
                instance=args["watch"]["instance"]
                if line["instance"] == original
                else "00000000-0000-4000-8000-000000000002",
                **{
                    "from": line["from"] - base + ANCHOR,
                    "until": line["until"] - base + ANCHOR,
                },
            )
        if name == "revoked":
            args["watch"]["active"] = False
        if name == "expired":
            args["watch"]["expires"] = ANCHOR + 179
        if name == "replay":
            args["watch"]["expected"] = "b" * 32
        cases[name] = args
    return {"clock": "normalized exercise, UTC epoch seconds", "cases": cases}


def verify(report):
    check(
        report["plugin_sha256"]
        == hashlib.sha256(pack_woo.window_package()).hexdigest(),
        "Rebuild and rerun plugin",
    )
    stores = report["stores"]
    check(
        [s["versions"]["timezone"] for s in stores] == ["Asia/Seoul", "UTC"],
        "Expected both local clocks",
    )
    seen_instances = set()
    for run in stores:
        check(type(run["orders"]) is int and run["orders"] == 0, "Unexpected order")
        rows = run["rows"]
        check(set(rows) == set(CASES), "Incomplete scenarios")
        check(
            set(run["controls"]) == set(EXTRA)
            and all(
                c["exposed"] is False and c["cart"] == "ready" and c["calls"] == 4
                for c in run["controls"].values()
            ),
            "Ineligible line exposed or cart not exercised",
        )
        base = run["base"]
        route = f"products/{run['id']}"
        offset = "+09:00" if run["versions"]["timezone"] == "Asia/Seoul" else "+00:00"
        instances = {}
        for case, row in rows.items():
            check(
                base <= row["request"] <= row["arrival"] < base + 59,
                "Invalid trial clock",
            )
            if case == "empty":
                check(
                    row["quote"]["status"] == "unavailable"
                    and row["calls"] == [route]
                    and row.get("window") is None,
                    "No stock",
                )
                continue
            check(
                row["calls"]
                == [route, "cart", "cart/update-customer", "cart/add-item"],
                "Changed request count",
            )
            unit = {"cancel": 150000, "freight": 99000}.get(case, 100000)
            # Check even the deliberately over-budget quotes against their own totals.
            check(
                row["unit"] == unit
                and row["quote"]["shipping"] == (15000 if case == "freight" else 0)
                and row["quote"]["tax"] == 0
                and within_budget(
                    {"id": run["id"], "sku": "WINDOW-1", "budget": 150000}, row
                ),
                "Unexpected cart",
            )
            line = row["window"]
            # The isolated fixture has no other extension on this line. The echo
            # was replaced with a same-length ASCII token before saving.
            encoded = json.dumps(
                {"offerwatch-window": line or {}}, separators=(",", ":")
            )
            check(row["added_bytes"] == len(encoded) - 2, "Changed extension size")
            if case == "cancel":
                check(line is None and row["public"] == [None, None], "Cancelled")
                continue
            check(
                isinstance(line, dict)
                and set(line)
                == {"campaign", "instance", "from", "until", "check", "read"},
                "Missing sale proof",
            )
            tag = "lamp-jan" if case == "retag" else "lamp-dec"
            start = base - (300 if case == "relist" else 600)
            check(
                line["from"] == start
                and line["until"] == base + CASES[case]
                and line["campaign"] == tag,
                "Sale identity or timing mismatch",
            )
            instances[case] = line["instance"]
            # Isolate response validity from the approval for the original promotion.
            # Read the line against its own identity, budget and zero lead.
            args = example(run, case, 0)
            args["watch"].update(
                instance=line["instance"], campaign=tag, start=start, budget=150000
            )
            check(evaluate(**args) == "candidate", "Unusable quote or stale response")
            check(
                isinstance(row["public"], list)
                and len(row["public"]) == 2
                and all(
                    isinstance(x, str) and x.endswith(offset) for x in row["public"]
                )
                and [datetime.fromisoformat(x).timestamp() for x in row["public"]]
                == [start, base + CASES[case]],
                "Native timing mismatch",
            )
        check(
            all(
                instances[n] == instances["unchanged"]
                for n in ("extend", "shorten", "119", "121")
            )
            and len({instances[n] for n in ("unchanged", "relist", "retag", "reused")})
            == 4,
            "Sale instance not preserved on correction or reused after cancellation",
        )
        check(seen_instances.isdisjoint(instances.values()), "Repeated store capture")
        seen_instances.update(instances.values())
        check(
            observations(run) == run["audit"] and grid(run) == run["replay"],
            "Changed evidence",
        )
        check(
            run["audit"]["stats"]["line"]
            == {"eligible": 5, "correct": 5, "false": 0, "missed": 0},
            "Expected five timely candidates without false positives",
        )
    check(json.loads(DEMO.read_bytes()) == demo(report["stores"][0]), "Changed example")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        stores = []
        for zone in ("Asia/Seoul", "UTC"):
            with store(zone=zone, bytecode=True, window=True) as ask:
                run = trial(ask)
            run.update(audit=observations(run), replay=grid(run))
            stores.append(run)
        report = {
            "plugin_sha256": hashlib.sha256(pack_woo.window_package()).hexdigest(),
            "stores": stores,
        }
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        DEMO.write_text(json.dumps(demo(stores[0]), indent=2) + "\n")
    report = json.loads(REPORT.read_bytes())
    verify(report)
    print(report["stores"][0]["audit"]["stats"], report["stores"][0]["replay"])


if __name__ == "__main__":
    main()

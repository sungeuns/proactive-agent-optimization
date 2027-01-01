"""Local watch bindings on independently persisted anonymous WooCommerce carts."""

import argparse
import importlib.util
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .prices import require
from .probe import ROOT

REPORT = ROOT / "results/basket-drift.json"
NAMES = ("original", "units", "variation", "away", "removed")
FIRST = (
    "open",
    "change",
    "cut",
    "before",
    "after",
    "cheap",
    "reduce",
    "restore",
    "normal",
    "floor",
    "free",
    "out",
    "back",
    "again",
)
SECOND = ("start", "expire", "repeat", "unexpire", "repeat")
SEED = {
    "sku": "BED-QUEEN",
    "currency": "KRW",
    "decimals": 0,
    "count": 1,
    "coupon_applied": True,
    "status": "ready",
    "discount": 10000,
    "tax": 0,
}


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("ow_binding", runtime.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with TemporaryDirectory(prefix="ow-bd-") as folder:
        dest = Path(folder)
        for name in ("patch", "fixture", "rest", "zones", "basket_drift"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "if ($role==='discovery') {"
        env = "if ($role==='workload') $_SERVER"
        require(template.count(marker) == template.count(env) == 1, "Harness changed")
        route = """if ($role==='basket_drift') {
    require __DIR__.'/basket_drift.php';
    ow_reply(bd_dispatch($input));
}
"""
        uri = """if ($role==='basket_drift') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.
    (in_array($input['op'],['prime','fresh'],true)?'products':'cart');
"""
        (dest / "bootstrap.php").write_text(
            template.replace(marker, route + marker).replace(env, uri + env)
        )
        mod.HERE = dest
        with mod.store(bytecode=True) as ask:
            yield ask


def measure():
    with lab() as ask, ThreadPoolExecutor(6) as pool:
        versions = ask("versions")
        q = ask("seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False)[
            "ids"
        ]["BED-QUEEN"]
        ask("zones", op="setup")
        ask("zones", op="set", country="JP", before_coupon=True)
        rows = []
        new = []

        def cart(op, slot=0):
            return ask("basket_drift", op=op, slot=slot)

        for phase, steps in enumerate((FIRST, SECOND)):
            keys = {0: "original"} if phase else dict(enumerate(NAMES))
            prime = [pool.submit(cart, "prime", i + 5 * phase) for i in keys]
            new.append([p.result() for p in prime])
            for step in steps:
                change = {}
                if step == "change":
                    jobs = {
                        NAMES[i]: pool.submit(cart, "change", i) for i in range(1, 5)
                    }
                    change = {name: p.result() for name, p in jobs.items()}
                if step in ("before", "after", "free", "cheap", "normal"):
                    ask(
                        "terms",
                        before_coupon=step in ("before", "free"),
                        cost=5000 if step == "cheap" else 15000,
                    )
                if step in ("cut", "floor"):
                    ask("update", id=q, price=100000 if step == "cut" else 99999)
                if step in ("reduce", "restore", "expire", "unexpire"):
                    ask("basket_drift", op="edit", action=step)
                if step in ("out", "back"):
                    ask("update", id=q, stock=step == "back")
                source = pool.submit(cart, "fresh")
                jobs = {
                    name: pool.submit(cart, "read", i + 5 * phase)
                    for i, name in keys.items()
                }
                row = {
                    "phase": phase,
                    "step": step,
                    "changes": change,
                    "fresh": source.result(),
                    "sessions": {k: v.result() for k, v in jobs.items()},
                }
                rows.append(row)
                print(
                    step,
                    row["fresh"]["quote"]["total"],
                    [e["view"]["total"] for e in row["sessions"].values()],
                    row["sessions"]["original"]["view"]["available"],
                    flush=True,
                )
        orders = ask("orders")["count"]
    return {"versions": versions, "orders": orders, "primed": new, "rows": rows}


FOLLOW = ROOT / "results/basket-drift-follow.json"
GROUPS = ("both_a", "both_b", "first", "skip_a", "skip_b")
ROUNDS = ("enrolled", "invalid", "repeat", "reactivated", "sale", "again")


def selected(step):
    if step == "invalid":
        return GROUPS[:3]
    if step == "repeat":
        return GROUPS[:2]
    return GROUPS


def follow():
    with lab() as ask, ThreadPoolExecutor(6) as pool:
        versions = ask("versions")
        q = ask("seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=True)[
            "ids"
        ]["BED-QUEEN"]
        rows = []
        primed = []

        def cart(op, slot=0):
            return ask("basket_drift", op=op, slot=slot)

        for phase, kind in enumerate(("coupon", "stock")):
            if phase:
                ask("update", id=q, price=120000)
            ids = {
                name: i + 5 * phase
                for i, name in enumerate(GROUPS if not phase else reversed(GROUPS))
            }
            jobs = [pool.submit(cart, "prime", v) for v in ids.values()]
            primed.append([j.result() for j in jobs])
            for step in ROUNDS:
                if step in ("invalid", "reactivated"):
                    if phase:
                        ask("update", id=q, stock=step != "invalid")
                    else:
                        ask(
                            "basket_drift",
                            op="edit",
                            action="expire" if step == "invalid" else "unexpire",
                        )
                if step == "sale":
                    ask("update", id=q, price=100000)
                source = pool.submit(cart, "fresh")
                active = selected(step)
                futures = {
                    name: pool.submit(cart, "read", ids[name])
                    for name in ids
                    if name in active
                }
                sessions = {name: j.result() for name, j in futures.items()}
                fresh = source.result()
                rows.append(
                    {"kind": kind, "step": step, "fresh": fresh, "sessions": sessions}
                )
                print(
                    kind,
                    step,
                    fresh["quote"]["total"],
                    {k: v["view"]["total"] for k, v in sessions.items()},
                    flush=True,
                )
        orders = ask("orders")["count"]
    return {"versions": versions, "orders": orders, "primed": primed, "rows": rows}


def expected_view(
    price,
    discount=10000,
    fee=15000,
    *,
    before=True,
    option="queen",
    units=1,
    zone="home",
    errors=0,
):
    basis = price * units - (0 if before else discount)
    delivery = 0 if basis >= 100000 else fee
    return {
        "available": True,
        "option": option,
        "units": units,
        "destination": zone,
        "coupon": discount > 0,
        "errors": errors,
        "priced": True,
        "shipping_ok": True,
        "subtotal": price * units,
        "shipping": delivery,
        "discount": discount,
        "tax": 0,
        "total": price * units - discount + delivery,
    }


def independent(view, status="ready"):
    if status == "ready":
        quote = SEED | {k: view[k] for k in ("shipping", "discount", "total")}
    else:
        quote = {
            "status": status,
            "count": 0,
            "coupon_applied": False,
            **dict.fromkeys(
                ("sku", "currency", "decimals", "tax", "discount", "shipping", "total")
            ),
        }
    return {"calls": 1 if status == "unavailable" else 5, "quote": quote}


def same(actual, expected, label):
    # Strict typing also catches true in place of a numeric 1 and any extra data.
    require(
        json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True),
        label,
    )


def verify(data, *, supplement=False):
    require(
        set(data) == {"versions", "orders", "rows", "primed"} and data["orders"] == 0,
        "Unexpected run or orders",
    )
    v = data["versions"]
    require(
        set(v)
        == {"database", "db_schema", "php", "timezone", "woocommerce", "wordpress"}
        and v["timezone"] == "Asia/Seoul"
        and v["woocommerce"] == "11.4.1"
        and v["wordpress"] == "7.2",
        "Lab version",
    )
    prime = independent(expected_view(120000))
    if supplement:
        same(
            data["primed"],
            [[prime] * 5, [prime] * 5],
            "Unexpected follow-up enrollment",
        )
        expected = []
        for kind in ("coupon", "stock"):
            for step in ROUNDS:
                invalid = step in ("invalid", "repeat")
                price = 100000 if step in ("sale", "again") else 120000
                status = (
                    ("coupon_rejected" if kind == "coupon" else "unavailable")
                    if invalid
                    else "ready"
                )
                sessions = {}
                for group in selected(step):
                    affected = (
                        kind == "coupon" and step != "enrolled" and group in GROUPS[:3]
                    )
                    errors = int(invalid and (kind == "stock" or step == "invalid"))
                    view = expected_view(price, 0 if affected else 10000, errors=errors)
                    sessions[group] = {"calls": 1, "view": view}
                expected.append(
                    {
                        "step": step,
                        "kind": kind,
                        "sessions": sessions,
                        "fresh": independent(expected_view(price), status),
                    }
                )
        same(data["rows"], expected, "Expiry or stock control changed")
        return
    same(
        data["primed"],
        [[prime] * 5, [independent(expected_view(99999))]],
        "Unexpected enrollment",
    )
    expected = []
    for i, step in enumerate(FIRST + SECOND):
        phase = int(i >= len(FIRST))
        price = 120000 if i < 2 else 100000 if i < 9 else 99999
        fee = 5000 if 5 <= i < 8 else 15000
        amount = 3000 if i == 6 else 10000
        before = i == 3 or i >= 10
        unavailable = step == "out"
        status = (
            "unavailable"
            if unavailable
            else "coupon_rejected"
            if 15 <= i <= 16
            else "ready"
        )
        new = independent(expected_view(price, amount, fee, before=before), status)
        sessions = {}
        changes = {}
        for key in ("original",) if phase else NAMES:
            variant = key == "variation" and i > 0
            distant = key == "away" and i > 0
            applied = not ((key == "removed" and i > 0) or i >= 15)
            view = expected_view(
                80000 if variant else price,
                amount if applied else 0,
                15000 if distant else fee,
                before=distant or before,
                option="single" if variant else "queen",
                units=2 if i > 0 and key == "units" else 1,
                zone="away" if distant else "home",
                errors=int((unavailable and not variant) or i == 15),
            )
            sessions[key] = {"calls": 1, "view": view}
            if i == 1 and key != "original":
                changes[key] = {"calls": 3 if variant else 2, "view": view}
        expected.append(
            {
                "phase": phase,
                "step": step,
                "sessions": sessions,
                "fresh": new,
                "changes": changes,
            }
        )
    same(data["rows"], expected, "Observed watch conditions changed")


def classify(view):
    """Only the synthetic option, quantity, destination and coupon originally approved."""
    if view["option"] != "queen" or view["units"] != 1 or view["destination"] != "home":
        return "mismatch"
    if (
        view["errors"]
        or not view["available"]
        or not view["priced"]
        or not view["shipping_ok"]
    ):
        return "recheck"
    if not view["coupon"] or not view["discount"]:
        return "mismatch"
    if (
        view["subtotal"] + view["shipping"] + view["tax"] - view["discount"]
        != view["total"]
    ):
        return "recheck"
    return "candidate" if 0 < view["total"] <= 100000 else "above"


def summarize(data, *, supplement=False):
    verify(data, supplement=supplement)
    output = {
        "samples": 0,
        "fresh": 0,
        "fresh_calls": 0,
        "amount_only": 0,
        "match_line": 0,
        "match_destination": 0,
        "bound": 0,
        "wrong_amount": 0,
        "wrong_binding": 0,
        "invalid": 0,
        "logically_eligible": 0,
    }
    for row in data["rows"]:
        original = row["fresh"]["quote"]
        output["fresh"] += 1
        output["fresh_calls"] += row["fresh"]["calls"]
        for read in row["sessions"].values():
            view = read["view"]
            output["samples"] += 1
            personal = original["status"] == "ready" and original["total"] <= 100000
            output["logically_eligible"] += int(personal)
            state = classify(view)
            exact_line = view["option"] == "queen" and view["units"] == 1
            output["invalid"] += int(state in ("recheck", "mismatch"))
            if 0 < view["total"] <= 100000:
                output["amount_only"] += 1
                output["match_line"] += int(exact_line)
                output["match_destination"] += int(
                    exact_line and view["destination"] == "home"
                )
                output["wrong_binding"] += int(state != "candidate")
                output["wrong_amount"] += int(original["total"] != view["total"])
            if state == "candidate":
                require(
                    personal and original["total"] == view["total"],
                    "Incorrect synthetic acceptance",
                )
                output["bound"] += 1
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    if args.record:
        if args.record.exists():
            parser.error("Use a new file")
        records = follow() if args.follow else measure()
    else:
        records = json.loads((FOLLOW if args.follow else REPORT).read_bytes())
    print(json.dumps(summarize(records, supplement=args.follow), sort_keys=True))
    if args.record:
        with args.record.open("xb") as f:
            f.write(
                (
                    json.dumps(records, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode()
            )


if __name__ == "__main__":
    main()

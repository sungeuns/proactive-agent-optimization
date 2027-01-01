"""Compare local, host-approved single-item quotes. Never fetch, order or send."""

import sys

from tools import offerwatch_catch_fare as fare
from tools import offerwatch_catch_fare_slice as slices
from tools import offerwatch_catch_notice_cli as inputs
from tools import offerwatch_catch_pool_cli as original

w, need = fare.w, fare.need


def extremes(ordered, cap):
    """Ascending (amount, SKU) tuples. Keep the budget private on this device."""
    first, last = None, None
    for amount, name in ordered:
        if amount > cap:
            break
        if first is None:
            first = name
        last = name
    if first is None:
        return []
    return [first] if first == last else [first, last]


def pair(
    *,
    approved,
    products,
    cap,
    now_ms,
    consent,
    fresh,
    kr_single,
    shared_threshold,
    any_one,
):
    """Suggest up to two private checks when a stable, common policy was verified."""
    need(consent is True and fresh is True and kr_single is True)
    need(shared_threshold is True and any_one is True)
    now = w.num(now_ms)
    items = fare.notice.snapshot(approved, w.encode(products).encode())
    ordered = sorted(
        (item["unit"], sku)
        for sku, item in items.items()
        if item["status"] == "timed"
        and item["start_ms"] <= now
        and now + fare.notice.batch.DISPLAY_MS < item["end_ms"]
    )
    checks = extremes(ordered, w.num(cap))
    return {"check_first": checks, "unexamined": sorted(approved.keys() - set(checks))}


def plan(*, approved, products, previous, cap, now_ms, consent, fresh, kr_single):
    """Use current timed offers only. An absent fee never means free delivery."""
    need(consent is True and fresh is True and kr_single is True)
    now = w.num(now_ms)
    items = fare.snapshot(approved, w.encode(products).encode())
    need(type(previous) is dict and previous.keys() <= approved.keys())
    active = {
        sku: item
        for sku, item in items.items()
        if item["status"] == "timed"
        and item["start_ms"] <= now
        and now + fare.notice.batch.DISPLAY_MS < item["end_ms"]
    }
    order = fare.order(active, cap)
    return {
        "order": order,
        "unknown": [sku for sku in order if active[sku]["fee"] is None],
        "hold": sorted(approved.keys() - active.keys()),
        "changes": fare.changes(active, previous) if previous else {},
    }


def review(data):
    """Check private record shapes even when an early hold skips quote comparison."""
    w.fields(
        data,
        "approved",
        "products",
        "entries",
        "requested_ms",
        "observed_ms",
        "now_ms",
        "consent",
        "fresh",
        "kr_single",
    )
    fare.notice.scope(data["approved"])
    entries = data["entries"]
    need(type(entries) is dict and entries.keys() == data["approved"].keys())
    for sku, entry in entries.items():
        w.fields(entry, "bill", "verified", "guard")
        bill, verified, guard = entry["bill"], entry["verified"], entry["guard"]
        w.fields(
            bill, "sku", "unit", "fee", "qty", "total", "on_sale", "stock", "checked_ms"
        )
        w.fields(verified, "sku", "total", "status", "announced_end_ms", "until_ms")
        w.fields(guard, "status", "until_ms")
        need(bill["sku"] == verified["sku"] == sku)
        need(verified["status"] == "verified" and guard["status"] == "current")
        need(
            bill["on_sale"] is True
            and bill["stock"] is True
            and w.num(bill["qty"]) == 1
        )
        need(
            w.num(bill["unit"]) + w.num(bill["fee"], 0)
            == w.num(bill["total"])
            == w.num(verified["total"])
        )
        w.num(verified["until_ms"])
        w.num(guard["until_ms"])
        if verified["announced_end_ms"] is not None:
            w.num(verified["announced_end_ms"])
    return fare.review(**data)


def _sample(before, after, *, known):
    """Two synthetic price lists with a changing free-shipping threshold, in won."""
    approved, products, entries, actual = {}, [], {}, {}
    for i, unit in enumerate(range(95000, 89000, -1000), 1):
        sku = f"WX-{i}"
        approved[sku] = i
        old = 0 if unit >= before else 4000
        actual[sku] = 0 if unit >= after else 4000
        ext = {"offerwatch_notice": {"start": 1, "end": 20}}
        if known:
            ext["offerwatch_fare"] = {"kr_guest": actual[sku]}
        products.append(
            {
                "id": i,
                "sku": sku,
                "type": "simple",
                "on_sale": True,
                "is_in_stock": True,
                "is_purchasable": True,
                "is_password_protected": False,
                "prices": {
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                    "price": str(unit),
                    "sale_price": str(unit),
                    "regular_price": "120000",
                },
                "extensions": ext,
            }
        )
        entries[sku] = {
            "bill": {
                "sku": sku,
                "unit": unit,
                "fee": old,
                "qty": 1,
                "total": unit + old,
                "on_sale": True,
                "stock": True,
                "checked_ms": 2000,
            },
            "verified": {
                "sku": sku,
                "total": unit + old,
                "status": "verified",
                "announced_end_ms": 20000,
                "until_ms": 20000,
            },
            "guard": {"status": "current", "until_ms": 20000},
        }
    return {
        "approved": approved,
        "products": products,
        "entries": entries,
        "requested_ms": 2100,
        "observed_ms": 2200,
        "now_ms": 2300,
        "consent": True,
        "fresh": True,
        "kr_single": True,
    }, actual


def _scenario(before, after, *, known=True):
    data, actual = _sample(before, after, known=known)
    entries = data["entries"]

    def score(results, rechecks):
        matched = {
            s: r["total"] for s, r in results.items() if r["status"] == "matched"
        }
        return {
            "rechecks": rechecks,
            "wrong": sum(
                t != entries[s]["bill"]["unit"] + actual[s] for s, t in matched.items()
            ),
            "held": len(entries) - len(matched),
        }

    price_only = score(
        fare.notice.review(**{k: v for k, v in data.items() if k != "kr_single"}), 0
    )
    initial = review(data)
    selected = [
        s for s, r in initial.items() if r["status"] in ("fare_changed", "no_fare")
    ]
    for s in selected:
        bill = entries[s]["bill"]
        bill.update(fee=actual[s], total=bill["unit"] + actual[s], checked_ms=2400)
        entries[s]["verified"]["total"] = bill["total"]
    # A second synthetic observation follows the new quote even if the hint stays missing.
    data.update(requested_ms=2500, observed_ms=2600, now_ms=2700)
    return {
        "initial_quotes": len(entries),
        "price_only": price_only,
        "selective": score(review(data), len(selected)),
    }


def demo():
    return {
        "simulation": True,
        "orders": 0,
        "sent": 0,
        "down": _scenario(100000, 93000),
        "up": _scenario(93000, 100000),
        "unknown": _scenario(100000, 93000, known=False),
    }


COMMANDS = (
    "fare",
    "fare-path",
    "fare-plan",
    "fare-pair",
    "fare-groups",
    "fare-recheck",
)


def execute(args, source):
    if args == ["fare-demo"]:
        return demo()
    need(len(args) == 1 and args[0] in COMMANDS)
    obj = inputs.read(source.read(inputs.LIMIT + 1))
    if args[0] == "fare-path":
        w.fields(obj, "approved")
        return {"path": fare.path(obj["approved"])}
    if args[0] == "fare-plan":
        return plan(**obj)
    if args[0] == "fare-pair":
        return pair(**obj)
    if args[0] == "fare-groups":
        return {"groups": slices.groups(**obj)}
    if args[0] == "fare-recheck":
        return slices.recheck(**obj)
    return review(obj)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in (*COMMANDS, "fare-demo"):
        return original.main()
    try:
        print(w.encode(execute(sys.argv[1:], sys.stdin.buffer)))
        return 0
    except (
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
        OverflowError,
        OSError,
        AttributeError,
    ):
        print(w.encode({"status": "hold"}))
        return 2

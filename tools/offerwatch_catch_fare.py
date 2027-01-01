"""Offline comparison only. A public single-item shipping hint never authorizes checkout."""

import json
import re

from tools import offerwatch_catch_notice as notice

w, need = notice.w, notice.need


def path(approved):
    return notice.path(approved) + "%2Cextensions.offerwatch_fare"


def snapshot(approved, raw):
    items = notice.snapshot(approved, raw)
    for row in json.loads(raw):
        sku = row["sku"]
        if sku not in items:
            continue
        info = (row.get("extensions") or {}).get("offerwatch_fare", {})
        fee = None
        if info not in ({}, []):
            w.fields(info, "kr_guest")
            fee = w.num(info["kr_guest"], 0, 99999999999)
            need(row["on_sale"] is True)
        items[sku]["fee"] = fee
    return items


def changes(items, previous):
    """Audit old amounts for planning. No consent, freshness or eligibility inference."""
    notice.catalog.scope(list(previous))
    out = {}
    for name in sorted(previous):
        old = previous[name]
        w.fields(old, "unit", "fee")
        unit = w.num(old["unit"])
        fee = w.num(old["fee"], 0)
        item = items.get(name)
        if item is None or item["status"] != "timed":
            out[name] = "hold"
        elif item["fee"] is None or item["unit"] != unit or item["fee"] != fee:
            out[name] = "recheck"
        else:
            out[name] = "same_amount"
    return out


def review(
    *,
    approved,
    products,
    entries,
    requested_ms,
    observed_ms,
    now_ms,
    consent,
    fresh,
    kr_single,
):
    """Trusted host attests a matching reviewed KR guest context and obtains fresh guards."""
    need(kr_single is True)
    states = notice.review(
        approved=approved,
        products=products,
        entries=entries,
        requested_ms=requested_ms,
        observed_ms=observed_ms,
        now_ms=now_ms,
        consent=consent,
        fresh=fresh,
    )
    items = snapshot(approved, w.encode(products).encode())
    for sku, state in states.items():
        if state["status"] == "matched":
            current = items[sku]["fee"]
            if current is None:
                states[sku] = {"status": "no_fare"}
            elif current != entries[sku]["bill"]["fee"]:
                states[sku] = {"status": "fare_changed"}
    return states


def order(items, cap):
    """Rank timed alternatives, retaining unknown and seemingly expensive items."""
    cap = w.num(cap)

    def key(name):
        item = items[name]
        unit = w.num(item["unit"])
        if item["fee"] is None:
            return 1, unit, name
        total = unit + w.num(item["fee"], 0)
        return 2 if total > cap else 0, total, name

    return sorted((n for n, i in items.items() if i["status"] == "timed"), key=key)


def visible(items):
    """Exact reference HTML fixture for equal-information comparisons, not arbitrary pages."""
    return "".join(
        f"<p>{w.sku(s)} | KRW {w.num(i['unit'])} | KR guest {w.num(i['fee'], 0)} | {w.num(i['start_ms'])} to {w.num(i['end_ms'])} UTC ms</p>\n"
        for s, i in sorted(items.items())
    ).encode()


LINE = re.compile(
    r"<p>([A-Za-z0-9_.-]{1,64}) \| KRW ([0-9]{1,13}) \| KR guest ([0-9]{1,11}) \| ([0-9]{1,13}) to ([0-9]{1,13}) UTC ms</p>"
)


def read_visible(raw, names):
    need(type(raw) is bytes and 0 < len(raw) <= 32768)
    out = {}
    for line in raw.decode("ascii").splitlines():
        match = LINE.fullmatch(line)
        need(match)
        name, price, fee, start, end = match.groups()
        need(name not in out and int(start) < int(end))
        out[name] = {
            "sku": name,
            "unit": int(price),
            "fee": int(fee),
            "status": "timed",
            "start_ms": int(start),
            "end_ms": int(end),
        }
    need(sorted(out) == notice.catalog.scope(names) and visible(out) == raw)
    return out

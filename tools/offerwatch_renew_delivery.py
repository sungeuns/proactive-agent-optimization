"""Private, restartable pilot. A host supplies trusted observations, carts and actual receipts."""

import hashlib
import json
import secrets
from dataclasses import replace

from tools import offerwatch_catch_renew as renew
from tools import offerwatch_catch_seen as ledger
from tools import offerwatch_renew_calendar as calendar

echo, w, need = renew.echo, renew.w, renew.need
now = echo.utc_ms
DISPLAY = echo.fare.notice.batch.DISPLAY_MS


def bind(read, packet, *, store, origin_current):
    """Only use a host-paired packet for this exact Woo response, never an untrusted file."""
    need(type(read) is echo.Read)
    group, items = renew._live(read, store, read.observed_ms, origin_current)
    calendar.inspect(packet, 1, read.requested_ms)
    start, end, rows = json.loads(packet)
    need((start, end) == (read.requested_ms, read.observed_ms))
    need([row[0] for row in rows] == sorted(group) == sorted(items))
    products = w.read(read.raw)
    for product, row in zip(
        sorted(products, key=lambda p: p["sku"]), rows, strict=True
    ):
        name, regular, unit, *evidence = row
        need(product["sku"] == name and group[name] == product["id"])
        prices = product["prices"]
        need(str(regular) == prices["regular_price"] and unit == items[name]["unit"])
        need(product["on_sale"] is (unit < regular))
        if product.get("extensions") in (None, []):
            product["extensions"] = {}
        extra = product["extensions"]
        old = extra.get(renew.EXT)
        if evidence:
            a, b, prior = evidence
            proof = {"id": group[name], "from_ms": a, "to_ms": b, "unit": prior}
            renew._proof(proof, group[name])
            if old not in (None, {}, []):
                need(w.encode(old) == w.encode(proof))
            extra[renew.EXT] = proof
        else:
            need(old in (None, {}, []))
    raw = w.encode(products).encode()
    need(len(raw) <= 131072)
    return replace(read, raw=raw)


def _summary(state):
    return {
        "pending": state["pending"] is not None,
        "blocked": len(state["blocked"]),
        "confirmed": sum(
            item["last_shown_ms"] is not None for item in state["watches"].values()
        ),
    }


def open_watch(
    path, *, store, scope, approved, watches, until_ms, consent, kr_single, clock=now
):
    need(consent is True and kr_single is True and type(watches) is dict)
    approved_names = echo.fare.notice.scope(approved)
    need(set(echo.fare.notice.catalog.scope(list(watches))) <= set(approved_names))
    until = w.num(until_ms)
    for row in watches.values():
        w.fields(row, "registered_ms", "last_shown_ms", "cap")
        cutoff = w.num(row["registered_ms"], 1, until - 1)
        if row["last_shown_ms"] is not None:
            w.num(row["last_shown_ms"], cutoff, until - 1)
        w.num(row["cap"])
    initial = {
        "kind": "renewal",
        "approved": approved,
        "watches": watches,
        "until": until,
        "blocked": [],
        "pending": None,
    }
    # Validate before exclusive creation. Never replace an interrupted host ledger.
    t = w.num(clock(), 1, until - 1)
    need(all((r["last_shown_ms"] or r["registered_ms"]) <= t for r in watches.values()))
    with ledger._transaction(path, store, scope, lambda: t, initial=initial) as (s, _):
        return _summary(s)


def status(path, *, store, scope, clock=now):
    with ledger._transaction(path, store, scope, clock) as (s, _):
        need(s.get("kind") == "renewal")
        return _summary(s)


def cancel(path, *, store, scope, clock=now):
    with ledger._transaction(path, store, scope, clock, erase=True) as (s, _):
        need(s.get("kind") == "renewal")
        return {"status": "cancelled"}


def _digest(read):
    return hashlib.sha256(
        w.encode([read.requested_ms, read.observed_ms]).encode() + read.raw
    ).hexdigest()


def _watching(s):
    return {k: v for k, v in s["watches"].items() if k not in s["blocked"]}


def claim(
    path,
    read,
    packet,
    *,
    store,
    scope,
    limit,
    consent,
    kr_single,
    origin_current,
    clock=now,
):
    need(consent is True and kr_single is True)
    with ledger._transaction(path, store, scope, clock) as (s, t):
        need(
            s.get("kind") == "renewal"
            and s["pending"] is None
            and t + DISPLAY < s["until"]
        )
        item = bind(read, packet, store=store, origin_current=origin_current)
        need(item.scope == tuple(sorted(s["approved"].items())))
        need(item.requested_ms <= item.observed_ms <= t <= item.requested_ms + 1000)
        w.num(limit, 0, 100)
        watching = _watching(s)
        if not watching:
            return {"ticket": None, "check": [], "deferred": []}
        selection = renew.select(
            item,
            store=store,
            origin_current=True,
            consent=True,
            kr_single=True,
            now_ms=t,
            watches=watching,
            limit=limit,
        )
        names = selection["check"]
        token = None
        if names:
            token = secrets.token_hex(16)
            s["pending"] = {
                "ticket": token,
                "claimed": t,
                "read": _digest(item),
                "limit": limit,
                "names": names,
                "armed": None,
                "attempts": {},
            }
        return {"ticket": token, "check": names, "deferred": selection["deferred"]}


def arm(
    path,
    first,
    first_packet,
    last,
    last_packet,
    *,
    store,
    scope,
    ticket,
    entries,
    consent,
    kr_single,
    origin_current,
    clock=now,
):
    need(consent is True and kr_single is True)
    with ledger._transaction(path, store, scope, clock) as (s, t):
        need(s.get("kind") == "renewal")
        p = ledger._pending(s, ticket)
        need(
            p["armed"] is None
            and type(entries) is dict
            and entries
            and entries.keys() <= set(p["names"])
        )
        a = bind(first, first_packet, store=store, origin_current=origin_current)
        b = bind(last, last_packet, store=store, origin_current=origin_current)
        need(
            a.scope == b.scope == tuple(sorted(s["approved"].items()))
            and _digest(a) == p["read"]
        )
        need(p["claimed"] <= b.requested_ms and t <= a.requested_ms + 1000)
        out = renew.review(
            a,
            b,
            store=store,
            origin_current=True,
            consent=True,
            kr_single=True,
            now_ms=t,
            # A shorter offer can expire between observation and reservation.
            watches={name: s["watches"][name] for name in p["names"]},
            limit=p["limit"],
            entries=entries,
        )
        p["armed"] = t
        p["valid"] = {}
        for name, row in out.items():
            if (
                row["status"] != "matched"
                or entries[name]["bill"]["checked_ms"] < p["claimed"]
            ):
                out[name] = {"status": "hold"}
                continue
            deadline = min(s["until"], row["remove_by_ms"])
            start = min(deadline - DISPLAY, row["start_before_ms"])
            if t >= start:
                out[name] = {"status": "hold"}
                continue
            row.update(start_before_ms=start, remove_by_ms=deadline)
            p["valid"][name] = row
        return out


def once(path, *, store, scope, ticket, sku, consent, clock=now):
    """Consume the attempt before external I/O. Uncertain outcomes must never auto-retry."""
    with ledger._transaction(path, store, scope, clock) as (s, t):
        need(s.get("kind") == "renewal" and consent is True)
        p = ledger._pending(s, ticket)
        need(p["armed"] and sku in p["valid"] and sku not in p["attempts"])
        need(t < p["valid"][sku]["start_before_ms"])
        p["attempts"][sku] = t
        return True


def finish(path, *, store, scope, ticket, receipts, consent, clock=now):
    """Receipts come from the host's verified screen observer. Missing attempts are quarantined."""
    with ledger._transaction(path, store, scope, clock) as (s, t):
        need(s.get("kind") == "renewal" and consent is True)
        p = ledger._pending(s, ticket)
        need(type(receipts) is dict and receipts.keys() <= p["attempts"].keys())
        for name, attempt in p["attempts"].items():
            if name not in receipts:
                s["blocked"].append(name)
                continue
            row, expected = receipts[name], p["valid"][name]
            w.fields(row, "first_ms", "last_ms", "clear_ms", "total")
            first, last, clear = (
                w.num(row[k]) for k in ("first_ms", "last_ms", "clear_ms")
            )
            need(
                w.num(row["total"]) == expected["total"]
                and attempt <= first < expected["start_before_ms"]
                and first + 3000 <= last <= clear <= t
                and clear < expected["remove_by_ms"]
            )
            s["watches"][name]["last_shown_ms"] = first
        s["pending"] = None
        return _summary(s)

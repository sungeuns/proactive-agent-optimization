"""Check a seller's limited free-shipping commitment in a consenting host's cart."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import offerwatch_renew_firstbasket_link as link

book, watch, need = link.book, link.watch, link.need
cli, cart = link.confirm.cli, watch.cart
STAMP = "offerwatch-shipping/1"
TTL = 10000
CAP = 5000
SKEW = 250
GRACE = 2000
TITLE = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 지원</title><h1>무료배송 유지 조건</h1><dl>'
FIELDS = (
    "형식",
    "매장",
    "행사",
    "공개 기록",
    "최대 지원 원",
    "발급 후 밀리초",
    "지역",
    "조건",
)


def terms(doc):
    book.validate(doc)
    return {
        "format": STAMP,
        "shop": doc["shop"],
        "series": doc["series"],
        "board": book.checkpoint(doc),
        "maxKRW": CAP,
        "ttl_ms": TTL,
        "region": "KR-04524",
        "rule": "same-cart-items-no-increase",
    }


def declaration(doc, html=False):
    values = terms(doc)
    if not html:
        return book.encode(values)
    body = "".join(
        f"<dt>{name}</dt><dd>{v}</dd>"
        for name, v in zip(FIELDS, values.values(), strict=True)
    )
    return (
        TITLE
        + body
        + "</dl><p>이 카트의 상품별 인상이나 품절, 수량·지역 변경, 한도 초과 시 적용되지 않습니다.</p></html>"
    ).encode()


def approved(raw, doc):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    if raw.startswith(b"<"):
        need(raw == declaration(doc, True))
    else:
        proposal = book.decode(raw)
        need(
            proposal == terms(doc)
            and type(proposal["maxKRW"]) is type(proposal["ttl_ms"]) is int
        )


def support(a, b, threshold, delivery, elapsed, fault):
    """Shared counterfactual for a two-product store. Never changes a real cart."""
    for price in (a, b, threshold):
        book.number(price, 10**10)
    book.number(delivery, 10**9, 0)
    book.number(elapsed, 10**13, 0)
    need(
        fault
        in (
            "none",
            "session",
            "area",
            "items",
            "quantity",
            "stock",
            "duplicate",
            "cancel",
        )
    )
    fee = delivery if a + b < threshold else 0
    eligible = (
        fault == "none" and elapsed < TTL and a <= 60000 and b <= 50000 and fee <= CAP
    )
    return {
        "before": a + b + fee,
        "shippingSupport": fee if eligible else 0,
        "after": a + b + (0 if eligible else fee),
        "withinTerms": eligible,
    }


def valid_cart(row, expected, limit):
    need(row["ok"] is True and type(row["cart"]) is dict)
    raw = book.encode(row["cart"])
    return cart.verify(raw, expected, limit)


def protect(path, ask, raw, clock=watch.now):
    """An explicit opt-in. Side effects stay in the authenticated private host."""

    def guarded(op, data):
        if op != "show":
            return ask(op, data)
        state = watch.load(path)

        def fresh():
            t = clock()
            need(data["start"] <= t < data["before_ms"] and watch.load(path) == state)
            return t

        need(state.get("pending") == data)
        board = state["board"]
        approved(raw, board)
        quote = watch.assess(state, fresh())
        expected = quote["current"]
        need(
            quote["reason"] == data["reason"]
            and expected["free"]
            and expected["total"] == data["total"]
        )
        ref = {"shop": board["shop"], "series": board["series"]}
        begin = fresh()
        grant = ask(
            "cover",
            ref | {"ttl_ms": TTL, "maxKRW": CAP, "board": book.checkpoint(board)},
        )
        seen = fresh()
        need(
            begin <= seen
            and type(grant) is dict
            and set(grant) == {"issued_ms", "until_ms", "ok", "cart"}
        )
        start = book.number(grant["issued_ms"], 10**13)
        stop = book.number(grant["until_ms"], 10**13)
        need(begin - SKEW <= start <= seen + SKEW and stop - start == TTL)
        until = min(board["until"] * 1000, stop - SKEW)
        need(until >= data["before_ms"] + GRACE)
        valid_cart(grant, expected, state["limit"])
        need(fresh() >= seen)
        final = ask("covered", ref | {"path": cart.CART})
        now = fresh()
        need(
            now >= seen
            and type(final) is dict
            and set(final) == {"issued_ms", "until_ms", "ok", "cart", "saved", "at_ms"}
        )
        need(
            start == book.number(final["issued_ms"], 10**13)
            and stop == book.number(final["until_ms"], 10**13)
        )
        at = book.number(final["at_ms"], 10**13)
        need(max(start, seen - SKEW) <= at <= now + SKEW and at < stop)
        book.number(final["saved"], CAP + 1, 0)
        valid_cart(final, expected, state["limit"])
        need(fresh() >= now)
        return ask("show", data | {"maxKRW": CAP, "shipping_until_ms": until})

    state = watch.load(path)
    if state["active"] and not state.get("done") and not state.get("pending"):
        approved(raw, state["board"])
    return watch.review(path, guarded, False, clock)


def wire(op, data):
    if op not in ("covered", "cover"):
        return cli.wire(op, data)
    print(json.dumps({"request": op, "data": data}), flush=True)
    line = sys.stdin.buffer.readline(262145)
    need(line.endswith(b"\n") and len(line) <= 262144)
    return book.decode(line)


def main():
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print(
            "Use terms to publish a supported policy, protect with a connected host, or compare for local estimates."
        )
    if sys.argv[1:2] not in (["terms"], ["protect"], ["compare"]):
        return link.main()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="op", required=True)
    t = commands.add_parser("terms")
    t.add_argument("--board", type=Path, required=True)
    t.add_argument("--html", action="store_true")
    p = commands.add_parser("protect")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--terms", type=Path, required=True)
    c = commands.add_parser("compare")
    for key, value in (
        ("a", 60000),
        ("b", 50000),
        ("threshold", 110001),
        ("fee", 5000),
        ("elapsed", 1000),
    ):
        c.add_argument("--" + key, type=int, default=value)
    c.add_argument("--fault", default="none")
    args = parser.parse_args()
    try:
        if args.op == "terms":
            sys.stdout.buffer.write(
                declaration(cli.market.read(args.board)[0], args.html)
            )
        elif args.op == "compare":
            print(
                json.dumps(
                    support(
                        args.a,
                        args.b,
                        args.threshold,
                        args.fee,
                        args.elapsed,
                        args.fault,
                    )
                )
            )
        else:
            need(args.terms.is_file() and not args.terms.is_symlink())
            with args.terms.open("rb") as f:
                raw = f.read(4097)
            print(json.dumps(protect(args.db, wire, raw)))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        print(
            '{"action":"hold","error":"verify shipping terms and the current cart"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

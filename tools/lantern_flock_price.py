"""One fixed coupon and seller-guaranteed KRW minimum totals, in a closed lab.

Only the host can approve a price guarantee and authenticate the source.
A page cannot establish those facts. Never infer a minimum from a list price
at an arbitrary store. A new price list needs a new user-reviewed plan.
"""

import json
from copy import deepcopy
from dataclasses import replace

from . import lantern_flock as agent
from .lantern_cart import delivered, integer, need

TITLE = "<h2>쿠폰 적용 후 배송비 포함 최소 금액</h2>"


class _PrivateStore:
    """Route only the frozen base reader's ranked table to a separate namespace.

    A persistent empty view blocks accidental reuse with the ordinary reader,
    including after a crash. No SQL or schema names come from a seller.
    """

    def __init__(self, db, binding=None):
        self.binding = binding
        self.db = db

    @property
    def in_transaction(self):
        return self.db.in_transaction

    def __enter__(self):
        self.db.__enter__()
        return self

    def __exit__(self, *args):
        return self.db.__exit__(*args)

    def execute(self, sql, params=()):
        if sql == "BEGIN IMMEDIATE":
            return self.db.execute(sql)
        need(sql.count("ranked") == 1)
        if sql.startswith("CREATE TABLE ranked("):
            need(self.binding is not None)
            self.db.execute(
                "CREATE VIEW ranked AS SELECT NULL AS pin, NULL AS baseline, NULL AS used, NULL AS last, NULL AS state WHERE 0"
            )
            self.db.execute("CREATE TABLE floors(pin BLOB,terms TEXT)")
            self.db.execute("INSERT INTO floors VALUES (?,?)", self.binding)
        return self.db.execute(sql.replace("ranked", "priced_ranked"), params)


def appendix(rows, *, marked):
    need(type(marked) is bool and type(rows) is tuple and 1 <= len(rows) <= 442)
    flag = " data-ow-floor" if marked else ""
    result = [TITLE, "<ul>"]
    last = 0
    seen = set()
    for pid, sku, price in rows:
        need(
            agent.board.b.valid_id(pid)
            and pid > last
            and agent.board.b.SKU.fullmatch(sku)
            and sku not in seen
        )
        need(integer(price) and price > 0)
        seen.add(sku)
        last = pid
        result.append(f"<li>{pid} {sku} <strong{flag}>{price}</strong>원</li>")
    return "\n".join((*result, "</ul>"))


def split(plan, response):
    """Only the exact, approved seller layout. No discount stacking or substitutions."""
    raw = plan.page.body(*response)
    body, annex = raw.split("\n" + TITLE + "\n")
    notices = agent.islands._canonical(body, returning=False)
    (offer,) = notices.offers
    need(offer.marked is plan.marked)
    rows = []
    for line in annex.splitlines()[1:-1]:
        pid, sku, amount = line.removeprefix("<li>").split(" ", 2)
        rows.append((int(pid), sku, int(amount.split(">", 1)[1].split("<", 1)[0])))
    prices = tuple(rows)
    need(raw == body + "\n" + appendix(prices, marked=plan.marked))
    table = {(pid, sku): price for pid, sku, price in prices}
    need(all(k in table for k in offer.items))
    need(all((w.item, w.sku) in table for w in plan.watches))
    merchant, path, fresh, data = deepcopy(response)
    data["content"]["rendered"] = body
    return (merchant, path, fresh, data), (offer.code, offer.end, prices)


def _reduced(plan, terms):
    prices = {(pid, sku): price for pid, sku, price in terms[2]}
    subset = tuple(w for w in plan.watches if prices[(w.item, w.sku)] <= w.ceiling)
    need(subset)
    return replace(plan, watches=subset)


def enroll(db, plan, *, clock, permitted, fetch):
    """permitted must confirm the full ranking, monitoring and explicit floor mode.

    Refuse registration if all products are known to exceed their ceilings.
    Do not silently relax a ceiling. Only the subset with a possible match
    needs a watch, but both the whole grant and the offer terms are pinned.
    """
    agent._validate(db, plan)
    need(db.execute("SELECT count(*) FROM sqlite_master").fetchone() == (0,))

    def approved(full):
        return permitted(full, guaranteed=True)

    check = agent._Check(plan, clock, approved, plan.watches[0].start)
    check.tick()
    reply = fetch(plan.page.path())
    check.tick()
    body, terms = split(plan, reply)
    check.until = min(check.until, terms[1] * 1000)
    check.tick()
    subset = _reduced(plan, terms)
    agent.enroll(
        _PrivateStore(db, (agent._seal(plan, terms), json.dumps(terms))),
        subset,
        clock=check.tick,
        permitted=lambda _: approved(plan),
        fetch=lambda _: body,
    )


def wake(db, plan, *, clock, permitted, fetch, read_cart):
    """Recheck unchanged price guarantees on each wake before using a smaller plan."""
    agent._validate(db, plan)
    [(pin, raw)] = db.execute("SELECT pin,terms FROM floors")
    terms = json.loads(raw)
    need(pin == agent._seal(plan, terms))
    subset = _reduced(plan, terms)

    def read(path):
        response, current = split(plan, fetch(path))
        need(json.dumps(current) == raw)
        return response

    def approved(candidate):
        need(candidate == subset)
        return permitted(plan, guaranteed=True)

    def verified(w, code):
        merchant, fresh, cart = read_cart(w, code)
        need(merchant == w.merchant and fresh is True)
        minimum = next(
            price for pid, sku, price in terms[2] if pid == w.item and sku == w.sku
        )
        need(delivered(w.watch(code, terms[1]), cart) >= minimum)
        return merchant, fresh, cart

    return agent.wake(
        _PrivateStore(db),
        subset,
        clock=clock,
        permitted=approved,
        fetch=read,
        read_cart=verified,
    )

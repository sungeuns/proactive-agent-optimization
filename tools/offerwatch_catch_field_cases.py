"""Synthetic independent store decisions. Clocks use epoch seconds, quotes use ms."""

from tools import offerwatch_catch_field as app

need = app.need
SKU = "SKU0000"
MAIN = tuple("rank" + str(i) for i in range(1, 11))
FIRST = ("first", "first_last", "first_over")
NEW = ("signal", "urgent", "ended")
BLOCK = ("amend", "resume", "stock", "shipping", "cancel", "off", "reprice")
FAULT = ("stale", "wrong", "shared_error", "shared_old")
CASES = MAIN + FIRST + NEW + BLOCK + FAULT
TARGET = set(MAIN + FIRST + NEW + ("stale", "shared_old"))
MODES = (*app.LABELS, "all", "delta")
T = 1800000000


def prior(t, n, initial=False):
    app.agent.num(n, 1, 1000)
    return {
        "store": "shop1",
        "version": 1,
        "currency": "KRW",
        "channel": "mobile",
        "at": t - 60,
        "offers": [
            {
                "sku": f"SKU{i:04}",
                "active": True,
                "start": t - 600,
                "end": t + 8,
                "price": 120000 if initial else 95000,
                "episode": "A" + str(i),
            }
            for i in range(n)
        ],
    }


def fixture(case, t=T, n=10, position=None):
    need(case in CASES)
    initial = case in FIRST
    old = prior(t, n, initial)
    board = prior(t, n, initial)
    board["at"] = t
    row = board["offers"][0]
    if case in TARGET or case in {"stock", "shipping", "cancel", "reprice", "off"}:
        row.update(episode="B0", price=95000)
    if case in {"signal", "amend", "first_last"}:
        row.update(start=t - 3)
    elif case == "urgent":
        row["end"] = t + 3
    elif case == "ended":
        row.update(end=t - 1, active=False)
    elif case == "off":
        row["active"] = False
    if case in ("wrong", "shared_error"):
        row["episode"] = "B0"
    if case in ("stale", "shared_old"):
        row["episode"] = "A0"
    receipt = dict(row)
    if case == "wrong":
        receipt["episode"] = "A0"
    if case == "stale":
        receipt["episode"] = "B0"
    if case == "reprice":
        receipt["price"] = 96000
    if case == "first_over":
        board["offers"][-1]["price"] = 100001
    order = [r["sku"] for r in old["offers"]]
    if position is None:
        position = (
            int(case[4:]) - 1
            if case in MAIN
            else n - 1
            if case in ("signal", "first_last", "first_over", "amend")
            else 0
        )
    app.agent.num(position, 0, n - 1)
    order = order[-position:] + order[:-position]
    reviewed = {} if initial else {r["sku"]: [r["episode"]] for r in old["offers"]}
    interest = {"order": order, "limit": 100000, "consent": True, "reviewed": reviewed}
    return old, board, receipt, interest


def quote(case, board, receipt, sku, now):
    row = receipt if sku == SKU else app.agent.pick(board, sku)
    q = {k: board[k] for k in app.SCOPE}
    q.update({k: row[k] for k in ("sku", "price", "episode", "end", "active")})
    q.update(
        fee=6000 if case == "shipping" else 4000, stock=case != "stock", checked_ms=now
    )
    return q


def body(root, kind):
    old, board, _, _ = root
    if kind == "delta":
        change = app.delta.diff(old, board)
        complete = app.delta.packed(board)
        return app.agent.encode(
            change if app.delta.cost(change) < app.delta.cost(complete) else complete
        )
    return app.render(board, "html" if kind == "all" else kind)


def resolve(raw, old, kind):
    if kind == "delta":
        return app.delta.restore(old, app.agent.read(raw))
    return app.parse(raw, "html" if kind == "all" else kind)


def simulate(case, kind, n=10, position=None, budget=None):
    source = fixture(case, T, n, position)
    old, board, receipt, interest = source
    raw = body(source, kind)
    current = resolve(raw, old, kind)
    at = T * 1000 + 100
    counter = 0

    def checkout(sku):
        nonlocal counter
        counter += 1
        tick = at + counter * 2
        return {
            "quote": quote(case, board, receipt, sku, tick),
            "now": tick + 1,
            "consent": case != "cancel",
        }

    return app.trial(
        old,
        current,
        interest,
        budget if budget is not None else (n if kind == "all" else 1),
        at,
        checkout,
    )

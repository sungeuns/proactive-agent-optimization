"""FirstInbox application side of the synthetic Hermes recovery trial."""

import json
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_firstinbox as app

    from . import catch_renew_firstinbox_field_capture as host
else:
    import offerwatch_renew_firstinbox as app
    import run as host

need = host.need
T = 1900000000
CAP = 110000
CASES = {
    "same": 110000,
    "lower_price": 109000,
    "lower_fee": 105000,
    "withdrawn": None,
    "expired": None,
    "one_over": None,
    "sold_out": None,
    "cart_empty": None,
    "wrong_offer": None,
    "missing_quote": None,
    "stale_request": None,
    "expired_quote": None,
    "unpin": None,
    "different_thread": None,
    "unpin_during_review": None,
}


def pinned(index):
    """A marker locates the dedicated thread. A private card must still match."""
    rows = app.pages.content(index.encode())
    need(type(rows) is list)
    ids = set()
    present = False
    for r in rows:
        need(type(r) is dict and type(r["id"]) is str and r["id"] not in ids)
        ids.add(r["id"])
        if r["id"] == host.CLI:
            present = r["title"] == host.MARK and r["source"] == "cli"
    return present


def publish(path, second, price, stock=True):
    row = {
        "id": 10,
        "sku": "OW-01",
        "price": price,
        "name": "가방",
        "stock": stock,
        "start": T - 10,
        "stop": T + 80,
    }
    folder = path / str(second)
    app.pages.publish({"store": "trial", "asof": T + second, "public": [row]}, folder)
    return folder


def cart(job, tick, fee):
    return dict(
        **job,
        checked_ms=tick,
        quantity=1,
        stock=True,
        currency="KRW",
        fee=fee,
        total=job["price"] + fee,
    )


def reopen(folder, watch, db, prior, case, index, second_index, save=None):
    """Test only this fixture. Prices never come from a session title or transcript."""
    if not pinned(index):
        return {"decision": "no_pin"}
    now = (T + (80 if case == "expired" else 2)) * 1000
    jobs = app.sync(folder, watch, db, now)
    if not jobs:
        return {"decision": "no_job"}
    (job,) = jobs
    need(job["request"] != prior["request"])
    if case == "missing_quote":
        return {"decision": "no_quote"}
    fee = {"lower_fee": 0, "one_over": 5001}.get(case, 5000)
    quote = cart(job, now, fee)
    if case == "wrong_offer":
        quote["stop"] += 1
    if case == "cart_empty":
        quote["stock"] = False
    if case == "stale_request":
        quote["request"] = prior["request"]
    if case == "expired_quote":
        now += 30000
    try:
        fresh = app.review(folder, watch, db, quote, now)
    except ValueError:
        return {"decision": "rejected"}
    if fresh["action"] == "over":
        return {"decision": "over"}
    need(fresh["action"] == "replace" and fresh["request"] == job["request"])
    if fresh["card"] != prior["card"] or not pinned(second_index()):
        return {"decision": "changed"}
    need(now < fresh["until_ms"])
    if save is not None:
        save.write_text(json.dumps(receipt(fresh)))
    return {"decision": "display", "total": fresh["total"]}


def receipt(card):
    return {k: card[k] for k in ("store", "sku", "card", "request")}


def linked(op):
    """Inside the disposable mount. Never run on a user's profile."""
    path = Path("/tmp/owner")
    need(Path(__file__) == Path("/lab/link.py") and host.SCRIPT == Path("/lab/run.py"))
    db = path / "private.db"
    item = {"id": 10, "sku": "OW-01", "cap": CAP, "enabled": True}
    watch = {"store": "trial", "items": [item]}
    first = path / "first"
    pending = path / "pending"
    tick = (T + 1) * 1000
    now = tick + 1000
    if op == "before":
        path.mkdir()
        need(not app.sync(publish(path, 0, 118000), watch, db, T * 1000))
        old = publish(path, 1, 105000)
        (job,) = app.sync(old, watch, db, tick)
        prior = app.review(old, watch, db, cart(job, tick, 5000), tick)
        need(prior["action"] == "replace" and prior["total"] == CAP)
        first.write_text(json.dumps(receipt(prior)))
        return
    prior = json.loads(first.read_text())
    if op in ("after", "retry"):
        # Preserve the private card but require a fresh request on every retry.
        old = path / "1"
        (job,) = app.sync(old, watch, db, tick)
        updated = app.review(old, watch, db, cart(job, tick, 5000), tick)
        need(
            updated["card"] == prior["card"] and updated["request"] != prior["request"]
        )
        first.write_text(json.dumps(receipt(updated)))
        return

    def read():
        return host.sessions("pinned", "--json")

    if op == "resume":
        folder = publish(path, 2, 104000)
        return reopen(folder, watch, db, prior, "lower_price", read(), read, pending)
    need(op == "ack")
    folder = path / "2"
    try:
        app.shown(folder, watch, db, prior, now)
    except ValueError:
        pass
    else:
        raise ValueError("Obsolete receipt accepted")
    current = json.loads(pending.read_text())
    need(current["card"] == prior["card"] and current["request"] != prior["request"])
    ack = app.shown(folder, watch, db, current, now)
    need(ack["action"] == "recorded")
    return {
        "stale_rejected": True,
        "receipt": ack["action"],
        "reopen": reopen(folder, watch, db, prior, "same", read(), read),
    }

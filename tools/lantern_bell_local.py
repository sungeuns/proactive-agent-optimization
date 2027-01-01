"""Persistent, offline replay. No network, notification or checkout."""

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from . import lantern_bell as agent
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_bell as agent


def read(path):
    agent.check(path.is_file() and not path.is_symlink())
    with path.open("rb") as f:
        raw = f.read(24577)
    agent.check(0 < len(raw) <= 24576)
    return json.loads(raw.decode(), object_pairs_hook=agent.cart.unique)


def product_id(value):
    agent.check(type(value) is int and 0 < value < 2**63)
    return value


def join(path, shop, watches):
    """Publish a complete, shop-specific registration without replacing a file."""
    agent.check(
        agent.valid(shop) and type(watches) is dict and 1 <= len(watches) <= 100
    )
    ids, budgets = {}, {}
    for sku, entry in watches.items():
        agent.cart.fields(entry, "id budget")
        agent.check(agent.valid(sku) and agent.number(entry["budget"]))
        ids[sku] = product_id(entry["id"])
        budgets[sku] = entry["budget"]
    agent.check(len(set(ids.values())) == len(ids))

    # The core watch schema is intentionally unchanged. Keep budgets and the
    # local identity table in one SQLite file from the first visible instant.
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        draft = Path(folder) / "watch.sqlite"
        agent.initial(draft, shop, budgets)
        with closing(agent.connect(draft, shop)) as db, db:
            db.execute(
                "CREATE TABLE local_product (shop TEXT NOT NULL, sku TEXT PRIMARY KEY,"
                " product_id INTEGER NOT NULL UNIQUE CHECK(product_id > 0))"
            )
            db.executemany(
                "INSERT INTO local_product VALUES(?,?,?)",
                [(shop, sku, value) for sku, value in ids.items()],
            )
        os.link(draft, path)


@contextmanager
def bound(path, shop):
    """Refuse older budget-only databases or partially removed bindings."""
    with closing(agent.connect(path, shop)) as db, db:
        seq, raw = db.execute("SELECT seq,raw FROM source").fetchone()
        agent.check(agent.number(seq, 0))
        if seq:
            agent.check(type(raw) is bytes)
            agent.parse(raw, agent.etag(raw))
        else:
            agent.check(raw is None)
        ids = {}
        for name, sku, value in db.execute(
            "SELECT shop,sku,product_id FROM local_product"
        ):
            agent.check(name == shop and agent.valid(sku))
            ids[sku] = product_id(value)
        watched = dict(db.execute("SELECT sku,budget FROM watch"))
        agent.check(ids.keys() == watched.keys() and len(ids) <= 100)
        agent.check(all(agent.number(budget) for budget in watched.values()))
        yield db, ids, seq, raw


def apply(db, shop, seq, data):
    agent.cart.fields(data, "shop tag code raw")
    agent.check(data["shop"] == shop and type(data["raw"]) is str)
    agent.check(agent.number(seq) and seq > state(db, shop)["sequence"])
    return agent.advance(db, shop, seq, data["code"], data["tag"], data["raw"].encode())


def claim(path, shop, seq, sku, data):
    agent.cart.fields(data, "shop seq cart")
    agent.check(
        data["shop"] == shop and agent.number(data["seq"]) and data["seq"] == seq
    )
    receipt = data["cart"]
    agent.check(
        agent.valid(sku) and type(receipt) is dict and receipt.get("sku") == sku
    )
    with bound(path, shop) as (_, ids, current, _):
        agent.check(seq == current and ids.get(sku) == product_id(receipt.get("id")))
    # A binding cannot be reassigned. The core rechecks the live watch, price,
    # sequence and claim in one transaction, including after a concurrent withdrawal.
    return agent.confirm(path, shop, seq, sku, receipt)


def withdraw(path, shop, sku):
    agent.check(agent.valid(sku))
    with bound(path, shop) as (db, ids, _, _):
        agent.check(sku in ids)
        db.execute("DELETE FROM local_product WHERE sku=?", (sku,))
        db.execute("DELETE FROM watch WHERE sku=?", (sku,))


def state(path, shop):
    with bound(path, shop) as (_, ids, seq, raw):
        return {
            "sequence": seq,
            "watching": len(ids),
            "etag": agent.etag(raw) if raw else None,
        }


def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        epilog="Use a new database for each shop. Supply trusted, current files. "
        "A match claims one crossing locally and does not send an alert.",
    )
    p.add_argument("db", type=Path)
    p.add_argument("shop")
    actions = p.add_subparsers(dest="op", required=True)
    initial = actions.add_parser(
        "join", help="Register product IDs and budgets in a new database"
    )
    initial.add_argument(
        "watches",
        type=Path,
        help='JSON file such as {"LOC01":{"id":10,"budget":100000}}',
    )
    advance = actions.add_parser("read", help="Process one trusted response")
    advance.add_argument("seq", type=int)
    advance.add_argument(
        "response", type=Path, help="JSON containing shop, code, tag and raw"
    )
    confirm = actions.add_parser("confirm", help="Claim the verified cart once")
    confirm.add_argument("seq", type=int)
    confirm.add_argument("sku")
    confirm.add_argument(
        "receipt",
        type=Path,
        help="JSON containing shop, seq and a cart with its selected shipping rate",
    )
    actions.add_parser("withdraw").add_argument("sku")
    actions.add_parser("state")
    args = p.parse_args()
    errors = {
        "join": "Use a new database and a map of SKUs to distinct product IDs and budgets.",
        "read": "Check the shop, increasing sequence, ETag and response body.",
        "confirm": "Check the shop, current sequence, pending SKU, product ID and selected shipping rate.",
        "withdraw": "Check the shop and an active SKU. A withdrawn SKU cannot be removed twice.",
        "state": "Check that this shop was registered with product IDs and budgets.",
    }
    try:
        db, shop = args.db.absolute(), args.shop
        result = {}
        if args.op == "join":
            join(db, shop, read(args.watches))
        elif args.op == "read":
            result["check"] = apply(db, shop, args.seq, read(args.response))
        elif args.op == "confirm":
            result["matched_krw"] = claim(
                db, shop, args.seq, args.sku, read(args.receipt)
            )
        elif args.op == "withdraw":
            withdraw(db, shop, args.sku)
        print(json.dumps(result | state(db, shop)))
    except (OSError, sqlite3.Error, ValueError, RecursionError):
        p.error("Hold. " + errors[args.op])


if __name__ == "__main__":
    main()

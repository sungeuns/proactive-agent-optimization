"""Local price watcher. Its only inputs are the warm cart and later observed listings."""

import json
import sys
import time
from pathlib import Path

from pao.core import Agent
from pao.demo import offer

from .buyer import setup
from .reader import SKU, candidate, page, price_of

KEYS = "abcdefgh"


def emit(data):
    print(json.dumps(data), flush=True)


def enroll(folder, amount):
    if amount != 140000:
        raise ValueError("Wrong enrollment amount")
    for key in KEYS:
        dest = folder / key
        dest.mkdir()
        setup(dest, amount)


def resume(folder, read_prices=None):
    sessions = {}
    for key in KEYS:
        dest = folder / key
        sid = (dest / "id").read_text(encoding="ascii")
        agent = Agent(dest / "watch.db", lambda: int(time.time()))
        w = agent.watch(sid)
        if (
            w["state"] != "active"
            or w["sku"] != SKU
            or w["expires"] <= time.time() + 50
        ):
            raise ValueError("Missing active watch")
        sessions[key] = agent, sid
    emit({"ready": True})
    for version, line in enumerate(sys.stdin, start=2):
        docs = json.loads(line)
        if sorted(docs) != list(KEYS):
            raise ValueError("Incomplete group")
        prices = (
            read_prices(docs)
            if read_prices is not None
            else {k: page(docs[k], k in "bdfh") for k in KEYS}
        )
        wanted = [k for k in KEYS if k in sessions and candidate(prices[k])]
        emit({"prices": prices, "wanted": wanted})
        began = int(time.time())
        carts = json.loads(input())
        if sorted(carts) != wanted:
            raise ValueError("Cart set changed")
        receipts = {}
        for key, cart in carts.items():
            amount = price_of(cart)
            if not amount or int(time.time()) >= began + 3:
                continue
            agent, sid = sessions[key]
            snapshot = offer(version, total=amount, sku=SKU, until=began + 3)
            status = agent.decide(sid, snapshot, version, str(version))
            if status == "recorded":
                (row,) = agent.receipts()
                receipts[key] = {k: row[k] for k in ("total", "sku", "received")}
                del sessions[key]
        emit(receipts)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if len(sys.argv) == 3:
        enroll(folder, int(sys.argv[2]))
    else:
        resume(folder)

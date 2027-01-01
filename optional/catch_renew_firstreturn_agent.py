"""Independent child. Only talks to the current loopback fixture by its random path."""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from http.client import HTTPConnection
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import offerwatch_renew_firstreturn as app


def now():
    return time.time_ns() // 1000000


def emit(row):
    print(json.dumps(row, separators=(",", ":")), flush=True)


def serve(cfg):
    folder = Path(cfg["folder"])

    def db(arm):
        return folder / (arm + ".db")

    def connect(url):
        c = HTTPConnection("127.0.0.1", cfg["port"], timeout=15)
        c.request("GET", "/" + cfg["path"] + "/" + url)
        r = c.getresponse()
        app.need(r.status == 200)
        return c, r

    if cfg["op"] == "enroll":
        for k in cfg["order"]:
            app.setup(db(k), "demo", "OW-D", 1, cfg["price"], 110000)
        c, res = connect("live")
        app.need(res.readline() == b"ready\n")
        emit({"ready": now()})
        res.read()
        c.close()
        return
    if cfg["op"] == "stop":
        for k in cfg["order"]:
            app.stop(db(k))
        return

    def read(arm):
        trace = []

        def fetch(url):
            begin = now()
            c, r = connect(url)
            try:
                raw = r.read()
                trace.append([url, begin, now(), len(raw)])
            finally:
                c.close()
            if url in ("html", "markup"):
                return raw.decode()
            return app.read_json(raw.decode())

        previous = app.state(db(arm))
        if not previous[-1]:
            return {"arm": arm, "trace": [], "action": {"status": "off"}}
        if arm in ("history", "packed"):
            journal = []
            while len(journal) < 102:
                block = fetch(
                    "packed" if arm == "packed" else "page/" + str(len(journal))
                )
                app.need(
                    block["after"] == len(journal)
                    and block["through"] == 102
                    and block["changes"]
                )
                journal.extend(block["changes"])
            app.need(len(journal) == 102)
            prices = [price for sku, price in journal if sku == "OW-D"]
            app.need(len(prices) == 2)
            page = app.publish("demo", "OW-D", 2, prices)
        elif arm in ("steps", "markup"):
            record = fetch(arm)
            if arm == "markup":
                attr = re.fullmatch(
                    r'<section data-ow-return="([^"]+)">(.+)</section>', record
                )
                app.need(attr)
                page = app.read_json(unescape(attr[1]))
                app.need(price_from_html(attr[2]) == page["price"])
            else:
                page = record
        else:
            data = fetch(arm)
            if arm == "json":
                app.need(data["currency"] == "KRW")
                amount = data["price"]
            else:
                amount = price_from_html(data)
            page = {
                "store": "demo",
                "sku": "OW-D",
                "currency": "KRW",
                "first": 2,
                "last": 3,
                "price": amount,
                "higher": [],
            }
        q = None
        if app.candidate(previous, page) == "check":
            sale = fetch("cart/" + arm)
            q = {
                k: sale[k]
                for k in (
                    "amount",
                    "status",
                    "sku",
                    "store",
                    "last",
                    "units",
                    "currency",
                    "validUntil",
                )
            }
        result = app.settle(db(arm), page, q, now())
        return {"arm": arm, "trace": trace, "action": result, "decision": now()}

    with ThreadPoolExecutor(len(cfg["order"])) as pool:
        futures = [pool.submit(read, k) for k in cfg["order"]]
        from concurrent.futures import as_completed

        for future in as_completed(futures):
            emit(future.result())


def price_from_html(body):
    # Only the pinned WooCommerce simple-price markup is supported in this study.
    match = re.fullmatch(
        r'<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;</span>([1-9]\d{0,2}(?:,\d{3})*)</bdi></span>',
        body,
    )
    app.need(match)
    return int(match[1].replace(",", ""))


if __name__ == "__main__":
    serve(json.load(sys.stdin))

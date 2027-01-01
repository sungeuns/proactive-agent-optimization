"""Wall-clock sale windows in isolated guest WordPress. Only a local pipe leaves /lab."""

import json
import re
import socket
import sys
import tempfile
import time
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbadge as app

from . import catch_renew_firstbadge_auto_live as auto

need = app.need
runtime = auto.runtime
CAP = 110000
ARMS = ("HTML", "Offer", "Period", "Text", "Badge", "API", "Always")


def now():
    return time.time_ns() // 1_000_000


def wait(target):
    time.sleep(max(0, (target - now()) / 1000))


def prepare(folder):
    auto.prepare(folder)
    (folder / "sale.php").write_bytes(
        (auto.HERE / "catch_renew_firstbadge_sale.php").read_bytes()
    )
    p = folder / "manual.php"
    tag = "if ($op==='auto')"
    code = p.read_text()
    need(code.count(tag) == 1)
    p.write_text(
        code.replace(tag, "if ($op==='sale') require __DIR__.'/sale.php';\n" + tag)
    )


def inspect(html, row):
    products = [
        x
        for script in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL
        )
        for x in json.loads(script).get("@graph", [])
        if x.get("@type") == "Product" and x.get("sku") == "OW-D"
    ]
    [item] = products
    [offer] = item["offers"]
    keys = ("price", "priceCurrency", "availability", "validFrom", "validThrough")
    basic = {k: offer[k] for k in keys}
    [price] = re.findall(r"<ins[^>]*>.*?&#8361;</span>([\d,]+)</bdi>", html, re.DOTALL)
    value = int(price.replace(",", ""))
    labels = re.findall(r'<p class="ow-history"[^>]*>([^<>]*)</p>', html)
    if row:
        need(app.read(html, row["store"], "OW-D", value) == row)
        [label] = labels
    else:
        need(not labels)
        label = None
    return {
        "price": value,
        "offer": basic,
        "sentence": label,
        "markup": re.findall(r'<p class="ow-history"[^>]*>[^<>]*</p>', html),
        "api": row,
        "bytes": len(html.encode()),
        "hash": sha256(html.encode()).hexdigest(),
    }


def text_row(sentence):
    match = re.fullmatch(
        r"상품 OW-D · 공개 가격 (\d+)~(\d+)회 \(과거순\) ([0-9,원 →]+)", sentence
    )
    need(match)
    first, last, values = match.groups()
    row = app.record(
        "local",
        "OW-D",
        int(first),
        [int(v.removesuffix("원").replace(",", "")) for v in values.split(" → ")],
    )
    need(row["last"] == int(last) and app.label(row) == sentence)
    return row


def choose(before, after, markup):
    # Readers are limited to the fields of their arm. Deadlines and the final cart are shared.
    chosen = []
    if before["price"] > CAP >= after["price"]:
        chosen.append("HTML")
    x, y = before["offer"], after["offer"]
    if int(y["price"]) <= CAP and (
        int(x["price"]) > CAP or x["validFrom"] != y["validFrom"]
    ):
        chosen.append("Offer")
    if int(y["price"]) <= CAP and (
        int(x["price"]) > CAP
        or datetime.fromisoformat(x["validThrough"])
        <= datetime.fromisoformat(y["validFrom"])
    ):
        chosen.append("Period")
    if after["sentence"]:
        old, new = text_row(before["sentence"]), text_row(after["sentence"])
        if app.status(new, old["last"], CAP) == "check":
            chosen.append("Text")
    row = before["api"]
    if after["api"]:
        parsed = app.read(markup, row["store"], "OW-D", after["price"])
        if app.status(parsed, row["last"], CAP) == "check":
            chosen.append("Badge")
        if (
            after["api"]["store"] == row["store"]
            and app.status(after["api"], row["last"], CAP) == "check"
        ):
            chosen.append("API")
    if after["price"] <= CAP:
        chosen.append("Always")
    return chosen


def communicate(row):
    print(json.dumps(row, ensure_ascii=False), flush=True)
    need(sys.stdin.readline() == "ok\n")


def run(ask, zone, flip):
    def call(op, **kw):
        return ask("badge", op=op, **kw)

    def sale(action, **kw):
        return call("sale", action=action, **kw)

    reset = sale("reset")
    off = call("auto", action="edit", state="disable")
    on = call("auto", action="edit", state="enable")
    need(
        on["saved"]
        and not off["saved"]
        and on["price"] == off["price"] == reset["price"] == 105000
    )
    start = int(time.time()) - 1
    stop = start + 13
    about = {"zone": zone, "flip": flip, "start": start, "stop": stop}

    def change(value, stock=True):
        return sale("set", amount=value, start=start, stop=stop, stock=stock)

    def read():
        page = call("page")
        api = call("read")["api"]
        record = inspect(page["html"], api["extension"])
        need(
            record["price"]
            == api["price"]
            == page["price"]
            == int(record["offer"]["price"])
        )
        need(api["currency"] == record["offer"]["priceCurrency"] == "KRW")
        need(
            api["stock"]
            == (record["offer"]["availability"] == "https://schema.org/InStock")
        )
        need(
            datetime.fromisoformat(record["offer"]["validThrough"]).timestamp() == stop
        )
        return record, page["html"]

    initial = change(118000)
    before, _ = read()
    communicate(
        {
            "start": about,
            "first": before,
            "initial": initial,
            "reset": reset,
            "off": off,
            "on": on,
        }
    )
    order = ["again", "same", "fee"]
    if flip:
        order.reverse()
    for case in ["fresh", *order, "late", "stock"]:
        saves = []
        if case != "fresh":
            saves.append(change(104000 if case == "same" else 118000))
        saves.append(change(105000, case != "stock"))
        after, html = read()
        selected = choose(before, after, html)
        quote = sale("quote", fee=5001 if case == "fee" else 5000)
        row = {
            "name": case,
            "saves": saves,
            "after": after,
            "candidates": selected,
            "cart": quote,
        }
        if case == "late":
            delayed = row
        else:
            communicate(row)
        before = after
    call("auto", action="stock", yes=True)
    before, _ = read()
    communicate({"baseline": before, "at": now()})
    wait(stop * 1000 + 40)
    communicate(delayed)
    wait(stop * 1000 + 1030)
    communicate({"close": sale("close"), "regular": sale("quote", fee=0)})
    start = int(time.time()) - 1
    stop = start + 6
    for name in ("renew", "adjust"):
        if name == "adjust":
            start += 1
        saved = change(105000)
        after, html = read()
        communicate(
            {
                "name": name,
                "saves": [saved],
                "after": after,
                "candidates": choose(before, after, html),
                "cart": sale("quote", fee=5000),
            }
        )
        before = after
    wait(stop * 1000 + 1030)
    communicate({"close": sale("close"), "regular": sale("quote", fee=0)})


def capture():
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        root = dest / "wordpress/wp-content/plugins" / auto.NAME
        root.mkdir()
        (root / auto.PLUGIN.name).write_bytes(auto.PLUGIN.read_bytes())

    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            patch.object(runtime, "unpack", install),
        ):
            for i, zone in enumerate(("Asia/Seoul", "UTC")):
                with runtime.store(zone, bytecode=True) as ask:

                    def call(op, **kw):
                        return ask("badge", op=op, **kw)

                    seed = call("seed")
                    need(call("auto", action="activate")["active"])
                    communicate({"versions": ask("versions"), "seed": seed})
                    for flip in (bool(i), not i):
                        run(ask, zone, flip)


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    capture()

"""Fixed paths and decisions. Clock time and page contents come from the local trial."""

import gzip
import json
import random
import re
from hashlib import sha256

from tools import offerwatch_renew_firstgrid_read as reader

sell = reader.sell
need = sell.need
MODES = ("one", "html", "graph", "both", "reflow", "api")
CONTROL = ("fee", "stock", "off", "unchanged", "stale", "late")
ZONES = ("Asia/Seoul", "UTC")
CAP = 110000


def schedule(zone):
    cases = list(range(24))
    random.Random(358).shuffle(cases)
    positives = [("sale", i) for i in cases[ZONES.index(zone) :: 2]]
    controls = [(kind, 0 if i % 2 == 0 else 22) for i, kind in enumerate(CONTROL)]
    return [
        x
        for i, control in enumerate(controls)
        for x in (positives[i * 2], control, positives[i * 2 + 1])
    ]


def watches(rows, kind):
    return [
        {
            "id": r["id"],
            "sku": r["sku"],
            "cap": CAP,
            "prior": r["price"],
            "enabled": kind != "off",
        }
        for r in rows
    ]


def alternate(raw):
    def changed(m):
        title, info, price, dates = m.groups()
        return (
            "<article>\n"
            + title
            + dates
            + info
            + price.replace("<strong>", "<b>").replace("</strong>", "</b>")
            + "</article>"
        )

    return re.sub(
        r"<article>(<h2>.*?</h2>\n)(<p>.*?</p>\n)(<p>.*?</p>\n)(<p>.*?</p>)</article>",
        changed,
        raw,
    )


def snapshot(rows, api):
    plain = sell.render(rows, "plain")
    linked = sell.render(rows, "linked")
    need(
        re.sub(r'<script type="application/ld\+json">.*?</script>\n', "", linked)
        == plain
    )
    skin = alternate(plain)
    need(skin != plain)
    return {
        "one": sell.render(rows[:1], "plain"),
        "html": plain,
        "graph": linked,
        "both": linked,
        "reflow": skin,
        "api": api,
    }


def metadata(raw):
    blob = raw.encode()
    return {
        "length": len(blob),
        "gzip": len(gzip.compress(blob, compresslevel=9, mtime=0)),
        "sha256": sha256(blob).hexdigest(),
    }


def native(raw, base):
    items = json.loads(raw, object_pairs_hook=reader.unique)
    known = {p["id"]: p for p in base}
    need(len(items) == len(base))
    rows = []
    for x in items:
        r = known[x["id"]]
        need(type(x["id"]) is int and x["sku"] == r["sku"] and x["name"] == r["name"])
        p = x["prices"]
        need(
            p["currency_code"] == "KRW"
            and type(p["currency_minor_unit"]) is int
            and p["currency_minor_unit"] == 0
        )
        need(x["is_purchasable"] is True and type(x["is_in_stock"]) is bool)
        rows.append(
            r | {"price": reader.decimal(p["price"]), "stock": x["is_in_stock"]}
        )
    return sell.checked(rows)


def select(mode, raw, base, watch, tick):
    if mode == "api":
        rows = native(raw, base)
    else:
        rows = reader.read(raw, {"both": "both", "graph": "linked"}.get(mode, "plain"))
    expected = base[:1] if mode == "one" else base
    need([(x["id"], x["sku"]) for x in rows] == [(x["id"], x["sku"]) for x in expected])
    return reader.candidates(rows, watch, tick // 1000)


def approve(item, cart, at):
    result = cart["result"]
    need(
        item["id"] == cart["id"]
        and item["sku"] == cart["sku"]
        and cart["status"] == 201
    )
    need(all(type(result[k]) is int for k in ("items", "fee", "total")))
    need(
        result["items"] > 0
        and result["fee"] >= 0
        and result["total"] == result["items"] + result["fee"]
    )
    need(item["stock"] and item["start"] * 1000 <= cart["begin"] <= cart["end"] <= at)
    return (
        result["items"] == item["price"]
        and result["total"] <= CAP
        and at < item["stop"] * 1000
    )

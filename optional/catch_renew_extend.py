"""Cross-check public Woo product representations against 128 isolated cart trials."""

import base64
import gzip
import json
from collections import Counter

from . import catch_renew_headroom as h

ROOT, need, sha = h.ROOT, h.need, h.sha
OUT = h.FILE.with_name("catch-renew-extend.json")
PIN = "f5b1c5f67265a17afaba952b9888c58bd0e50949f96dc2ec6998eaff9a019f4e"
KEYS = h.w.KEYS
NAMES = ("base", "extra", "brief", "extra_brief", "one", "separate")
FREE = (65535, 0, 32768, 1, 21845, 43690, 384, 65535)
PATH = "/wp-json/wc/store/v1/products"
FIELDS = "sku,prices.price,prices.currency_code,on_sale,is_in_stock,is_purchasable,is_on_backorder,add_to_cart.maximum"
EXT = "extensions.ow_lab.can_add_one"


def sources():
    names = [
        "optional/catch_renew_extend.php",
        "optional/catch_renew_extend_live.py",
        "optional/catch_renew_extend_run.sh",
        "optional/woo/turns_batch.php",
        "optional/woo/quote_http.py",
        "optional/woo/fixture.php",
        "research/catch-renew-extend-plan.ko.md",
    ]
    return {**h.sources(), **{n: sha((ROOT / n).read_bytes()) for n in names}}


def url(name, item):
    suffix = "/" + str(item) + "?" if item else "?per_page=16&sku=" + ",".join(KEYS)
    if name in ("base", "extra"):
        return PATH + suffix
    cols = {"brief": FIELDS, "one": "sku," + EXT}.get(name, FIELDS + "," + EXT)
    return PATH + suffix + ("" if item else "&") + "_fields=" + cols


def unpack(r, name, item, after, stamp):
    path, start, end, request, response, body, sql, modified, cache = r
    need(path == url(name, item) and request == len(path) + 156 and 0 < response < 4096)
    need(after <= start <= end and sql[0] == 1 and sql[1] < sql[2] and sql[3] > 0)
    need(sql[4:] == [0, 0, 0, [200], [0, 0]])
    need(cache is None and modified == (None if item else stamp))
    data = base64.b64decode(body, validate=True)
    raw = gzip.decompress(data)
    parsed = json.loads(raw)
    need(type(parsed) is (dict if item else list))
    counts = Counter(
        requests=1,
        wire=request + response + len(data),
        gzip=len(data),
        raw=len(raw),
        sql=sql[2],
        cpu_us=sql[3],
        dispatch_sql=sql[2] - sql[1],
    )
    return end, [parsed] if item else parsed, counts


def check_table(table, mask, ids):
    for k in KEYS:
        i = KEYS.index(k)
        row = table["base"][k]
        need(row["id"] == ids[k] and row["sku"] == k and row["extensions"] == {})
        need(
            row["prices"]["currency_code"] == "KRW"
            and row["prices"]["price"] == str(95000 - 100 * i)
        )
        need(
            row["is_in_stock"] is True
            and row["is_purchasable"] is True
            and row["is_on_backorder"] is False
        )
        need(
            row["low_stock_remaining"] == 1
            and row["add_to_cart"]["maximum"] == 1
            and row["on_sale"] is True
        )
        prop = {"ow_lab": {"can_add_one": bool(mask & (1 << i))}}
        extra = {**row, "extensions": prop}
        brief = {
            n: row[n]
            for n in [
                "sku",
                "prices",
                "on_sale",
                "is_in_stock",
                "is_purchasable",
                "is_on_backorder",
                "add_to_cart",
            ]
        }
        need(len(brief["prices"]) == 11 and len(brief["add_to_cart"]) == 7)
        need(table["extra"][k] == extra and table["brief"][k] == brief)
        expected = {**brief, "extensions": prop}
        need(table["extra_brief"][k] == expected)
        need(table["separate"][k] == {**expected, "_links": row["_links"]})
        need(table["one"][k] == {"sku": k, "extensions": prop})
        for name in ("extra", "extra_brief", "separate", "one"):
            need(
                table[name][k]["extensions"]["ow_lab"]["can_add_one"]
                is bool(mask & (1 << i))
            )


def audit(record):
    need(record["sources"] == sources())
    data = record["main"]
    ids = data["ids"]
    need(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    need(data["seed"][2:] == [h.ZERO, []] and data["after"] == 0)
    need(set(ids) == set(KEYS) and len(set(ids.values())) == 16)
    stamp = data["cases"][0]["measure"]["base"][0][-2]
    need(type(stamp) is str and stamp.endswith(" GMT"))
    totals = {k: Counter() for k in NAMES}
    result = Counter()
    first = None
    previous = None
    current = data["active"][1]
    cutoff = data["active"][2][0][4]
    for i, (x, y) in enumerate(zip(data["normal"][2], data["active"][2], strict=True)):
        need(
            x[:3] == [KEYS[i], 120000, False]
            and y[:3] == [KEYS[i], 95000 - i * 100, True]
            and y[4] == cutoff
        )
    for j, (c, mask) in enumerate(zip(data["cases"], FREE, strict=True)):
        need(c["free"] == mask)
        free = {k for i, k in enumerate(KEYS) if mask & (1 << i)}
        start, end, counts, items = c["hold"]
        need(current <= start <= end and counts == h.orders(free) and items == [])
        current = end
        table = {}
        need(tuple(c["measure"]) == NAMES[j % 6 :] + NAMES[: j % 6])
        for name, measure in c["measure"].items():
            rows = []
            for k, r in zip(
                KEYS if name == "separate" else [None], measure, strict=True
            ):
                current, values, info = unpack(r, name, ids.get(k), current, stamp)
                if k:
                    need(values[0]["sku"] == k)
                rows += values
                totals[name] += info
            mapped = {r["sku"]: r for r in rows}
            need(set(mapped) == set(KEYS) and len(rows) == 16)
            table[name] = mapped
        check_table(table, mask, ids)
        if first is None:
            first = table["base"]
        need(first == table["base"])
        if previous is not None:
            wrong = (previous ^ mask).bit_count()
            result["stale"] += wrong
            result["stale_yes"] += (previous & ~mask).bit_count()
            result["stale_no"] += (mask & ~previous).bit_count()
        previous = mask
        for k, g in zip(KEYS, c["guest"], strict=True):
            ok = g[5][-1] == 201
            need(table["one"][k]["extensions"]["ow_lab"]["can_add_one"] is ok)
            need(g[0] == k and current <= g[1] <= g[2] < cutoff)
            need(len(g[6]) == 4 and all(n > 0 for n in g[6]))
            price = 95000 - 100 * KEYS.index(k)
            expected = (
                [200, [price, 4000, price + 4000], [200, 200, 201]]
                if ok
                else [502, [], [200, 200, 400]]
            )
            need(g[3:6] == expected)
            current = g[2]
            result["ok" if ok else "denied"] += 1
        need(
            current <= c["reset"][0] <= c["reset"][1] < cutoff
            and c["reset"][2:] == [h.ZERO, []]
        )
        current = c["reset"][1]
    need(
        sum(v["requests"] for v in totals.values()) + 128 + 3 == data["requests"] == 299
    )
    return {"metrics": totals, "outcomes": result}


def verify():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    record = json.loads(raw)
    replay = audit(record)
    need(replay == record["summary"])
    return replay


if __name__ == "__main__":
    print(verify())

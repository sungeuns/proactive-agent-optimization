"""Check first-visit capabilities on isolated WooCommerce sites. No remote origin."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

from tools import signpost_plugin
from tools.sale_times import require, unique

from .fold import digest, observer
from .woo import prices, runtime

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/signpost.json"
PLAN = ROOT / "research/signpost-plan.ko.md"
ORIGIN = "http://offerwatch.invalid"
WATCHED = 100
OTHERS = [100, 101, 149, 200, 239]


class Head(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.head = False
        self.hints = []
        self.sizes = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, pairs):
        if tag in ("head", "body"):
            self.head = tag == "head"
        if tag == "link" and self.head and "data-offerwatch" in dict(pairs):
            require(len(dict(pairs)) == len(pairs))
            self.hints.append(dict(pairs))
            self.sizes.append(len(self.get_starttag_text().encode()))

    def handle_endtag(self, tag):
        if tag == "head":
            self.head = False


def native(sp, ids, rows, base):
    profile = sp("profile")["ucp"]
    service = profile["services"]["dev.ucp.shopping"][0]
    require(service["endpoint"] == base + "wc/ucp/v1")
    require(profile["version"] == "2026-04-08" and service["transport"] == "rest")
    require("dev.ucp.shopping.catalog.lookup" in profile["capabilities"])
    require("offerwatch" not in json.dumps(profile).replace(ORIGIN, ""))
    keys = list(map(str, ids))
    result = {}
    seen = {}
    for name, query in (
        ("sku", ["OW-0"]),
        ("single", keys[:1]),
        ("over", keys[:51]),
        ("duplicate", keys[:50] + keys[:1]),
        ("first", keys[:50]),
        ("second", keys[50:100]),
        ("outside", keys[100:101]),
    ):
        reply = sp("lookup", ids=query)
        data = reply["data"]
        products = data.get("products", [])
        codes = [r["code"] for r in data.get("messages", [])]
        require(reply["status"] == (400 if name == "over" else 200), name)
        if name in ("sku", "over"):
            require(
                not products
                and codes == ["not_found" if name == "sku" else "request_too_large"]
            )
        else:
            require(
                len(products) == len(set(query))
                and {p["id"] for p in products} == set(query),
                name,
            )
        result[name] = [reply["status"], len(products), reply["bytes"], codes]
        if name in ("first", "second"):
            for p in products:
                (v,) = p["variants"]
                require(v["id"] == p["id"] and v["price"]["currency"] == "KRW")
                seen[int(p["id"])] = [
                    v["sku"],
                    v["price"]["amount"],
                    int(v["availability"]["available"]),
                ]
    require(len(seen) == WATCHED)
    for key, sku, unit, flag in rows:
        require(seen[key][:2] == [sku, unit])
    result["availability_difference"] = [
        i for i, row in enumerate(rows) if row[3] != seen[row[0]][2]
    ]
    return result


def expected(products, ids):
    return [
        [ids[i], f"OW-{i}", unit, int(stock == "instock")]
        for i, (unit, _, stock) in enumerate(products[:WATCHED])
    ]


def candidate(row):
    key, sku, unit, flag = row
    return {"id": key, "sku": sku, "unit": unit, "quote": "separate"} if flag else None


def run(pretty):
    products = prices.panel(60)[0][:: -1 if pretty else 1]
    base = ORIGIN + ("/wp-json/" if pretty else "/index.php?rest_route=/")
    with (
        runtime.store(signpost=True, bytecode=True) as ask,
        observer(signpost=True) as (browser, send, get),
    ):

        def sp(op, **kw):
            return ask("signpost", op=op, **kw)

        versions = ask("versions") | {"browser": browser}
        require(sp("profile") == {"absent": True})
        require(ask("batch", seed=products) == {"seeded": 240})
        ids = ask("watch", op="ids")
        require(prices.price(ask, "activate")["activated"])
        require(sp("enable", pretty=pretty)["enabled"])
        prices.closed(sp("doc"))
        watches = [
            {"origin": ORIGIN, "id": key, "sku": f"OW-{i}"} for i, key in enumerate(ids)
        ]

        def parse(page, index, coverage=None, reuse=False):
            head = Head(page["html"])
            require(len(head.hints) == int(coverage is not None))
            send(
                {
                    "html": page["html"],
                    "watch": watches[index],
                    "doc": doc,
                    "snapshot": snapshot,
                    "watches": watches if reuse else [],
                }
            )
            check = get()
            require(
                check["hints"] == head.hints and check["coverage"] == coverage,
                f"Discovery {index}",
            )
            require(
                check["verified"] is bool(coverage)
                and check["expired"]
                and check["conflict"]
            )
            target = candidate(rows[index]) if coverage and index < WATCHED else None
            require(check["selected"] == target, f"Candidate {index}")
            if reuse:
                require(check["reused"] == [candidate(r) for r in rows] + [None] * 140)
            return head.sizes, [check.get(k) for k in ("title", "h1", "price")]

        doc = snapshot = None
        first = sp("page", index=0)
        _, title = parse(first, 0)
        require(all(title), str(title))
        token = prices.publish(ask, [f"OW-{i}" for i in range(WATCHED)])
        description = sp("doc")
        require(description["status"] == 200 and "no-store" in description["cache"])
        doc = description["data"]
        require(doc["endpoint"] == base + "offerwatch/v1/prices")
        for key in ["login", "cookie", "filter"]:
            prices.closed(sp("doc", **{key: True}))
        rows = expected(products, ids)
        contrast = native(sp, ids, rows, base)

        def read():
            response = prices.price(ask, "read")
            require(response["status"] == 200 and response["data"]["items"] == rows)
            require(response["batches"] == 1 and "no-store" in response["cache"])
            require(
                response["data"]["until"]
                == response["data"]["observed"] + 30
                <= doc["until"]
            )
            return response

        sizes = {"item": [], "store": []}

        def visit(index, broad=False):
            return sp("page", index=index, broad=broad)

        # Compare each watch with a fresh snapshot at parse time. Count retrievals
        # separately; this loop is an equivalence test, not a network benchmark.
        with ThreadPoolExecutor(max_workers=3) as pool:
            for index, page in enumerate(pool.map(visit, range(WATCHED))):
                response = read()
                snapshot = response["data"]
                lengths, visible = parse(page, index, "item", reuse=index == 0)
                sizes["item"] += lengths
                if index == 0:
                    require(title == visible)
                    selected = page
            for index in OTHERS:
                _, plain = parse(visit(index), index)
                page = visit(index, True)
                snapshot = read()["data"]
                lengths, other = parse(page, index, "store", reuse=index == 100)
                sizes["store"] += lengths
                require(plain == other)
        parse(sp("page", index=0, cookie=True), 0)
        spoof = first.copy()
        tag = selected["html"].split('data-offerwatch="v1"')[0].rsplit("<link", 1)[1]
        spoof["html"] = first["html"].replace(
            "</body>",
            "<link"
            + tag
            + 'data-offerwatch="v1"'
            + selected["html"].split('data-offerwatch="v1"')[1].split(">", 1)[0]
            + "></body>",
        )
        require(spoof["html"].count("data-offerwatch") == 1)
        parse(spoof, 0)
        original = rows
        require(prices.price(ask, "mutate")["changed"] == WATCHED)
        rows = [
            [key, sku, [79000, 90000, unit, unit][i % 4], int(i % 4 < 2)]
            for i, (key, sku, unit, flag) in enumerate(rows)
        ]
        snapshot = read()["data"]
        parse(selected, 0, "item", reuse=True)
        prices.price(ask, "visibility", mode="hidden")
        prices.closed(prices.price(ask, "read"))
        parse(visit(0, True), 0)
        prices.price(ask, "visibility", mode="visible")
        prices.stop(ask, token)
        prices.closed(sp("doc"))
        prices.closed(prices.price(ask, "read"))
        parse(visit(0), 0)
        parse(visit(100, True), 100)
        require(ask("orders")["count"] == 0)
        return {
            "versions": versions,
            "theme": first["theme"],
            "pretty": pretty,
            "sizes": sizes,
            "doc_bytes": description["bytes"],
            "snapshot_bytes": response["bytes"],
            "rows": original,
            "changed": rows,
            "native": contrast,
            "orders": 0,
        }


PIN = "36db3fee624af719bad396546fa138c5bf55d357ed613bbe3dd2d3e1cce8780c"


def sources():
    return {
        str(path.relative_to(ROOT)): digest(path)
        for path in (
            PLAN,
            Path(__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".cjs"),
            ROOT / "tools/signpost.cjs",
            ROOT / "optional/woo/batch.php",
            ROOT / "optional/woo/prices.php",
            *(
                ROOT / "woocommerce" / name
                for name in signpost_plugin.FILES + signpost_plugin.pack.PRICE_FILES
            ),
        )
    }


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    for pretty, shop in zip((False, True), data["shops"]):
        require(shop["pretty"] is pretty and shop["orders"] == 0)
        require(
            shop["versions"]["wordpress"] == "7.2"
            and shop["versions"]["woocommerce"] == "11.4.1"
        )
        require(shop["theme"] == "ipsum" and shop["snapshot_bytes"] == 2208)
        require(shop["doc_bytes"] == (243 if pretty else 257))
        products = prices.panel(60)[0][:: -1 if pretty else 1]
        rows = expected(products, list(range(10, 250)))
        require(shop["rows"] == rows)
        require(len(shop["changed"]) == 100)
        for i, (id_, sku, unit, _) in enumerate(rows):
            require(
                shop["changed"][i]
                == [id_, sku, (79000, 90000, unit, unit)[i % 4], int(i % 4 < 2)]
            )
        size = 279 if pretty else 307
        require(
            shop["sizes"]["item"]
            == [size + int(i >= 10) + int(i >= 90) for i in range(100)]
        )
        require(shop["sizes"]["store"] == [size - 28] * len(OTHERS))
        native = shop["native"]
        require(
            native["availability_difference"]
            == [i for i, r in enumerate(products[:100]) if r[2] == "onbackorder"]
        )
        require(native["first"] == native["duplicate"])
        for case, n in {
            "single": 1,
            "first": 50,
            "second": 50,
            "duplicate": 50,
            "sku": 0,
            "over": 0,
            "outside": 1,
        }.items():
            status, count, num, codes = native[case]
            require(
                status == (400 if case == "over" else 200) and n == count and num > 0
            )
            require(
                codes
                == {"sku": ["not_found"], "over": ["request_too_large"]}.get(case, [])
            )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def totals(data):
    rows = [(a, b) for s in data["shops"] for a, b in zip(s["rows"], s["changed"])]
    return {
        "items": len(rows),
        "immediate": sum(a[3] for a, b in rows),
        "pending": sum(
            len(s["native"]["availability_difference"]) for s in data["shops"]
        ),
        "unit_changes": sum(a[2] != b[2] for a, b in rows),
        "flag_changes": sum(a[3] != b[3] for a, b in rows),
    }


def execute(study):
    parser = argparse.ArgumentParser(description=study.__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {
            "sources": study.sources(),
            "shops": [study.run(i) for i in (False, True)],
        }
        study.check(data)
        if not study.OUT.exists():
            with study.OUT.open("x") as output:
                json.dump(data, output, separators=(",", ":"))
            print(digest(study.OUT))
    else:
        data = study.load()
    print(study.totals(data))


if __name__ == "__main__":
    import sys

    execute(sys.modules[__name__])

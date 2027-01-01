"""Re-open WooCommerce manager edits from fresh guest requests and feed validators."""

import argparse
import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from tools import sale_card as card

from .woo.native_feed import ATOM, digest
from .woo.runtime import ROOT, store

REPORT = ROOT / "results/store-return.json"
SKUS = {
    "P-" + name.upper(): name for name in ("plain", "micro", "jsonld", "labels", "both")
}
ROLES = ("manager", "admin")
STAGES = ("initial", "price", "end", "repair", "deadline", "raise", "joint")
START = "2026-01-01T07:08:09Z"
BEFORE = "2030-08-31T12:53:09Z"
AFTER = "2030-08-31T13:25:39Z"
BUDGET = 98000
ROUTES = (
    "saved",
    "page",
    "excerpt",
    "product_text",
    "api",
    "rss2",
    "rss2_summary",
    "atom",
    "atom_summary",
)


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def terms(sku, step):
    return {
        "sku": sku,
        "identifier": "lamp-dec",
        "price": {"initial": "100000", "raise": "101000", "joint": "96000"}.get(
            step, "97000"
        ),
        "priceCurrency": "KRW",
        "validFrom": START,
        "validThrough": {
            "deadline": "2030-08-31T13:44:39Z",
            "raise": "2030-08-31T13:44:39Z",
            "joint": "2030-08-31T13:55:39Z",
        }.get(step, AFTER if step in ("end", "repair") else BEFORE),
    }


def markup(sku, step):
    return card.render(terms(sku, step), SKUS[sku])


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def feed(ask, kind, previous, required=SKUS):
    def fetch(**options):
        return ask("native_feed", op="read", scope="head", kind=kind, **options)

    current = fetch()
    atom = kind == "atom"
    root = ET.fromstring(current["body"])
    entries = root.findall(ATOM + "entry" if atom else "channel/item")
    items = {}
    for node, pid in zip(entries, current["ids"], strict=True):
        sku = node.findtext(ATOM + "title" if atom else "title").removeprefix(
            "Example "
        )
        if sku in required:
            check(sku not in items, "Duplicate feed target")
            body = node.findtext(
                ATOM + "content"
                if atom
                else "{http://purl.org/rss/1.0/modules/content/}encoded"
            )
            text = node.findtext(ATOM + "summary" if atom else "description")
            items[sku] = (pid, body, text)
    check(set(items) == set(required), "Missing feed product")
    result = {
        "etag": current["headers"]["ETag"],
        "last_modified": current["headers"]["Last-Modified"],
        "body": digest(current["body"]),
        "status": None,
    }
    if previous:
        valid = fetch(etag=previous["etag"])
        result["status"] = valid["status"]
        check(
            valid["status"] == 304
            or (valid["status"] == 200 and valid["body"] == current["body"]),
            "Different fresh feed",
        )
    result["same_etag_status"] = fetch(etag=result["etag"])["status"]
    return result, items


def page(raw, sku):
    html = raw["html"]
    (excerpt,) = re.findall(
        r'<p class="wp-block-post-excerpt__excerpt">(.*?)</p>', html, re.DOTALL
    )
    (long,) = re.findall(
        r"<h2[^>]*>\s*Description\s*</h2>\s*(.*?)\s*</div>", html, re.DOTALL
    )
    check(sku in long and len(long) < 3000, "Unexpected product template")
    # Related-product cards below the main summary also contain real sale prices.
    (price,) = re.findall(
        r'<ins[^>]*>\s*<span class="woocommerce-Price-amount amount"><bdi>([0-9,]+)<',
        html.split('<p class="wp-block-post-excerpt__excerpt">', 1)[0],
    )
    graphs = [
        json.loads(js)
        for js in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL
        )
    ]
    (product,) = [
        rec
        for graph in graphs
        for rec in graph.get("@graph", [])
        if rec.get("@type") == "Product" and rec.get("sku") == sku
    ]
    (offer,) = product["offers"]
    check(
        product["url"] == raw["url"] and offer["priceCurrency"] == "KRW",
        "Wrong product",
    )
    return {
        "template": raw["template"],
        "headers": raw["headers"],
        "visible_price": int(price.replace(",", "")),
        "offer_price": int(offer["price"]),
        "offer_times": [offer["validFrom"], offer["validThrough"]],
    }, {"page": long, "excerpt": excerpt, "product_text": product["description"]}


def read_product(ask, sku, pid):
    raw = ask("store_return", op="page", sku=sku)
    meta, bodies = page(raw, sku)
    api = ask("store_return", op="read", sku=sku)
    q = ask("rest", id=pid)
    check(
        api["status"] == 200
        and api["id"] == pid
        and api["currency"] == "KRW"
        and api["sale"] is True,
        "Bad API response",
    )
    check(
        q["status"] == "ready"
        and q["sku"] == sku
        and q["count"] == 1
        and q["currency"] == "KRW"
        and q["shipping"] == q["discount"] == q["tax"] == 0
        and not q["coupon_applied"],
        "Bad guest basket",
    )
    bodies.update({"api": api["api"], "saved": api["saved"]})
    return meta | {
        "id": pid,
        "cart": q["total"],
        "api_price": int(api["price"]),
        **({"sample": api["sample"]} if sku == "P-BOTH" else {}),
        "times": [utc(api["from"]), utc(api["end"])],
    }, bodies


def trial(ask, editor, pool, pieces):
    ids = ask(
        "seed",
        items=[{"sku": sku, "price": 150000} for sku in (*SKUS, "UTC")],
        threshold=90000,
    )["ids"]
    setup = ask("store_return", op="setup")
    check(setup["control"]["status"] == 403, "Expected contributor denial")
    records = {}
    previous = {}
    for step in STAGES:
        logged = ask(
            "store_return",
            op="edit",
            editor=editor,
            stage=step,
            cards={s: markup(s, step) for s in SKUS},
        )
        check(
            all(
                p["status"] == 200 and p["can_edit"]
                for p in logged["products"].values()
            ),
            "Product update rejected",
        )
        feeds = {
            k: pool.submit(feed, ask, k, previous.get(k)) for k in ("rss2", "atom")
        }
        jobs = {s: pool.submit(read_product, ask, s, ids[s]) for s in SKUS}
        computed = {k: job.result() for k, job in feeds.items()}
        previous = {k: v[0] for k, v in computed.items()}
        rows = {}
        for sku, job in jobs.items():
            row, bodies = job.result()
            for kind, (_, items) in computed.items():
                pid, content, summary = items[sku]
                check(pid == ids[sku], "Feed item substitution")
                bodies[kind] = content
                bodies[kind + "_summary"] = summary
            keys = {}
            for channel, fragment in bodies.items():
                check(
                    isinstance(fragment, str) and sku in fragment, "Unidentified body"
                )
                key = digest(fragment)[:16]
                check(pieces.setdefault(key, fragment) == fragment, "Content collision")
                keys[channel] = key
            rows[sku] = row | {"fields": keys}
        records[step] = {"editor": logged, "feeds": previous, "products": rows}
        print(editor, step, previous, flush=True)
    return {
        "setup": setup,
        "records": records,
        "versions": ask("versions"),
        "orders": ask("orders")["count"],
    }


def measure():
    pieces, shops = {}, {}
    for role in ROLES:
        with (
            store(zone="Asia/Seoul", bytecode=True) as ask,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            shops[role] = trial(ask, role, pool, pieces)
    return {"fragments": pieces, "stores": shops}


def assess(raw, sku, step):
    """Compare the isolated card against the current actual offer, not just old source."""
    source = markup(
        sku,
        "initial"
        if step in ("initial", "price", "end")
        else "joint"
        if step == "joint"
        else "repair",
    )
    try:
        report = card.compare(markup(sku, step), raw)
        html = report["markup"] == "html"
        decoded = card.inspect_card(raw) if html else card.from_text(raw)
        paths = []
        if html:
            for mode in ("micro", "labels", "jsonld"):
                try:
                    if card.inspect_card(raw, mode) == decoded:
                        paths.append(mode)
                except ValueError:
                    pass
        return {
            "value": decoded["price"],
            "changed": report["changed"],
            "readers": paths,
            "original": card.compare(source, raw)["match"],
            "literal": source == raw,
        }
    except ValueError:
        return None


def summarize(report):
    from collections import Counter

    shops = report["stores"]
    pieces = report["fragments"]
    check(
        set(shops) == set(ROLES)
        and all(digest(text)[:16] == k for k, text in pieces.items()),
        "Invalid captured material",
    )
    totals = {}
    for name, shop in shops.items():
        check(
            not shop["orders"] and set(shop["records"]) == set(STAGES),
            "Incomplete or unexpected order",
        )
        check(shop["setup"]["control"]["status"] == 403, "Contributor control")
        previous = None
        stats = {route: Counter() for route in ROUTES}
        for step in STAGES:
            record = shop["records"][step]
            who = record["editor"]["identity"]
            check(
                who["roles"]
                == (["shop_manager"] if name == "manager" else ["administrator"])
                and who["unfiltered"] == (name == "admin")
                and who["filter"] == (name == "manager"),
                "Unexpected capability",
            )
            check(set(record["products"]) == set(SKUS), "Missing SKU")
            if previous:
                for kind, data in record["feeds"].items():
                    check(
                        data["status"]
                        == (304 if data["etag"] == previous[kind]["etag"] else 200),
                        "Conditional mismatch",
                    )
            previous = record["feeds"]
            for sku, row in record["products"].items():
                seller = terms(sku, step)
                saved = record["editor"]["products"][sku]
                check(
                    saved["status"] == 200
                    and saved["sale"] == seller["price"]
                    and saved["end_gmt"] + "Z" == seller["validThrough"],
                    "Wrong merchant update",
                )
                check(
                    row["cart"]
                    == row["api_price"]
                    == row["offer_price"]
                    == row["visible_price"]
                    == int(seller["price"]),
                    "Guest price mismatch",
                )
                check(
                    row["times"]
                    == [START, seller["validThrough"]]
                    == [
                        utc(datetime.fromisoformat(t).timestamp())
                        for t in row["offer_times"]
                    ],
                    "Guest time mismatch",
                )
                check(set(row["fields"]) == set(ROUTES), "Missing surface")
                for route, key in row["fields"].items():
                    counts = stats[route]
                    read = assess(pieces[key], sku, step)
                    counts["cases"] += 1
                    if read is None:
                        counts["unreadable"] += 1
                        continue
                    counts["same_as_authored"] += read["original"]
                    counts["matches_current"] += not read["changed"]
                    counts["literal"] += read["literal"]
                    counts["budget_miss"] += int(read["value"]) > BUDGET >= row["cart"]
                    counts["budget_false"] += int(read["value"]) <= BUDGET < row["cart"]
                    counts.update(read["readers"])
        totals[name] = {k: dict(v) for k, v in stats.items()}
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = measure() if args.measure else json.loads(REPORT.read_bytes())
    totals = summarize(data)
    if args.measure:
        data["summary"] = totals
        for step in ("end", "deadline", "raise", "joint"):
            sample = data["stores"]["manager"]["records"][step]["products"]["P-BOTH"][
                "sample"
            ]
            REPORT.with_name(f"store-return-{step}.json").write_text(
                json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
            )
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    else:
        check(totals == data["summary"], "Changed records")
    print(json.dumps(totals, ensure_ascii=False))


if __name__ == "__main__":
    main()

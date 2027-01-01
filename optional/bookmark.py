"""Match saved WooCommerce pages to fresh Store API responses. Disposable store only."""

import argparse
import hashlib
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold
from . import url_woo as u
from .woo import runtime
from .woo.probe import guest

HOST = "https://offerwatch.invalid"
THEMES = ["ipsum", "twentytwentyfive", "twentytwentyfour", "twentytwentythree"]


@contextmanager
def shop(*, allowance=False):
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    role = "if ($role==='url_woo') {require __DIR__.'/../url_woo.php'; require __DIR__.'/../bookmark.php'; ow_reply(uw_run($input));}\n"
    for marker, body in [
        ("if ($role==='store_return')", role),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            "$_SERVER['HTTPS']='on';$_SERVER['SERVER_PORT']='443';\n" + u.ENTRY,
        ),
    ]:
        u.check(source.count(marker) == 1, "wrong bootstrap")
        source = source.replace(marker, body + marker)
    if allowance:
        from .allowance import BOOT

        start = "require ABSPATH.'wp-settings.php';"
        u.check(source.count(start) == 1, "unexpected bootstrap")
        source = source.replace(start, BOOT + start)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(bytecode=True, allowance=allowance) as ask:
            yield ask, lambda op, **kw: ask("url_woo", op=op, **kw)


def uri(url):
    u.check(url.startswith(HOST + "/"), "unexpected host")
    return url.removeprefix(HOST)


OUT = runtime.ROOT / "results/measured/bookmark.json"
PLAN = runtime.ROOT / "research/bookmark-plan.ko.md"


def measure():
    with (
        shop() as (ask, req),
        fold.observer(bookmark=True) as (browser, send, get),
        ThreadPoolExecutor(max_workers=4) as pool,
    ):

        def page(url):
            r = req("page", uri=uri(url))
            return r

        def extract(data, url, *, price=False):
            html = data.get("html", "")
            send({"html": html, "url": url, "price": price})
            reply = get()
            return {
                "status": data["status"],
                "bytes": len(html.encode()),
                "id": data.get("id"),
                "product": data.get("product"),
                **reply,
            }

        def refresh(items):
            send({"items": items})
            url = get()
            r = req("rest", uri=uri(url))
            send(
                {
                    "items": items,
                    "reply": {"status": r["status"], "url": url, "rows": r["rows"]},
                }
            )
            report = get()
            u.check(r["status"] == 200 and len(report) == len(items), "missing review")
            return {"request": url, "bytes": r["bytes"], "review": report}

        ids = req("seed", seeds=u.seeds(100))
        ask("seed", items=[], before_coupon=True)
        data = {
            "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "browser": browser,
            "versions": ask("versions"),
            "matrix": [],
        }
        for style in ["plain", "normal", "category"]:
            if style != "plain":
                req("style", style=style)
            for theme in THEMES:
                req("theme", theme=theme)
                idx = req("index", ids={k: ids[k] for k in u.SEEDS})
                u.check(idx["theme"] == theme, "theme mismatch")
                ordinary = extract(page(idx["page"]), idx["page"])
                truth = idx["rows"]
                urls = [row["url"] for row in truth.values()]
                pages = {
                    k: extract(raw, url)
                    for k, url, raw in zip(
                        truth, urls, pool.map(page, urls), strict=True
                    )
                }
                items = [d["item"] for d in pages.values() if d["item"]]
                print(
                    theme,
                    style,
                    len(items),
                    [k for k, d in pages.items() if not d["item"]],
                    flush=True,
                )
                u.check(bool(items), "empty captures")
                data["matrix"].append(
                    {
                        "theme": theme,
                        "style": style,
                        "truth": truth,
                        "ordinary": ordinary,
                        "pages": pages,
                        "response": refresh(items),
                    }
                )
        req("style", style="normal")
        req("theme", theme=THEMES[0])
        idx = req("index", ids=ids)
        bulk = [row for k, row in idx["rows"].items() if k.startswith("bulk")]
        pages = [
            extract(raw, row["url"])
            for row, raw in zip(
                bulk, pool.map(page, [row["url"] for row in bulk]), strict=True
            )
        ]
        items = [x["item"] for x in pages]
        print("bulk", len(list(filter(bool, items))), flush=True)
        data["bulk"] = {"truth": bulk, "pages": pages, "first": refresh(items)}
        trial = items[0]
        data["changes"] = []
        for price, stock in [
            (150000, True),
            (99999, True),
            (100000, True),
            (100000, False),
        ]:
            ask("update", id=trial["id"], price=price, stock=stock)
            if price == 99999:
                # Independent reads of the same prices after a change. Known-ID readers
                # have exactly the same API available without inferring anything.
                html_again = [
                    extract(raw, row["url"], price=True)
                    for row, raw in zip(
                        bulk, pool.map(page, [row["url"] for row in bulk]), strict=True
                    )
                ]
                known = [
                    {
                        "origin": HOST,
                        "root": idx["root"],
                        "url": x["url"],
                        "id": x["id"],
                        "sku": x["sku"],
                    }
                    for x in bulk
                ]
                data["bulk"]["revisit"] = html_again
                data["bulk"]["known"] = refresh(known)
            data["changes"].append(
                {
                    "price": price,
                    "stock": stock,
                    "response": refresh(items),
                    "cart": guest(ask, trial["id"]),
                }
            )
        ask("update", id=trial["id"], stock=True)
        data["bulk"]["rename"] = req("move", id=trial["id"])
        data["bulk"]["after"] = refresh(items)
        req("hide", id=trial["id"])
        data["bulk"]["missing"] = refresh(items)
        saved = extract(page(idx["rows"]["ascii"]["url"]), idx["rows"]["ascii"]["url"])[
            "item"
        ]
        pair = req("rename")
        replacement = extract(page(saved["url"]), saved["url"])
        data["reuse"] = {
            "saved": saved,
            "pair": pair,
            "new": replacement,
            "oldCheck": refresh([saved]),
            "newCheck": refresh([replacement["item"]]),
        }
        data["orders"] = ask("orders")["count"]
        return data


PIN = "13da3efa992da58ca94953711732ab720ea85da5dccacd7a15f110a8ba36ea60"


def verified(row, observation, root):
    expected = {k: row[k] for k in ("id", "url", "sku")}
    require(
        observation["id"] == row["id"]
        and observation["status"] == 200
        and observation["product"] is True
    )
    require(observation["item"] == expected | {"root": HOST + root, "origin": HOST})
    require(observation["bytes"] > 10000)
    return observation["item"]


def check(data):
    require(data["plan"] == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        data["orders"] == 0
        and data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    require(
        [(m["theme"], m["style"]) for m in data["matrix"]]
        == [(t, s) for s in ["plain", "normal", "category"] for t in THEMES]
    )

    def response(items, entry, first=None):
        root = items[0]["root"]
        ids = ",".join(str(x["id"]) for x in items)
        glue = "&" if "?" in root else "?"
        require(
            entry["request"]
            == f"{root}wc/store/v1/products{glue}include={ids}&per_page={len(items)}&orderby=include&_fields={u.FIELDS}"
        )
        require(100 * len(items) <= entry["bytes"] < 1000 * len(items))
        expected = [
            {"id": x["id"], "state": "cart_needed", "unit": 97000} for x in items
        ]
        if first:
            expected[0] = {"id": items[0]["id"], **first}
        require(entry["review"] == expected)

    for m in data["matrix"]:
        require(m["ordinary"]["item"] is None and m["ordinary"]["product"] is False)
        require(list(m["pages"]) == list(m["truth"]) == list(u.SEEDS))
        root = "/index.php?rest_route=/" if m["style"] == "plain" else "/wp-json/"
        items = []
        for key, row in m["truth"].items():
            page = m["pages"][key]
            require(row["sku"] == u.seeds(0)[key]["sku"])
            if key in ("digit_sku", "blank"):
                require(page["status"] == 200 and page["item"] is None)
            elif m["style"] == "category" and key in ("digits", "numeric_id"):
                require(
                    page["status"] == 404
                    and not page["product"]
                    and page["item"] is None
                )
            else:
                items.append(verified(row, page, root))
        response(items, m["response"])
    b = data["bulk"]
    items = [
        verified(r, p, "/wp-json/") for r, p in zip(b["truth"], b["pages"], strict=True)
    ]
    require(len(items) == len({x["id"] for x in items}) == 100)
    require([x["sku"] for x in items] == [f"L-BULK{i:03}" for i in range(1, 101)])
    response(items, b["first"])
    require(b["known"] == data["changes"][1]["response"])
    for i, (r, p) in enumerate(zip(b["truth"], b["revisit"], strict=True)):
        require(
            verified(r, p, "/wp-json/") == items[i]
            and p["unit"] == b["known"]["review"][i]["unit"]
        )
    for x, (price, total) in zip(
        data["changes"],
        [(150000, 140000), (99999, 104999), (100000, 90000), (100000, None)],
        strict=True,
    ):
        cart = x["cart"]
        require(
            x["price"] == price
            and x["stock"] is (total is not None)
            and cart["total"] == total
        )
        if total is not None:
            require(
                cart
                == {
                    "status": "ready",
                    "count": 1,
                    "sku": items[0]["sku"],
                    "currency": "KRW",
                    "decimals": 0,
                    "coupon_applied": True,
                    "discount": 10000,
                    "tax": 0,
                    "shipping": 15000 if price < 100000 else 0,
                    "total": total,
                }
            )
            response(items, x["response"], {"state": "cart_needed", "unit": price})
        else:
            require(cart["status"] == "unavailable" and cart["count"] == 0)
            response(items, x["response"], {"state": "unavailable"})
    require(
        b["rename"]["id"] == items[0]["id"] and b["rename"]["url"] != items[0]["url"]
    )
    response(items, b["after"], {"state": "review"})
    response(items, b["missing"], {"state": "missing"})
    r = data["reuse"]
    old = r["saved"]
    new = r["new"]["item"]
    require(
        old["url"] == new["url"] and [old["sku"], new["sku"]] == ["L-ASCII", "L-DASHES"]
    )
    require([old["id"], new["id"]] == r["pair"] and old["id"] != new["id"])
    response([old], r["oldCheck"], {"state": "review"})
    response([new], r["newCheck"])
    return data


def load():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return check(json.loads(raw, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="verify an independent disposable store run without replacing the archived observations",
    )
    args = parser.parse_args()
    data = check(measure()) if args.measure else load()
    b = data["bulk"]
    print(
        sum(len(m["response"]["review"]) for m in data["matrix"]),
        "/ 120 matched. Revisit HTML and both Store API reads (bytes)",
        sum(x["bytes"] for x in b["revisit"]),
        b["known"]["bytes"],
        data["changes"][1]["response"]["bytes"],
    )


if __name__ == "__main__":
    main()

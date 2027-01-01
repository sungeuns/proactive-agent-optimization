"""Read native WordPress feed templates, product state and independent guest carts."""

import argparse
import hashlib
import json
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime

from .prices import require
from .probe import ROOT, guest

REPORT = ROOT / "results/woo-native-feed.json"
FORMATS = ("rss2", "atom")
SCOPES = ("site", "head", "modified", "second")
SEQUENCE = (
    ("enroll", None),
    ("unchanged", None),
    ("sale", "sale"),
    ("free", "before"),
    ("sold_out", "out"),
    ("restock", "in"),
    ("paid", "after"),
    ("end", "restore"),
    ("copy", "description"),
    ("unrelated", "article"),
    ("new_products", "bury"),
    ("sale_behind", "sale"),
    ("free_behind", "before"),
    ("end_behind", "restore"),
    ("sale_again", "sale"),
    ("end_again", "restore"),
)
ATOM = "{http://www.w3.org/2005/Atom}"


def digest(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def stamp(text):
    date = (
        datetime.fromisoformat(text.replace("Z", "+00:00"))
        if text.endswith("Z")
        else parsedate_to_datetime(text)
    )
    require(date.utcoffset() is not None, "Expected zoned time")
    return int(date.timestamp())


def extract(row, kind, product):
    xml = ET.fromstring(row["body"])
    atom = kind == "atom"
    require(xml.tag == (ATOM + "feed" if atom else "rss"), "Wrong document kind")
    entries = xml.findall(ATOM + "entry" if atom else "channel/item")
    require(len(row["ids"]) == len(entries) <= row["limit"], "Bad entry count")
    require(
        row["headers"]["Content-Type"]
        == f"application/{'atom' if atom else 'rss'}+xml; charset=UTF-8",
        "Unexpected feed type",
    )
    data = {
        "count": len(entries),
        "bytes": len(row["body"].encode("utf8")),
        "body": digest(row["body"]),
        "built": stamp(
            xml.findtext(ATOM + "updated" if atom else "channel/lastBuildDate")
        ),
        "last_modified": stamp(row["headers"]["Last-Modified"]),
        "etag": row["headers"]["ETag"],
        "target": None,
    }
    for i, (item, pid) in enumerate(zip(entries, row["ids"], strict=True), 1):
        uid = item.findtext(ATOM + "id" if atom else "guid")
        link = (
            item.find(ATOM + "link[@rel='alternate']").attrib["href"]
            if atom
            else item.findtext("link")
        )
        require(
            (uid == row["guid"]) == (pid == product) == (link == row["permalink"]),
            "Unexpected target identity",
        )
        if pid != product:
            continue
        require(data["target"] is None, "Duplicate target")
        content = [
            item.findtext(ATOM + "title" if atom else "title"),
            item.findtext(ATOM + "summary" if atom else "description"),
            item.findtext(
                ATOM + "content"
                if atom
                else "{http://purl.org/rss/1.0/modules/content/}encoded"
            ),
        ]
        require(all(isinstance(t, str) for t in content), "Incomplete item")
        data["target"] = {
            "index": i,
            "id": uid,
            "link": link,
            "title": content[0],
            "published": stamp(
                item.findtext(ATOM + "published" if atom else "pubDate")
            ),
            "updated": stamp(item.findtext(ATOM + "updated")) if atom else None,
            "visible": digest(json.dumps(content, separators=(",", ":"))),
            "entry": digest(ET.tostring(item, encoding="unicode").strip()),
        }
    return data


def apply(ask, product, action):
    if action in ("in", "out"):
        ask("update", id=product, stock=action == "in")
    elif action in ("before", "after"):
        ask("terms", before_coupon=action == "before")
    elif action:
        result = ask("native_feed", op=action)
        if action == "bury":
            require(result["count"] == 12, "Missing newer products")


def read(ask, product, kind, scope, prior):
    def query(**args):
        return ask("native_feed", op="read", kind=kind, scope=scope, **args)

    current = query()
    require(current["status"] == 200, "Expected unconditional content")
    output = extract(current, kind, product)
    output["conditional"] = None
    if prior is not None:
        conditional = query(etag=prior["etag"])
        status = conditional["status"]
        require(
            status == 304 or (status == 200 and conditional["body"] == current["body"]),
            "Conflicting conditional response",
        )
        output["conditional"] = status
    product_state = {
        k: current[k] for k in ("limit", "price", "stock", "sale", "modified")
    }
    return product_state, output


def run():
    from .runtime import store

    with store(bytecode=True) as ask, ThreadPoolExecutor(5) as pool:
        product = ask(
            "seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False
        )["ids"]["UTC"]
        data = {"versions": ask("versions"), "steps": []}
        buried = False
        previous = {}
        for name, action in SEQUENCE:
            # Finish every batch before mutation and cross a wall-clock second.
            if action:
                time.sleep(1.05)
            apply(ask, product, action)
            buried |= action == "bury"
            jobs = {}
            for fmt in FORMATS:
                for route in SCOPES if buried else SCOPES[:-1]:
                    old = previous.get(fmt, {}).get(route)
                    jobs[fmt, route] = pool.submit(read, ask, product, fmt, route, old)
            truth = pool.submit(guest, ask, product)
            feeds = {fmt: {} for fmt in FORMATS}
            state = None
            for (fmt, route), future in jobs.items():
                snapshot, feeds[fmt][route] = future.result()
                require(state is None or state == snapshot, "Unstable product state")
                state = snapshot
            cart = truth.result()
            require(
                cart["status"] == ("ready" if state["stock"] else "unavailable"),
                "Bad checkout",
            )
            if state["stock"]:
                require(
                    cart["sku"] == "UTC"
                    and cart["discount"] == 10000
                    and cart["tax"] == 0
                    and cart["currency"] == "KRW"
                    and cart["count"] == 1
                    and cart["coupon_applied"],
                    "Unexpected guest",
                )
            snap = {"name": name, "product": state, "cart": cart, "feeds": feeds}
            data["steps"].append(snap)
            previous = feeds
            print(
                name,
                state["price"],
                cart["total"],
                {
                    k: (d["conditional"], d["target"] and d["target"]["updated"])
                    for k, d in feeds["atom"].items()
                },
                flush=True,
            )
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected orders")
        return data


def followup():
    """A fresh store, Atom sorted by modification, plus an optional shipping read."""
    from .runtime import store

    with store(bytecode=True) as ask:
        product = ask(
            "seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False
        )["ids"]["UTC"]
        data = {"versions": ask("versions"), "steps": []}
        prior = settings = remembered = None
        for name, action in SEQUENCE:
            if action:
                time.sleep(1.05)
            apply(ask, product, action)
            snapshot, feed = read(ask, product, "atom", "modified", prior)
            current = ask("terms_signal")
            target = feed["target"]
            changed = target is not None and remembered != target["updated"]
            check = {
                "atom": changed,
                "plus_terms": changed or settings != current,
            }
            selected = {
                lane: guest(ask, product) if due else None
                for lane, due in check.items()
            }
            # Independent reference cart, never available when choosing calls.
            reference = guest(ask, product)
            require(
                reference["status"] == ("ready" if snapshot["stock"] else "unavailable")
                and all(
                    quote is None or quote == reference for quote in selected.values()
                ),
                "Cart disagreement",
            )
            if target:
                remembered = target["updated"]
            settings, prior = current, feed
            data["steps"].append(
                {
                    "name": name,
                    "feed": feed,
                    "terms": current,
                    "product": snapshot,
                    "cart": reference,
                    "checks": selected,
                }
            )
            print(name, check, reference["total"], flush=True)
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected orders")
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    report["followup"] = followup()
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf8",
        )

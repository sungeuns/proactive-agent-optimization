"""Offline verification of WordPress WebSub discovery, blocked publishing and cart outcomes."""

import json
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

from tools import perks, sub_page

from .perk_native import VERSIONS

BASE = Path(__file__).resolve().parents[1] / "results/sub-native.json"
RELAY = BASE.with_name("sub-native-relay.json")
VERSION = "4.1.1"
HASH = "5beac7ca98ad12e47861bcb4467a7f3a8d4b4eb259948011d378d45ff4ded311"
MANIFEST = "922320a3cfed345dd5269c419458a78407a279bf97abefd85d4998c5993936a9"
HUBS = [
    "https://pubsubhubbub.appspot.com",
    "https://pubsubhubbub.superfeedr.com",
    "https://websubhub.com/hub",
]
HOME = "http://offerwatch.invalid"
PAIR = {
    "self": "https://merchant.example.invalid/offers/lamp",
    "hub": "https://hub.example.invalid/updates",
}
COMMON = {"orders": 0, "versions": VERSIONS, "manifest": MANIFEST, "sha256": HASH}
EVENTS = {
    "initial": [],
    "new_item": ["publish_product", "woocommerce_new_product"],
    **{
        key: ["woocommerce_update_product"]
        for key in ("price", "restore", "out", "back")
    },
    "description": ["publish_product", "woocommerce_update_product"],
    "new_coupon": ["publish_shop_coupon", "woocommerce_new_coupon"],
    "coupon": ["woocommerce_update_coupon"],
    "delivery": ["shipping"],
    "delivery_restore": ["shipping"],
    "coupon_restore": ["woocommerce_update_coupon"],
    "article": ["publish_post"],
    "edit": ["publish_post"],
    "comment": ["comment_post"],
    "review": ["woocommerce_update_product", "comment_post"],
    "notice": ["publish_post"],
    "correct": ["publish_post"],
}


def routes(enabled):
    urls = {"product_html": "/?product=example-lamp", "article_html": "/?p=1"}
    for fmt in ("rss2", "atom"):
        urls["site_" + fmt] = "/?feed=" + fmt
        urls["catalog_" + fmt] = "/?post_type=product&feed=" + fmt
        urls["comments_" + fmt] = "/?feed=comments-" + fmt
        urls["reviews_" + fmt] = "/?feed=" + fmt + "&p=10"
    response = {}
    for name, path in urls.items():
        scope, fmt = name.split("_")
        show = enabled and scope in ("site", "comments", "reviews")
        self_link = HOME + path
        existing = (
            ["" if name == "reviews_atom" else self_link] if fmt != "html" else []
        )
        response[name] = {
            "feed": fmt != "html",
            "archive": scope == "catalog",
            "comments": scope in ("comments", "reviews"),
            "singular": scope in ("product", "article", "reviews"),
            "path": path,
            "show": show if enabled else None,
            "hub": HUBS if show else [],
            "self": existing + ([self_link] if show else []),
        }
    return response


def quote(total, discount=10000):
    if total is None:
        return {
            "sku": None,
            "currency": None,
            "decimals": None,
            "count": 0,
            "coupon_applied": False,
            "shipping": None,
            "tax": None,
            "total": None,
            "discount": None,
            "status": "unavailable",
        }
    return {
        "sku": "LAMP",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": True,
        "shipping": 15000 if discount == 15000 and total == 110000 else 0,
        "tax": 0,
        "total": total,
        "discount": discount,
        "status": "ready",
    }


def form(topics):
    return urlencode([("hub.mode", "publish")] + [("hub.url", u) for u in topics])


def original():
    # Preserve the exact form entries, including WordPress's literal '&amp;'
    # in category/author URLs on the default query-string permalink setup.
    urls = [
        HOME + "/?feed=" + fmt + suffix
        for fmt in ("atom", "rss2")
        for suffix in ("", "&amp;cat=1", "&amp;author=1")
    ]
    requests = [{"hub": i, "form": form(urls)} for i in range(3)]
    rows = []
    for op, actions in EVENTS.items():
        updates = requests if "publish_post" in actions else []
        total = {
            "price": 110000,
            "out": None,
            "coupon": 110000,
            "delivery": 95000,
            "delivery_restore": 110000,
        }.get(op, 100000)
        discount = 15000 if op in {"coupon", "delivery", "delivery_restore"} else 10000
        rows.append(
            {
                "op": op,
                "actions": actions,
                "blocked": len(updates),
                "requests": updates,
                "cart": quote(total, discount),
            }
        )
    return COMMON | {
        "plugin": {"version": VERSION, "hubs": HUBS},
        "before": routes(False),
        "after": routes(True),
        "rows": rows,
    }


def extra():
    rows = []
    for op, revision, total in [
        ("allow", 1, 100000),
        ("coupon", 2, 110000),
        ("delivery", 3, 95000),
        ("delivery_restore", 4, 110000),
        ("shipping_coupon", 5, 95000),
        ("note", 5, 95000),
        ("other", 5, 95000),
        ("bounce", 5, 95000),
        ("coupon_restore", 6, 100000),
    ]:
        discount = 10000 if revision in (1, 6) else 15000
        row = {
            "op": op,
            "revision": revision,
            "doc": None,
            "cart": quote(total, discount),
        }
        if op not in ("note", "other", "bounce"):
            row["doc"] = {
                "public_approved": True,
                "sku": "LAMP",
                "price": 110000,
                "threshold": 90000 if revision == 3 else 100000,
                "shipping": 15000,
                "until": "2030-02-01T00:00:00Z",
                "coupons": [
                    {
                        "code": "save10",
                        "sku": "LAMP",
                        "amount": discount,
                        "kind": "fixed_cart",
                        "minimum": 0,
                        "free": revision >= 5,
                    }
                ],
            }
            row["ping"] = {"blocked": 1, "forms": [form([PAIR["self"]])]}
            row["found"] = {
                "header": PAIR,
                "embedded": PAIR,
                "neither": "websub_no_hub_found",
            }
        rows.append(row)
    return COMMON | {"plugin": VERSION, "rows": rows}


def audit(primary, relay):
    for data, wanted in [(primary, original()), (relay, extra())]:
        if json.dumps(data, sort_keys=True) != json.dumps(wanted, sort_keys=True):
            raise ValueError("Unexpected publisher observation")
    all_forms = [
        request["form"] for row in primary["rows"] for request in row["requests"]
    ]
    topics = {
        url
        for body in all_forms
        for k, url in parse_qsl(body, strict_parsing=True)
        if k == "hub.url"
    }
    announced = {
        url
        for item in primary["after"].values()
        if item["hub"]
        for url in item["self"]
        if url
    }
    states = [r["cart"]["total"] for r in primary["rows"][:12]]
    changes = sum(a != b for a, b in pairwise(states))
    notices = 0
    for row in relay["rows"]:
        if not row["doc"]:
            continue
        notices += 1
        record = ("LAMP", row["revision"], row["doc"])
        for embedded in (False, True):
            body = sub_page.render(record, PAIR if embedded else None, typed=True)
            headers = [] if embedded else [sub_page.headers(PAIR)]
            if (
                sub_page.discover(PAIR["self"], headers, body, PAIR["hub"]) != PAIR
                or sub_page.read_page(body) != record
            ):
                raise ValueError("Disclosure mismatch")
        approval = {
            "synthetic_approved": True,
            "allowed": ["save10"],
            "sku": "LAMP",
            "ceiling": 200000,
            "expires": row["doc"]["until"],
        }
        found = perks.rank(row["doc"], approval, "2026-12-26T00:00:00Z")["candidates"]
        if len(found) != 1 or found[0]["estimate"] != row["cart"]["total"]:
            raise ValueError("Independent guest quote mismatch")
    return {
        "routes_per_installation_state": len(primary["after"]),
        "hub_routes": len(announced),
        "native_blocked": len(all_forms),
        "native_topics": len(topics),
        "also_advertised": len(announced & topics),
        "store_edits": len(states) - 1,
        "store_changes": changes,
        "relay_revisions": notices,
        "discovery_matches": 2 * notices,
        "no_hub_controls": notices,
        "guest_quotes": len(primary["rows"]) + len(relay["rows"]),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            audit(json.loads(BASE.read_bytes()), json.loads(RELAY.read_bytes())),
            indent=2,
        )
    )

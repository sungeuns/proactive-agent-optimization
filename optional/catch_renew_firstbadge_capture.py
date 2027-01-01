"""Minimise the three local FirstBadge captures. Raw guest HTML stays outside results."""

import hashlib
import json
import re
from html import escape
from pathlib import Path

from tools import offerwatch_renew_firstbadge as fmt

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/ow-firstbadge"
FROZEN = ROOT / "results/measured/catch-renew-firstbadge.json"
PLUGIN = "woocommerce/offerwatch-firstbadge/offerwatch-firstbadge.php"
INPUTS = (
    "tools/offerwatch_renew_firstbadge.py",
    PLUGIN,
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/catch_renew_firstbadge_manual_live.py",
    "optional/catch_renew_firstbadge_manual.php",
    "optional/catch_renew_firstbadge_auto_live.py",
    "optional/catch_renew_firstbadge_auto.php",
    "optional/catch_renew_firstbadge_capture.py",
    "research/catch-renew-firstbadge-plan.ko.md",
    "research/catch-renew-firstbadge-auto-plan.ko.md",
)
MANUAL = ("plain", "again", "same", "filtered", "body", "stale")
AUTO = (
    "before",
    "first",
    "again",
    "same",
    "summary",
    "override",
    "repeat",
    "rolled",
    "unavailable",
    "restored",
    "disabled",
    "reenabled",
    "public_again",
    "before_reset",
    "after_reset",
)
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "php": "8.5.4",
    "database": "11.8.6",
    "db_schema": "11.4.1",
}
TEMPLATE = {"theme": "ipsum", "template": "template-canvas.php"}


def need(value):
    if not value:
        raise ValueError("Unexpected FirstBadge measurement")


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def same(a, b):
    # Distinguish e.g. JSON true, 1 and 1.0.
    need(encode(a) == encode(b))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    return {name: digest((ROOT / name).read_bytes()) for name in INPUTS}


def public(row):
    data = fmt.check(row)
    need(
        data["sku"] == "OW-D"
        and re.fullmatch(r"demo|fb-[A-Za-z0-9]{16}", data["store"])
    )
    return data


def escaped(row):
    raw = escape(json.dumps(public(row), separators=(",", ":")))
    return f'<p class="ow-history" data-ow-history="{raw}">{fmt.label(row)}</p>'


def excerpt(row):
    return (
        '<p class="wp-block-post-excerpt__excerpt">매일 들기 좋은 가벼운 면 가방입니다.'
        + fmt.label(row)
        + "</p>"
    )


class Probe(fmt.Reader):
    """Retain only exact, allowlisted product paragraphs, excluding serialised script copies."""

    def __init__(self):
        super().__init__()
        self.paragraph = None
        self.opening = None
        self.in_bdi = False
        self.prices = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "p":
            self.opening = self.get_starttag_text()
        if tag == "bdi":
            self.in_bdi = True

    def handle_data(self, data):
        super().handle_data(data)
        if self.opening and "공개 가격" in data:
            need(self.paragraph is None)
            self.paragraph = self.opening + data + "</p>"
        if self.in_bdi and re.fullmatch(r"[0-9,]+", data):
            self.prices.append(data)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "p":
            self.opening = None
        if tag == "bdi":
            self.in_bdi = False


def view(text, price, *, page=False):
    probe = Probe()
    probe.feed(text)
    probe.close()
    need(not probe.active)
    paragraph = probe.paragraph
    row = probe.page
    if paragraph:
        need(text.count(paragraph) == 1)
        if row:
            need(paragraph in (fmt.badge(public(row)), escaped(row)))
            same(fmt.read(text, row["store"], "OW-D", row["prices"][-1]), row)
        else:
            need(
                page
                and paragraph
                in {
                    excerpt(fmt.record("demo", "OW-D", 1, [105000, mid, 105000]))
                    for mid in (120000, 104000)
                }
            )
    else:
        need(row is None)
    result = {
        "paragraph": paragraph,
        "label": bool(paragraph),
        "structured": bool(row),
        "matchesCurrent": bool(row and row["prices"][-1] == price),
    }
    if page:
        # A related item can add another bdi after the main price.
        need(probe.prices and probe.prices[0] == f"{price:,}")
        result["displayPrice"] = int(probe.prices[0].replace(",", ""))
    return result


def snapshot(page, api):
    text = page["html"]
    raw = text.encode()
    price = page["price"]
    need(fmt.positive(price) and page["bytes"] == len(raw))
    same({k: page[k] for k in TEMPLATE}, TEMPLATE)
    need(api["currency"] == "KRW" and type(api["stock"]) is bool)
    same(api["price"], price)
    ext = api["extension"]
    if ext is not None and ext != []:
        ext = public(ext)
    return {
        "page": {
            **TEMPLATE,
            "sha256": digest(raw),
            "bytes": len(raw),
            "price": price,
            **view(text, price, page=True),
        },
        "api": {
            "price": price,
            "currency": api["currency"],
            "stock": api["stock"],
            "extension": ext,
            "description": view(api["description"], price),
            "short": view(api["short"], price),
        },
    }


def metadata(record, zone):
    versions = VERSIONS | {"timezone": zone}
    same(record["versions"], versions)
    same(record["seed"], {"id": 10, "price": 105000, "theme": "ipsum"})
    return {"versions": versions, "theme": "ipsum", "seedPrice": 105000}


def manual_steps(record):
    result = metadata(record, "Asia/Seoul")
    rows = []
    for s, name in zip(record["steps"], MANUAL, strict=True):
        need(s["name"] == name)
        price = s["write"]["price"]
        same(s["write"], {"id": 10, "price": s["page"]["price"]})
        read = s["read"]
        rows.append(
            {
                "name": name,
                "writePrice": price,
                "savedShort": view(read["savedShort"], price),
                "savedLong": view(read["savedLong"], price),
                **snapshot(s["page"], read["api"]),
            }
        )
    return result | {"steps": rows}


def event(s):
    kind = s["action"]
    r = s["result"]
    if kind == "read":
        need(s["name"] in AUTO)
        return {"action": "read", "name": s["name"], **snapshot(r, s["api"])}
    if kind == "price":
        need(fmt.positive(s["price"]))
        same(r, {"id": 10, "price": s["price"]})
        return {"action": "price", "price": r["price"]}
    params = s["params"]
    if kind == "edit":
        need(params["state"] in ("bad", "guest", "enable", "disable"))
        need(r["price"] == 105000 and type(r["saved"]) is bool)
        return {
            "action": "edit",
            "state": params["state"],
            "saved": r["saved"],
            "price": 105000,
        }
    if kind == "stock":
        need(type(params["yes"]) is bool and r["stock"] is params["yes"])
        return {"action": "stock", "available": r["stock"]}
    if kind == "private":
        same(r, {"status": 404, "saved": False})
        return {"action": "private", "status": 404, "saved": False}
    fields = {
        "activate": ["active"],
        "deactivate": ["active"],
        "second": ["published"],
        "form": ["label", "nonce", "checked"],
    }
    need(kind in fields and not params)
    safe = {"action": kind}
    for field in fields[kind]:
        need(type(r[field]) is bool)
        safe["hasCheckField" if field == "nonce" else field] = r[field]
    return safe


def capture():
    source = sources()
    manual = (WORK / "manual-guest.json").read_bytes()
    auto = (WORK / "auto-guest.jsonl").read_bytes()
    stores = []
    for line, zone in zip(auto.splitlines(), ("Asia/Seoul", "UTC"), strict=True):
        record = fmt.decode(line.decode())
        stores.append(
            metadata(record, zone) | {"actions": [event(s) for s in record["actions"]]}
        )
    data = {
        "sources": source,
        "inputSHA256": {"manual": digest(manual), "automatic": digest(auto)},
        "manual": manual_steps(fmt.decode(manual.decode())),
        "automatic": stores,
    }
    same(sources(), source)
    return data


if __name__ == "__main__":
    print(encode(capture()))

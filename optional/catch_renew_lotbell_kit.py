"""Build a network-free merchant and agent trial from the same measured stream."""

import base64
import json
import re
import sys

from tools import offerwatch_renew_lotbell as lot

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_lotbell import load
from .catch_renew_twinbell import public
from .catch_renew_unitbell_kit import engine as previous

KIT = ROOT / "artifacts/OfferWatch-LotBell.zip"
PAGE = "docs/renew-lotbell.ko.html"


def observed(doc):
    # Independent measured states, ordered for comparison, not an event sequence.
    names = (
        ("even", "합계 짝수만"),
        ("open", "제한 해제"),
        ("triple", "합계 정확히 3개"),
        ("cap3", "합계 3개까지"),
        ("min3", "합계 최소 3개"),
        ("four", "합계 정확히 4개"),
        ("each2", "각각 2개"),
        ("each1", "각각 1개"),
        ("other", "추가 규칙 미상"),
    )
    out = []
    for rule, label in names:
        r = measured(doc, rule)
        caps = public(r, doc["setup"]["ids"], 96000)
        menu = lot.publish(r["seller"], ["OW-Q", "OW-S"])
        out.append(
            {
                "rule": rule,
                "label": label,
                "seller": encode(menu).decode(),
                **caps,
                "cart": [b["cart"] for b in r["carts"]],
            }
        )
    return out


def encode(data):
    return json.dumps(data, separators=(",", ":")).encode()


def measured(doc, rule):
    (r,) = [
        row["store"]
        for row in doc["rows"]
        if row["request"]["pool"] == "separate"
        and row["request"]["rule"] == rule
        and row["request"]["stock"] == 4
        and row["request"]["hold"] == [0, 0]
    ]
    return r


def history(doc):
    # Five direct measurements from the same low-price event, local playback clocks.
    rows = [r for r in doc["rows"] if r["step"][0] == "even-open"]
    need(len(rows) == 5)
    start = rows[0]["store"]["after"]
    lines = [
        json.dumps(
            {
                "seq": i,
                "ms": (r["store"]["after"] - start) // 1000,
                "seller": lot.publish(r["store"]["seller"], ["OW-Q", "OW-S"]),
            },
            separators=(",", ":"),
        )
        for i, r in enumerate(rows, 1)
    ]
    return ("\n".join(lines) + "\n").encode()


def merchant(local):
    # Reconstruct a small documented file example. The flags below are synthetic,
    # separate from the seven fields observed in the controller response.
    product = local["product"] | {
        "status": "publish",
        "manage_stock": False,
        "sold_individually": False,
    }
    fields = {
        "status": "publish",
        "purchasable": True,
        "variation_quantity_rules": "no",
        "price": "96000.00",
        "regular_price": "120000",
        "sale_price": "96000",
        "on_sale": True,
        "manage_stock": True,
        "stock_quantity": 4,
        "stock_status": "instock",
        "backorders": "no",
        "backorders_allowed": False,
    }
    q, s = local["variations"]
    return {
        "product.json": encode(product),
        "q.json": encode(q | fields),
        "s.json": encode(s | fields),
        "import_shop.py": source("tools/offerwatch_renew_lotbell_import.py"),
        "stock.json": encode(local["stock"]),
    }


def engine():
    files = previous()
    for k in ("sample.csv", "stream.csv", "bands.py", "local.tsv", "local.py"):
        del files[k]
    for name in ("pipe_demo.py", "watch.cjs"):
        files[name] = source("examples/renew-lotbell/" + name)
    files["compare.py"] = source("tools/offerwatch_renew_twinbell.py")
    files["lot.py"] = source("tools/offerwatch_renew_lotbell.py")
    files["twinbell.php"] = source("tools/offerwatch_renew_twinbell_woo.php")
    files["사용법.ko.md"] = source("pilot/renew-lotbell.ko.md")
    doc = load("grid")
    data = observed(doc)
    files["observations.json"] = json.dumps(
        data, ensure_ascii=False, separators=(",", ":")
    ).encode()
    files["menu.json"] = data[0]["seller"].encode()
    row = measured(doc, "even")
    local = row["seller"]
    files["local.json"] = encode(local)
    files["audit.json"] = encode(
        {"local": local, "checks": dict(zip(lot.PAIRS, data[0]["cart"], strict=True))}
    )
    files.update(merchant(local))
    files["history.jsonl"] = history(load("first"))
    return files


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    literal = (
        files["observations.json"]
        .replace(b"<", rb"\u003c")
        .replace(b">", rb"\u003e")
        .replace(b"&", rb"\u0026")
    )
    data = b"// prettier-ignore\n      const observed = " + literal + b";"
    page, n = re.subn(
        rb"(?:\/\/ prettier-ignore\n      )?const observed = \[.*\];\n",
        lambda _: data + b"\n",
        html,
    )
    need(n == 1)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"[a-zA-Z0-9+/=]*";',
        b'const kit =\n        "' + blob + b'";',
        page,
    )
    need(n == 1)
    if write and html != page:
        (ROOT / PAGE).write_bytes(page)
    need(source(PAGE) == page)
    return _zip({**files, "실습.html": page})


def main():
    write = sys.argv[1:] == ["--write"]
    raw = bundle(write)
    if write:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if not KIT.exists():
            with KIT.open("xb") as f:
                f.write(raw)
        else:
            need(KIT.read_bytes() == raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()

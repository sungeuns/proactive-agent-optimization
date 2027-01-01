"""Exploratory uncompressed byte offsets for complete public Woo offer records."""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_field_woo as full
from .lantern_latch_pulse_http import ROOT, digest, need

base, encode, exact = full.base, full.encode, full.exact
FILE = ROOT / "results/measured/catch-field-woo-prefix.json"
PHP = Path(__file__).with_suffix(".php")
LABELS = ("known", "same_price", "new_price", "new_period", "stock", "missing", "ended")
MODES = {
    "default": "page-meta",
    "early": "page-extra",
    "inline": "page-api",
    "api": "api-extra",
}


def guest():
    raw = full.PHP.read_bytes()
    a = raw.index(b"define('OW_FIELD_META'")
    b = raw.index(b"if (str_starts_with($mode,'api'))", a)
    return (
        raw[:a]
        + b"""define('OW_FIELD_META',false);
define('OW_FIELD_API',in_array($mode,['page-api','api-extra'],true));
require __DIR__.'/catch_field_woo_offer.php';
require __DIR__.'/prefix.php';
"""
        + raw[b:]
    )


def sources():
    return {
        "full": full.sources(),
        "guest": digest(guest()),
        "php": digest(PHP.read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
    }


def probe(kind, response):
    need(response["status"] == 200)
    body = response["body"]
    raw = body.encode()
    if kind != "api":
        need(
            response["product"] is True
            and response["theme"] == "ipsum"
            and "</html>" in body
        )
    if kind == "api":
        value = full.public_fields(json.loads(body))
        end = len(raw)
    elif kind == "inline":
        value = full.inline_record(body)
        stop = []
        for match in re.finditer(r'\{"id":\d+,"name":', body):
            try:
                item, index = json.JSONDecoder().raw_decode(body, match.start())
            except ValueError:
                continue
            if item.get("sku") == full.SKU and "prices" in item:
                stop.append(len(body[:index].encode()))
        (end,) = stop
    else:
        pattern = rb'<meta name="ow-preview" content="([A-Za-z0-9_.-]+)" data-sku="SKU0000" data-start="(\d+)" data-end="(\d+)" data-price="(\d+)" data-stock="([01])" data-currency="KRW">'
        found = list(re.finditer(pattern, raw.partition(b"</head>")[0]))
        need(len(found) == raw.count(b'name="ow-preview"') <= 1)
        value = None
        end = None
        if found:
            marker = found[0]
            code, a, b, amount, stock = marker.groups()
            value = [
                int(amount),
                stock == b"1",
                True,
                {"episode": code.decode(), "start": int(a), "end": int(b)},
            ]
            end = marker.end()
    return {"bytes": len(raw), "end": end, "value": value, "sha": digest(raw)}


def measure():
    rows = {}
    with (
        patch.object(base, "Shop", full.Shop),
        base.store() as site,
        ThreadPoolExecutor(3) as pool,
    ):
        tmp = site.lab
        for name, data in (
            ("guest.php", guest()),
            (full.HOOK.name, full.HOOK.read_bytes()),
            ("prefix.php", PHP.read_bytes()),
        ):
            with (tmp / name).open("xb") as f:
                f.write(data)
        with patch.object(full, "PHP", tmp / "guest.php"):
            for name in LABELS:
                site.write([full.CASES[name], None])
                pending = {k: pool.submit(site.call, v) for k, v in MODES.items()}
                rows[name] = {k: probe(k, f.result()) for k, f in pending.items()}
    return {
        "rows": rows,
        "anchor": site.anchor,
        "before": site.before,
        "after": site.after,
        "versions": site.versions,
    }


def verify(doc):
    exact(doc["sources"], sources())
    need(doc["before"] == doc["after"] and doc["before"]["orders"] == 0)
    rows = doc["rows"]
    need(set(rows) == set(LABELS))
    counts = {k: [0, 0, 0] for k in MODES}
    for name, row in rows.items():
        need(set(row) == set(MODES))
        price, a, b, stock, code = full.CASES[name]
        sale = price < 120000
        field = (
            {"episode": code, "start": doc["anchor"] + a, "end": doc["anchor"] + b}
            if code and sale
            else None
        )
        for k, r in row.items():
            need(len(bytes.fromhex(r["sha"])) == 32 and r["bytes"] > 0)
            expected = (
                [price, stock, sale, field] if field or k in ("inline", "api") else None
            )
            exact(r["value"], expected)
            if expected is None:
                need(r["end"] is None)
            else:
                need(0 < r["end"] <= r["bytes"])
                if k == "api":
                    need(r["end"] == r["bytes"])
                if field:
                    for i, limit in enumerate((1024, 4096, 16384)):
                        counts[k][i] += int(r["end"] <= limit)
    return counts


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        hashes = sources()
        doc = measure()
        doc["sources"] = hashes
        doc["summary"] = verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as f:
                f.write(encode(doc) + b"\n")
    saved = json.loads(FILE.read_bytes())
    exact(verify(saved), saved["summary"])
    if args:
        exact(saved["versions"], doc["versions"])
        exact(saved["summary"], doc["summary"])
    print(json.dumps(saved["summary"]))


if __name__ == "__main__":
    main()

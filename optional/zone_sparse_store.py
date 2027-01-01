"""Private 100-item WooCommerce lab, one optional shipping class, two postcodes."""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import zone_store

SKUS = tuple(f"X{i:02d}" for i in range(100))
PRICES = {sku: str(9700 + i) for i, sku in enumerate(SKUS)}


def _hook():
    # Load the existing shipping-zone and single-cart helpers in the disposable
    # bootstrap only. Keep its original A0..A4 dispatcher entirely separate.
    source = Path(zone_store.__file__).with_suffix(".php")
    helpers, marker, _ = source.read_text().partition("function zone_quote(")
    require(
        marker and helpers.startswith("<?php\n") and "function zone_cart(" in helpers
    )
    body = helpers.removeprefix("<?php\n").replace(
        "__DIR__", json.dumps(str(source.parent))
    )
    fixture = json.dumps(str(Path(__file__).with_suffix(".php")))
    return (
        "if (in_array($role,['sparse_seed','sparse_set','sparse_view','sparse_public','sparse_quote'],true)) {\n"
        + body
        + f"require {fixture}; exit(1);\n}}\n"
    )


@contextmanager
def store():
    lab = zone_store.fold_store.tray.bounds_store.lab
    with (
        patch.object(lab, "HOOK", _hook() + lab.HOOK),
        zone_store.store() as (ask, _, _),
    ):
        require(ask("sparse_seed") == {"created": 100})
        initial = snapshot(ask)
        require([r[0] for r in initial["items"] if r[2]] == ["X37"])
        yield ask


def snapshot(ask):
    result = ask("sparse_view")
    rules = {"default": 301, "normal": 301, "special": 0}
    require(type(result) is dict and set(result) == set(rules) | {"items"})
    for k, amount in rules.items():
        require(type(result[k]) is int and result[k] == amount)
    rows = result["items"]
    require(type(rows) is list and len(rows) == len(SKUS))
    for sku, item in zip(SKUS, rows, strict=True):
        require(
            type(item) is list
            and len(item) == 3
            and item[:2] == [sku, PRICES[sku]]
            and type(item[2]) is bool
        )
    return result


def configure(ask, indices):
    """Edit only shipping class assignments. Read back in a fresh process."""
    require(type(indices) is list and len(indices) <= len(SKUS))
    require(all(type(i) is int and 0 <= i < len(SKUS) for i in indices))
    require(len(indices) == len(set(indices)))
    require(ask("sparse_set", indices=indices) == {"saved": len(indices)})
    result = snapshot(ask)
    require([i for i, r in enumerate(result["items"]) if r[2]] == sorted(indices))
    return result


def public(ask):
    """Price-only projection from an independent Store API request."""
    rows = ask("sparse_public")
    require(rows == [[s, p] for s, p in PRICES.items()])
    return rows


def quote(ask, skus, postcode):
    require(type(postcode) is str and postcode in zone_store.POSTCODES)
    require(type(skus) in (list, tuple) and 1 <= len(skus) <= len(SKUS))
    require(
        all(type(s) is str and s in PRICES for s in skus)
        and len(set(skus)) == len(skus)
    )
    rows = ask("sparse_quote", skus=list(skus), postcode=postcode)
    require(type(rows) is list and len(rows) == len(skus))
    for sku, item in zip(skus, rows, strict=True):
        require(
            type(item) is list and len(item) == 4 and item[:2] == [sku, PRICES[sku]]
        )
        fee = item[3]
        require(fee == "301" or (postcode == "63122" and fee == "0"))
        require(item[2] == str(int(PRICES[sku]) + int(fee)))
    return rows

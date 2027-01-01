"""Disposable lot-size experiment. No customer data, order submission or live site."""

import json
from hashlib import sha256
from unittest.mock import patch

from . import catch_renew_twinbell_store as twin

ROOT, need, now = twin.ROOT, twin.need, twin.now
APP = "optional/catch_renew_lotbell_store.php"
POLICY = "optional/catch_renew_lotbell_policy.php"
RULES = ("open", "cap3", "min3", "even", "triple", "four", "each2", "each1", "other")
prepare_twin, parse_twin, read_twin = twin.prepare, twin.parse, twin.read


def sources():
    return twin.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (APP, POLICY, "optional/catch_renew_lotbell_store.py")
    }


def command(reverse: bool):
    cmd = twin.command(reverse)
    old = "optional.catch_renew_twinbell_store"
    need(cmd[2].count(old) == 1, "Unexpected lab wrapper")
    cmd[2] = cmd[2].replace(old, "optional.catch_renew_lotbell_store")
    return cmd


def prepare(home):
    prepare_twin(home)
    path = home / "quiet.php"
    src = path.read_text()
    app = (ROOT / APP).read_text().removeprefix("<?php")
    marker = "function tb_seller(array $ids): array {"
    ready = "    if ($mode==='tb_seller') require_once '/lab/" + twin.EXTRACT + "';"
    # A 201 can carry a temporary minimum/group error on the first line.
    # Preserve the warning. Judge the final GET and CartController after both adds.
    for old, new in (
        (marker, app + "\n" + marker),
        (
            ready,
            "    require_once '/lab/"
            + POLICY
            + "';\n    if ($mode!=='tb_write') lotbell_install();\n"
            + ready,
        ),
        ("'tb_write'=>tb_write($ids,$args)", "'tb_write'=>lb_write($ids,$args)"),
        ("'tb_seller'=>tb_seller($ids)", "'tb_seller'=>lb_seller($ids)"),
        ("if ($status!==201 || $error!==null) {", "if ($status!==201) {"),
    ):
        need(src.count(old) == 1, "Unexpected disposable fixture")
        src = src.replace(old, new)
    path.write_text(src)


def parse(raw):
    fields = json.loads(raw.decode("ascii"), object_pairs_hook=twin.unique)
    need(type(fields) is dict and fields.get("rule") in RULES, "Invalid local rule")
    rule = fields.pop("rule")
    # The frozen validator requires at least one basket. Validate other fields
    # with a placeholder, then return an empty list so no cart request is made.
    empty = fields.get("orders") == []
    if empty:
        fields["orders"] = [[1, 1]]
    args = parse_twin(json.dumps(fields).encode())
    if empty:
        args["orders"] = []
    return args | {"rule": rule}


def seller(value):
    need(
        type(value) is dict and set(value) == {"product", "variations", "stock"},
        "Invalid projection",
    )
    rows = value["variations"]
    need(type(rows) is list and len(rows) == 2, "Invalid variations")
    for row, sku in zip(rows, twin.SKUS, strict=True):
        need(
            type(row) is dict
            and set(row) == {"id", "parent_id", "sku"}
            and row["sku"] == sku
            and all(type(row[k]) is int and row[k] > 0 for k in ("id", "parent_id")),
            "Invalid variation",
        )
    ids = {row["id"] for row in rows}
    pid = rows[0]["parent_id"]
    need(
        len(ids) == 2 and rows[1]["parent_id"] == pid and pid not in ids,
        "Invalid parent",
    )
    product = value["product"]
    if product is not None:
        need(
            type(product) is dict
            and set(product)
            == {
                "id",
                "type",
                "variations",
                "combine_variations",
                "min_quantity",
                "max_quantity",
                "group_of_quantity",
            }
            and type(product["id"]) is int
            and product["id"] == pid
            and product["type"] == "variable"
            and product["combine_variations"] in ("yes", "no")
            and type(product["variations"]) is list
            and len(product["variations"]) == 2
            and all(type(v) is int for v in product["variations"])
            and set(product["variations"]) == ids
            and all(
                type(product[k]) is int and 1 <= product[k] <= 4
                for k in ("min_quantity", "max_quantity", "group_of_quantity")
            ),
            "Invalid product",
        )
    stock = value["stock"]
    need(
        type(stock) is dict
        and set(stock) == {"relation", "items"}
        and stock["relation"] in ("shared", "separate", "unknown")
        and type(stock["items"]) is list
        and len(stock["items"]) == 2,
        "Invalid stock",
    )
    for item, sku in zip(stock["items"], twin.SKUS, strict=True):
        need(
            type(item) is dict
            and set(item) == {"sku", "unit", "left"}
            and item["sku"] == sku,
            "Invalid stock item",
        )
        price, left = item["unit"], item["left"]
        if stock["relation"] == "unknown":
            need(price is None and left is None, "Uncertain inventory")
        else:
            need(
                type(price) is int
                and 1 <= price <= 30000000
                and type(left) is int
                and 0 <= left <= 4,
                "Invalid stock value",
            )
    return value


def read(worker, mode):
    if mode != "seller":
        return read_twin(worker, mode)
    value, start, end = twin.request(worker, {})
    return {"seller": seller(value), "sellerStart": start, "sellerEnd": end}


def main():
    with (
        patch.object(twin, "prepare", prepare),
        patch.object(twin, "parse", parse),
        patch.object(twin, "read", read),
    ):
        twin.main()


if __name__ == "__main__":
    main()

"""Read a bounded, host-scoped Woo Store API product snapshot offline."""

import json
import re
from urllib.parse import urlencode

FIELDS = "id,sku,type,is_in_stock,is_purchasable,is_password_protected,on_sale,prices"


def need(ok):
    if not ok:
        raise ValueError("Hold this product snapshot")


def scope(watched):
    need(type(watched) in (tuple, list) and 1 <= len(watched) <= 100)
    need(
        all(
            type(s) is str and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", s) for s in watched
        )
    )
    need(len({s.lower() for s in watched}) == len(watched))
    return sorted(watched)


def path(watched):
    """Host must choose, authenticate and pin the correct shop independently."""
    names = scope(watched)
    return "/wp-json/wc/store/v1/products?" + urlencode(
        {
            "sku": ",".join(names),
            "per_page": len(names),
            "catalog_visibility": "visible",
            "_fields": FIELDS,
        }
    )


def unique(pairs):
    value = dict(pairs)
    need(len(pairs) == len(value))
    return value


def money(raw):
    need(type(raw) is str and re.fullmatch(r"0|[1-9][0-9]{0,12}", raw))
    return int(raw)


def reject(_):
    raise ValueError("Unsupported number")


def normalize(raw, watched):
    """Return values for a fresh anonymous HTTP 200 response obtained by the host.

    No response body can prove freshness or complete coverage. Unknown fields
    and all textual descriptions are discarded. Missing items are not zeros.
    """
    names = scope(watched)
    need(type(raw) is bytes and 0 < len(raw) <= 512 * 1024)
    try:
        data = json.loads(
            raw.decode("utf8"),
            object_pairs_hook=unique,
            parse_float=reject,
            parse_constant=reject,
        )
        need(type(data) is list and len(data) <= len(names))
        seen = set()
        ids = set()
        out = []
        for row in data:
            need(type(row) is dict)
            sku = row["sku"]
            identifier = row["id"]
            need(type(sku) is str and sku in names and sku not in seen)
            need(
                type(identifier) is int
                and 0 < identifier < 2**53
                and identifier not in ids
            )
            seen.add(sku)
            ids.add(identifier)
            for key in (
                "is_in_stock",
                "is_purchasable",
                "is_password_protected",
                "on_sale",
            ):
                need(type(row[key]) is bool)
            need(type(row["type"]) is str)
            if (
                row["type"] != "simple"
                or row["is_password_protected"]
                or not row["is_in_stock"]
                or not row["is_purchasable"]
            ):
                continue
            p = row["prices"]
            need(
                type(p) is dict
                and p["currency_code"] == "KRW"
                and type(p["currency_minor_unit"]) is int
                and p["currency_minor_unit"] == 0
            )
            unit = money(p["price"])
            regular = money(p["regular_price"])
            need(
                unit > 0
                and regular > 0
                and (unit < regular) == row["on_sale"]
                and unit <= regular
            )
            if row["on_sale"]:
                need(unit == money(p["sale_price"]))
            out.append({"sku": sku, "unit": unit, "on_sale": row["on_sale"]})
        return sorted(out, key=lambda row: row["sku"])
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Hold this product snapshot") from exc

"""Opt-in conversion of Korean, KRW, simple WooCommerce products with known delivered costs."""

import re

from . import offerwatch_renew_connect as src

need = src.need


def local(s):
    m = re.fullmatch(
        r"(20[0-9]{2}-[0-9]{2}-[0-9]{2}) ([0-9]{1,2}):([0-9]{2}:[0-9]{2})", s
    )
    need(m, "time")
    return f"{m[1]}T{int(m[2]):02d}:{m[3]}+09:00"


def convert(raw, krw_fee):
    need(type(krw_fee) is int and 0 <= krw_fee < 10**9, "fee")
    need(type(raw) is bytes and 0 < len(raw) <= src.MAX_BYTES)
    txt = raw.decode("utf-8-sig")
    need("\x00" not in txt)
    it = src.source.records(txt)
    head = next(it, [])
    required = {
        "ID",
        "Type",
        "SKU",
        "Published",
        "Visibility in catalog",
        "Date sale price starts",
        "Date sale price ends",
        "Tax status",
        "In stock?",
        "Backorders allowed?",
        "Sale price",
        "Regular price",
        "Shipping class",
    }
    need(len(head) == len(set(head)) and required <= set(head), "columns")
    output = [
        "id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping"
    ]
    nums = set()
    for i, cells in enumerate(it):
        need(i < src.MAX_ROWS and len(cells) == len(head))
        row = dict(zip(head, cells, strict=True))
        need(
            row["Type"] in ("simple", "simple, virtual")
            and row["Published"] == "1"
            and row["Visibility in catalog"] == "visible",
            "type",
        )
        need(
            row["ID"] not in nums
            and re.fullmatch("[1-9][0-9]*", row["ID"])
            and src.ID.fullmatch(row["SKU"]),
            "id",
        )
        nums.add(row["ID"])
        need(
            row["In stock?"] in ("0", "1") and row["Backorders allowed?"] == "0",
            "stock",
        )
        need(row["Tax status"] == "none" and not row["Shipping class"], "fee")
        price = row["Regular price"] + " KRW"
        sale = row["Sale price"]
        begin, end = row["Date sale price starts"], row["Date sale price ends"]
        need(bool(begin) == bool(end) and (not begin or sale), "time")
        stamp = (local(begin) + "/" + local(end)) if begin else ""
        need(
            all(
                re.fullmatch("[0-9]+([.]0{1,2})?", s)
                for s in [row["Regular price"], sale or "0"]
            ),
            "price",
        )
        stock = "in_stock" if row["In stock?"] == "1" else "out_of_stock"
        fee = 0 if row["Type"] == "simple, virtual" else krw_fee
        output.append(
            "\t".join(
                (
                    row["SKU"],
                    price,
                    sale + " KRW" if sale else "",
                    stamp,
                    stock,
                    f"KR:::{fee} KRW",
                )
            )
        )
    data = ("\n".join(output) + "\n").encode()
    src.feed(data)
    return data

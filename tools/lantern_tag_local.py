"""Strict offline reader for the exact OfferWatch Tag 0.1.0 one-item HTML card."""

import argparse
import json
import re
from pathlib import Path

MONEY = r"(?:0|[1-9][0-9]{0,11})"
HEAD = '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>배송비 확인</title></head><body>\n'
PREFIX = "국내 일반 배송 · 비회원 한 개 기준 · "


def check(ok):
    if not ok:
        raise ValueError("Expected a matching one-item delivery card and current cart")


def note(sku, fee, threshold):
    visible = f"{fee:,}원" if fee else "무료"
    label = f"{threshold:,}원 이상 주문 시 " if threshold else ""
    return (
        f'<p class="ow-delivery">{PREFIX}{label}'
        f'<span class="ow-shipping" data-krw="{fee}" data-sku="{sku}">{visible}</span></p>'
    )


def read_card(raw, sku):
    check(type(raw) is bytes and 0 < len(raw) <= 1024)
    check(
        type(sku) is str
        and sku != "0"
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", sku)
    )
    text = raw.decode("utf-8")
    money = re.findall(rf'data-krw="({MONEY})"', text)
    check(len(money) == 2)
    unit, fee = map(int, money)
    total = unit + fee
    check(unit > 0 and total <= 999999999999)
    minimum = re.findall(r"([0-9,]{1,16})원 이상 주문 시 ", text)
    threshold = int(minimum[0].replace(",", "")) if minimum else None
    check(threshold is None or (fee == 0 and 0 < threshold <= unit))
    expected = (
        HEAD + f"<h1>{sku}</h1>\n"
        f'<p>상품가 <span class="ow-unit" data-krw="{unit}">{unit:,}원</span></p>\n'
        + note(sku, fee, threshold)
        + f"<p>예상 합계 {total:,}원 · 결제 전 다시 확인하세요.</p>\n"
        "</body></html>\n"
    )
    check(text == expected)
    return {"sku": sku, "unit": unit, "shipping": fee, "total": total}


def assess(raw, sku, budget, cart=None):
    """A saved-page rehearsal. Freshness, subscription and identity belong to the host."""
    check(type(budget) is int and 0 < budget <= 999999999999)
    price = read_card(raw, sku)
    if cart is not None:
        check(type(cart) is dict)
        expect = dict(
            price, currency="KRW", quantity=1, tax=0, fee=0, decimals=0, status="added"
        )
        check(cart.keys() == expect.keys())
        check(all(type(cart[k]) is type(v) and cart[k] == v for k, v in expect.items()))
    action = (
        "over"
        if price["total"] > budget
        else "matches"
        if cart is not None
        else "check_cart"
    )
    return dict(price, action=action)


def fields(value, names):
    check(type(value) is dict and set(value) == set(names.split()))


def receipt(record):
    """Accept the minimised local Store API receipt, with no buyer data."""
    fields(
        record,
        "address_matches errors has_calculated_shipping id needs_shipping packages quantity sku totals unit",
    )
    check(record["address_matches"] is True and record["needs_shipping"] is True)
    check(record["has_calculated_shipping"] is True and record["errors"] == [])
    check(type(record["sku"]) is str and type(record["id"]) is int and record["id"] > 0)
    check(type(record["quantity"]) is int and record["quantity"] == 1)
    packages = record["packages"]
    check(type(packages) is list and len(packages) == 1)
    fields(packages[0], "id rates")
    check(type(packages[0]["id"]) is int and packages[0]["id"] == 0)
    rates = packages[0]["rates"]
    check(type(rates) is list and len(rates) == 1)
    rate = rates[0]
    fields(
        rate, "currency_code currency_minor_unit method_id price rate_id selected taxes"
    )
    check(rate["selected"] is True and rate["taxes"] == "0")
    method = rate["method_id"]
    check(method in ("free_shipping", "flat_rate") and type(rate["rate_id"]) is str)
    check(re.fullmatch(method + r":[1-9][0-9]{0,11}", rate["rate_id"]))
    totals = record["totals"]
    fields(
        totals,
        "currency_code currency_minor_unit total_fees total_price total_shipping total_tax",
    )
    for row in (rate, totals):
        check(
            row["currency_code"] == "KRW"
            and type(row["currency_minor_unit"]) is int
            and row["currency_minor_unit"] == 0
        )
    check(totals["total_tax"] == totals["total_fees"] == "0")
    check(totals["total_shipping"] == rate["price"])
    values = [record["unit"], rate["price"], totals["total_price"]]
    check(all(type(v) is str and re.fullmatch(MONEY, v) for v in values))
    unit, fee, total = map(int, values)
    check(unit > 0 and unit + fee == total and (method == "flat_rate" or fee == 0))
    return {
        "sku": record["sku"],
        "unit": unit,
        "shipping": fee,
        "total": total,
        "currency": "KRW",
        "decimals": 0,
        "tax": 0,
        "fee": 0,
        "quantity": 1,
        "status": "added",
    }


def source(path):
    check(not path.is_symlink() and path.is_file())
    with path.open("rb") as fp:
        data = fp.read(1025)
    check(len(data) <= 1024)
    return data


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("card", type=Path)
    p.add_argument("sku")
    p.add_argument("budget", type=int)
    p.add_argument("--cart", type=Path)
    args = p.parse_args()
    try:
        cart = None
        if args.cart:
            cart = json.loads(source(args.cart).decode(), object_pairs_hook=unique)
            cart = receipt(cart)
        print(json.dumps(assess(source(args.card), args.sku, args.budget, cart)))
    except (ValueError, OSError, RecursionError):
        p.error(
            "Hold. Check the exact page, approved SKU, quantity, currency, amount and shipping."
        )


if __name__ == "__main__":
    main()

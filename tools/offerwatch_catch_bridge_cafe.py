"""Offline Cafe24 Admin response reader for one public KRW mobile web snapshot."""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

VERSION = "2026-09-01"
MAX_BYTES = 6_000_000
MAX_ROWS = 100
CONFIRM = {
    "same_mall",
    "public_codes_and_prices",
    "stable_episodes",
    "current_at_observation",
    "guest_single_item_no_stack",
    "exclusive_end",
}


class Invalid(ValueError):
    """Fixed diagnostics must never include input values or file names."""


class NumericText(str):
    """A JSON decimal keeps its literal form but cannot stand in for a public ID."""


def need(ok, message="입력 형식이나 필수 항목을 확인하세요."):
    if not ok:
        raise Invalid(message)


def unique(pairs):
    obj = {}
    for k, v in pairs:
        need(k not in obj, "중복 JSON 키가 있습니다.")
        obj[k] = v
    return obj


def invalid_number(_):
    raise Invalid("JSON 숫자를 확인하세요.")


def parse(raw):
    need(0 < len(raw) <= MAX_BYTES)
    # Preserve money exactly. Reject exponent notation in selected numeric fields.
    return json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=unique,
        parse_float=NumericText,
        parse_constant=invalid_number,
    )


def code(s):
    need(type(s) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", s))
    return s


def number(n):
    need(type(n) is int and 1 <= n < 2**53)
    return n


def hundredths(s):
    need(type(s) in (str, int, NumericText))
    need(re.fullmatch(r"[1-9][0-9]{0,11}(?:\.[0-9]{1,2})?|0\.[0-9]{1,2}", str(s)))
    a, _, b = str(s).partition(".")
    return number(int(a) * 100 + int(b.ljust(2, "0")))


def won(s):
    value, fraction = divmod(hundredths(s), 100)
    need(fraction == 0, "원 단위 정수 금액이 필요합니다.")
    return value


def epoch(s):
    msg = "시작·종료·관측 시각과 UTC 오프셋을 확인하세요."
    need(
        type(s) is str
        and re.fullmatch(
            r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))",
            s,
            re.ASCII,
        )
        and not s.endswith("-00:00"),
        msg,
    )
    try:
        return int(datetime.fromisoformat(s).timestamp())
    except ValueError:
        raise Invalid(msg) from None


def rows(xs):
    need(type(xs) is list and 1 <= len(xs) <= MAX_ROWS)
    return xs


def index(rows_in, key, label):
    out = {}
    for item in rows(rows_in):
        need(type(item) is dict and set(item) == {key, label})
        n = number(item[key])
        value = code(item[label])
        need(
            n not in out and value not in out.values(), "번호나 공개 코드가 중복됩니다."
        )
        out[n] = value
    return out


def no_list(item, key):
    need(item.get(key) in (None, []), "추가 제한이나 회원 조건이 있습니다.")


def scope(record, shop, numbers):
    need(number(record["shop_no"]) == shop, "상점 번호가 일치하지 않습니다.")
    need(
        record["benefit_division"] == "D"
        and record["benefit_type"] == "DP"
        and record["use_benefit_period"] == "T"
        and record["use_benefit"] in ("T", "F"),
        "기간할인과 진행 상태를 확인하세요.",
    )
    devices = record["platform_types"]
    need(
        type(devices) is list
        and "M" in devices
        and len(devices) == len(set(devices))
        and set(devices) <= {"P", "M", "A"}
        and record["use_group_binding"] == "A"
        and record["use_except_category"] == "F",
        "모바일 웹에서 일반 고객에게 공개된 할인만 지원합니다.",
    )
    no_list(record, "customer_group_list")
    rule = record["period_sale"]
    # The example uses an object, whereas the response schema describes an array.
    if type(rule) is list:
        need(len(rule) == 1)
        rule = rule[0]
    need(type(rule) is dict)
    for other in (
        "fixed_sale",
        "repurchase_sale",
        "bulk_purchase_sale",
        "member_sale",
        "new_product_sale",
        "shipping_fee_sale",
        "gift",
        "gift_product_bundle",
    ):
        no_list(record, other)
    no_list(rule, "add_category_list")
    no_list(rule, "except_category_list")
    kind = record["product_binding_type"]
    if kind == "A":
        no_list(rule, "product_list")
        return set(numbers), rule
    need(kind == "P", "전체 상품 또는 특정 상품 적용만 지원합니다.")
    chosen = set()
    for item in rows(rule["product_list"]):
        if type(item) is str and re.fullmatch("[1-9][0-9]{0,15}", item):
            item = int(item)
        n = number(item)
        need(n not in chosen)
        chosen.add(n)
    return chosen.intersection(numbers), rule


def discounted(rule, base):
    """Accept only prices independent of rounding, stacking or order quantity."""
    quantity = rule.get("discount_purchasing_quantity")
    if rule["discount_value_unit"] == "W":
        need(quantity == "F")
        return number(base - won(rule["discount_value"]))
    need(rule["discount_value_unit"] == "P" and quantity in ("F", None))
    scale = hundredths(rule["discount_value"])
    need(scale < 10_000 and rule["discount_truncation_method"] in ("L", "U", "C"))
    unit = {"F": 1, "B": 1, "C": 1, "O": 1, "T": 10, "M": 100, "H": 1000}
    step = unit[rule["discount_truncation_unit"]]
    need(
        base * scale % (10_000 * step) == 0, "절사나 반올림이 필요한 할인은 보류합니다."
    )
    return base - base * scale // 10_000


def offer(product, sku, campaign, shop, at):
    episode, begin, end, running, rule = campaign
    need(number(product["shop_no"]) == shop, "상점 번호가 일치하지 않습니다.")
    need(
        product["buy_limit_type"] == "F"
        and product["exposure_limit_type"] == "A"
        and number(product["buy_unit"]) == number(product["minimum_quantity"]) == 1
        and product.get("adult_certification", "F") == "F"
        and product.get("repurchase_restriction", "F") == "F"
        and product.get("single_purchase_restriction", "F") == "F"
        and product.get("set_product_type") in (None, "")
        and product.get("price_content") in (None, ""),
        "공개된 단품 1개의 구매 조건을 확인하세요.",
    )
    for field in ("buy_member_id_list", "buy_group_list", "exposure_group_list"):
        no_list(product, field)
    for key in ("display", "selling", "sold_out"):
        need(product[key] in ("T", "F"))
    active = (
        running
        and begin <= at < end
        and product["display"] == product["selling"] == "T"
        and product["sold_out"] == "F"
    )
    base = won(product["price"])
    price = won(product["discountprice"]["mobile_discount_price"])
    expected = discounted(rule, base)
    need(
        price in (expected, base) and (not active or price == expected),
        "모바일 가격과 기간할인 계산이 다릅니다. 갱신 여부를 확인하세요.",
    )
    return {
        "sku": sku,
        "episode": episode,
        "start": begin,
        "end": end,
        "price": price,
        "active": active,
    }


def convert(data):
    """Validate all selected products before returning any public candidate."""
    try:
        need(type(data) is dict and set(data) == {"seller", "products", "benefits"})
        seller = data["seller"]
        need(
            set(seller)
            == {
                "store",
                "shop_no",
                "api_version",
                "at",
                "channel",
                "currency",
                "campaigns",
                "items",
                "confirmed",
            }
        )
        need(
            seller["api_version"] == VERSION
            and seller["channel"] == "mobile"
            and seller["currency"] == "KRW",
            "지원 버전의 모바일 웹 원화 자료를 입력하세요.",
        )
        flags = seller["confirmed"]
        need(
            type(flags) is dict
            and set(flags) == CONFIRM
            and all(v is True for v in flags.values()),
            "매장 확인 항목을 모두 검토해야 합니다.",
        )
        store, shop, at = (
            code(seller["store"]),
            number(seller["shop_no"]),
            epoch(seller["at"]),
        )
        skus = index(seller["items"], "product_no", "sku")
        episodes = index(seller["campaigns"], "benefit_no", "episode")
        by_product = {}
        for packet in rows(data["benefits"]):
            benefit = packet["benefit"]
            n = number(benefit["benefit_no"])
            need(n in episodes, "혜택 번호가 누락되거나 중복됩니다.")
            episode = episodes.pop(n)
            targets, rule = scope(benefit, shop, skus)
            need(
                targets and targets.isdisjoint(by_product),
                "대상 상품이 없거나 혜택이 겹칩니다.",
            )
            begin, end = (
                epoch(benefit["benefit_start_date"]),
                epoch(benefit["benefit_end_date"]),
            )
            need(begin < end)
            for product_no in targets:
                by_product[product_no] = (
                    episode,
                    begin,
                    end,
                    benefit["use_benefit"] == "T",
                    rule,
                )
        need(
            not episodes and by_product.keys() == skus.keys(),
            "혜택과 상품 연결을 확인하세요.",
        )
        offers = []
        for product in rows(data["products"]["products"]):
            n = number(product["product_no"])
            need(n in skus, "상품 번호가 누락되거나 중복됩니다.")
            offers.append(offer(product, skus.pop(n), by_product[n], shop, at))
        need(not skus, "상품 응답이 일부 누락되었습니다.")
        return {
            "version": 1,
            "store": store,
            "channel": "mobile",
            "currency": "KRW",
            "at": at,
            "offers": sorted(offers, key=lambda row: row["sku"]),
        }
    except (KeyError, TypeError, IndexError):
        raise Invalid("상품 목록과 혜택 상세의 필수 필드를 확인하세요.") from None


def sample():
    seller = {
        "store": "shop1",
        "shop_no": 1,
        "api_version": VERSION,
        "at": "2026-05-02T12:00:00+09:00",
        "channel": "mobile",
        "currency": "KRW",
        "confirmed": dict.fromkeys(sorted(CONFIRM), True),
        "campaigns": [{"benefit_no": 3, "episode": "E1"}],
        "items": [{"product_no": 17, "sku": "P1"}, {"product_no": 25, "sku": "P2"}],
    }
    products = [
        {
            "shop_no": 1,
            "product_no": n,
            "price": price,
            "display": "T",
            "selling": "T",
            "sold_out": "F",
            "buy_limit_type": "F",
            "exposure_limit_type": "A",
            "buy_unit": 1,
            "minimum_quantity": 1,
            "discountprice": {
                "pc_discount_price": str(price) + ".00",
                "mobile_discount_price": str(price * 9 // 10) + ".00",
            },
        }
        for n, price in [(17, 110000), (25, 80000)]
    ]
    benefit = {
        "shop_no": 1,
        "benefit_no": 3,
        "use_benefit": "T",
        "benefit_division": "D",
        "benefit_type": "DP",
        "use_benefit_period": "T",
        "benefit_start_date": "2026-05-02T09:00:00+09:00",
        "benefit_end_date": "2026-05-02T18:00:00+09:00",
        "platform_types": ["M"],
        "use_group_binding": "A",
        "product_binding_type": "P",
        "use_except_category": "F",
        "period_sale": {
            "product_list": [17, 25],
            "discount_purchasing_quantity": None,
            "discount_value": "10.00",
            "discount_value_unit": "P",
            "discount_truncation_unit": "O",
            "discount_truncation_method": "U",
        },
    }
    return {
        "seller": seller,
        "products": {"products": products},
        "benefits": [{"benefit": benefit}],
    }


def demo():
    return convert(sample())


def command(args):
    if args == ["demo"]:
        return demo()
    if args == ["template"]:
        return {
            "store": "",
            "shop_no": None,
            "api_version": VERSION,
            "at": "",
            "channel": "mobile",
            "currency": "KRW",
            "confirmed": dict.fromkeys(sorted(CONFIRM), False),
            "campaigns": [{"benefit_no": None, "episode": ""}],
            "items": [{"product_no": None, "sku": ""}],
        }
    if args and args[0] == "sample":
        data = sample()
        if len(args) == 1:
            return data
        if args[1:] == ["benefit"]:
            return data["benefits"][0]
        if len(args) == 2 and args[1] in ("seller", "products"):
            return data[args[1]]
    if args and args[0] == "convert":
        if len(args) == 1:
            return convert(parse(sys.stdin.buffer.read(MAX_BYTES + 1)))
        need(len(args) == 2 or 4 <= len(args) <= MAX_ROWS + 3)
        budget = MAX_BYTES
        inputs = []
        for name in args[1:]:
            file = Path(name)
            need(file.is_file())
            with file.open("rb") as f:
                raw = f.read(budget + 1)
            budget -= len(raw)
            need(budget >= 0, "입력 파일 합계가 6MB를 초과합니다.")
            inputs.append(parse(raw))
        if len(inputs) == 1:
            return convert(inputs[0])
        return convert(
            {"seller": inputs[0], "products": inputs[1], "benefits": inputs[2:]}
        )
    raise Invalid(
        "demo | template | sample [seller|products|benefit] | convert [bundle | seller products benefit ...]"
    )


if __name__ == "__main__":
    try:
        result = command(sys.argv[1:])
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Invalid as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    except (OSError, ValueError, RecursionError, OverflowError):
        print("UTF-8 로컬 JSON 파일과 크기를 확인하세요.", file=sys.stderr)
        sys.exit(2)

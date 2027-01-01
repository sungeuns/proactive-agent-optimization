"""Offline guest checkout. Both evidence paths use synthetic responses."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern import blend as shop
from tools.lantern_cart import Watch
from tools.lantern_desk import decide

LINES = ((51, "TEA-51", 2), (52, "TEA-52", 1))
POLICY = Watch(
    51,
    "TEA-51",
    shop.SALE.code.lower(),
    "KR",
    "",
    "04524",
    297700,
    shop.NOW // 1000,
    shop.END,
)
START = shop.NOW + 2000
CHECKED = START + 20  # Synthetic time of the cart read or merchant recalculation.
LABELS = {
    "within": "예산 이내",
    "over": "예산 초과",
    "recheck": "다시 확인",
    "withdrawn": "동의 없음",
}


def snapshot(limit, *, short=False):
    """A new response each time. Zero means the shop lifts the coupon cap."""
    lines = ((51, "TEA-51", 1), LINES[1]) if short else LINES
    _, _, _, cart = shop.quote(lines, POLICY.coupon, limit)
    for item in cart["items"]:
        reduced = short and item["id"] == 51
        item["quantity_limits"] = {
            "minimum": 1,
            "maximum": 1 if reduced else 3,
            "multiple_of": 1,
            "editable": True,
        }
        item["low_stock_remaining"] = 1 if reduced else None
    return cart


def sample(route, limit=0, *, short=False):
    """Trusted host inputs for one synthetic run, with epoch times in ms."""
    if route not in ("cart", "proof"):
        raise ValueError("Unknown checkout path")
    request = "R00001" if route == "proof" else None
    return {
        "policy": POLICY,
        "lines": LINES,
        "cart": snapshot(limit, short=short),
        "preview": [0, "checkout-draft", "", "0", None],
        "proof": {"mode": "guest-total-v1", "request": request, "stamp": CHECKED}
        if request
        else None,
        "request": request,
        "earlier": snapshot(limit, short=short) if route == "cart" else None,
        "start": START,
        "finish": START + 40,
        "now": START + 50,
        "permitted": True,
        "same_guest": True,
    }


def describe(inputs):
    state, total = decide(**inputs)
    if total is None:
        return LABELS[state]
    return f"확인 시점 +{CHECKED - START}ms · {LABELS[state]} · {total:,}원"


def main():
    print("TEA-51 2개 + TEA-52 1개 · 무료배송 · 예산 297,700원")
    for route, title in (
        ("cart", "장바구니 먼저 확인"),
        ("proof", "매장 재계산 응답 확인"),
    ):
        print(f"\n{title}")
        print("세 개 할인 |", describe(sample(route)))
        print("두 개만 할인 |", describe(sample(route, 2)))
        print("TEA-51 재고 한 개 |", describe(sample(route, short=True)))
        print("동의 철회 |", describe(dict(sample(route), permitted=False)))
    print(
        "\n결제 조회만 있고 재계산 근거가 없을 때 |",
        describe(dict(sample("cart"), earlier=None)),
    )
    print("장바구니 확인 직후 한도가 줄고 결제 조회에 지난 합계가 남은 경우")
    print("두 응답이 일치해도", describe(sample("cart")))
    changed = int(snapshot(2)["totals"]["total_price"])
    print(f"이때 매장이 새로 계산한 금액은 {changed:,}원입니다.")
    print("모두 가상 응답입니다. 외부 조회, 알림 발송, 재고 예약과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

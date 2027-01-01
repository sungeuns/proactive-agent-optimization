"""Run with python3 -I -B examples/lantern/tide.py. All inputs are synthetic."""

import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from tests.test_lantern_tide_pair import cart
from tools import lantern_tide as tide
from tools.lantern_flock import Plan

PRICES = {1: 104200, 51: 104200, 52: 110000}
OPTIONS = tuple(replace(RULE, item=i, sku=f"TEA-{i}", ceiling=120000) for i in (51, 52))


def page(mode, before_coupon, *, enrolled):
    # Only TEA-1 has the coupon at enrollment. The shipping rule also changes.
    audit = {
        "code": SALE.code,
        "end": SALE.end,
        "discount": 10000,
        "items": [[i, f"TEA-{i}", p] for i, p in PRICES.items()],
        "members": [1] if enrolled else list(PRICES),
        "zones": {
            country: {"minimum": 100000, "fee": 15000, "before_coupon": basis}
            for country, basis in (("KR", before_coupon), ("JP", False))
        },
    }
    return snapshot(tide.render(tide.terms(audit, mode), mode, public=True))


def exercise(mode, intent, before_coupon):
    request = tide.Request(Plan(PAGE, OPTIONS, mode == "json", 1), mode, intent)
    now = NOW
    response = page(mode, not before_coupon, enrolled=True)
    reads, guests = [], []

    def fetch(path):
        assert path == PAGE.path()
        reads.append(path)
        return response

    def quote(option, code):
        assert option in OPTIONS and code == SALE.code.lower() and not guests
        guests.append(option.sku)
        watch = option.watch(code, SALE.end)
        price = PRICES[option.item]
        basis = price if before_coupon else price - 10000
        old = cart(watch, price, 0, 0)
        new = cart(watch, price, 10000, 0 if basis >= 100000 else 15000)
        return PAGE.merchant, True, old, new

    config = {"clock": lambda: now, "permitted": lambda r: r == request, "fetch": fetch}
    with TemporaryDirectory() as folder:
        dbfile = Path(folder) / "grant.sqlite"
        with closing(sqlite3.connect(dbfile)) as db:
            tide.enroll(db, request, **config)

        response = page(mode, before_coupon, enrolled=False)
        now += 1000
        with closing(sqlite3.connect(dbfile)) as db:
            status, candidate = tide.wake(db, request, read_cart=quote, **config)

        # Independent expected results for the fixed prices and one-cart budget.
        if before_coupon:
            expected = ("TEA-51", 104200, 94200)
        elif intent == "coupon":
            expected = ("TEA-51", 104200, 109200)
        elif mode == "price":
            expected = None
        else:
            expected = ("TEA-52", 110000, 100000)
        if expected:
            sku, old, new = expected
            assert (status, candidate) == (
                "ready",
                {
                    "sku": sku,
                    "without": old,
                    "krw": new,
                    "coupon": SALE.code,
                    "until": SALE.end * 1000,
                },
            )
            assert guests == [sku] and len(reads) == 3
        else:
            assert (status, candidate) == ("rejected", None)
            assert guests == ["TEA-51"] and len(reads) == 2

        used = (len(reads), len(guests))
        now += 1000
        with closing(sqlite3.connect(dbfile)) as db:
            repeat = tide.wake(db, request, read_cart=quote, **config)
        assert repeat == ("spent" if expected else "closed", None)
        assert used == (len(reads), len(guests))
    return guests[0], candidate


def main():
    print("가상 매장 · 한국 배송 · TEA-51 우선, 다음은 TEA-52 · 총액 상한 120,000원")
    print(
        "두 상품에 10,000원 쿠폰이 생겼습니다. 한 번만 장바구니를 확인할 수 있습니다."
    )
    print("무료배송 기준은 100,000원이고 미달 시 배송비는 15,000원입니다.")
    print("coupon은 쿠폰 적용, save는 배송비를 포함한 실제 절약을 요청합니다.")
    print("price는 무료배송 판정 시점을 생략하고 html과 json은 명시합니다.")
    print()
    print(
        "무료배송 판정 | 요청   | 본문  | 카트   | 후보   | 쿠폰 전 → 쿠폰 후 (배송 포함)"
    )
    for early in (True, False):
        basis = "쿠폰 적용 전" if early else "쿠폰 적용 후"
        for intent in ("coupon", "save"):
            for mode in tide.MODES:
                item, candidate = exercise(mode, intent, early)
                if candidate:
                    a, b = candidate["without"], candidate["krw"]
                    result = f"{candidate['sku']} | {a:,}원 → {b:,}원 ({b - a:+,}원)"
                else:
                    result = "없음   | 총액 상승으로 보류"
                print(f"{basis} | {intent:6} | {mode:5} | {item} | {result}")
    print()
    print(
        "12개 조건 검증 완료 · 각 1회 카트 확인 · 재시작 후 추가 조회와 중복 후보 0건"
    )
    print("합성 데이터만 사용했습니다. 실제 알림 발송과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

"""Offline coupon changes. Run python3 -I -B examples/lantern/turn.py."""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern import duet as shop
from examples.lantern.board import NOW, PAGE, SALE
from tools import lantern_duet as duet
from tools import lantern_turn as turn

# Ordered alternatives and ceilings belong to the device. Product membership
# and the public coupon code are identical for every read in every scenario.
MIX = (duet.Basket((1, 1), 200000),)
THREE = (duet.Basket((3, 0), 300000),)
PREFER = (duet.Basket((2, 1), 300000), duet.Basket((3, 0), 303000))


def exercise(mode, event, choices):
    """Two wake-ups, then a replay, with a fresh SQLite connection each time."""
    grant = turn.Grant(shop.request(mode, choices), event, 2)
    scope, limit = ("same", 2) if choices == MIX else ("pool", 2)
    now = NOW
    reads, guests = [], []

    def fetch(path):
        assert path == PAGE.path()
        reads.append(path)
        return shop.page(mode, scope, limit, True)

    def read_cart(lines, code):
        assert not guests
        guests.append(lines)
        return shop.quote(lines, code, scope, limit)

    config = {"clock": lambda: now, "permitted": lambda g: g == grant, "fetch": fetch}
    with TemporaryDirectory() as folder:
        file = Path(folder) / "turn.db"

        def wake():
            with closing(sqlite3.connect(file)) as db:
                return turn.wake(db, grant, read_cart=read_cart, **config)

        with closing(sqlite3.connect(file)) as db:
            turn.enroll(db, grant, **config)
        now += 1000
        first = wake()
        assert first == ("unchanged", None) and not guests
        now += 1000
        if choices == MIX:
            scope = "pool"
        else:
            limit = 0
        state, result = wake()
        if event == "targets":
            assert (state, result) == ("unchanged", None) and not guests
        else:
            assert state == "ready" and len(guests) == 1
            assert result == {
                "sku": {
                    MIX: "TEA-51×1 + TEA-52×1",
                    THREE: "TEA-51×3",
                    PREFER: "TEA-51×2 + TEA-52×1",
                }[choices],
                "coupon": SALE.code,
                "without": 208400 if choices == MIX else 312600,
                "krw": 198400 if choices == MIX else 297600,
                "until": shop.END * 1000,
            }
        counts = len(reads), len(guests)
        now += 1000
        replay = wake()
        assert replay == ("spent" if result else "closed", None)
        assert counts == (len(reads), len(guests))
    return result, len(reads) - 1, len(guests)


def main():
    print("가상 매장 · 같은 쿠폰과 대상 상품 · 무료배송 · 개당 104,200원")
    print(
        "2개부터 개당 5,000원 할인. 첫 복귀에서는 조건이 같아 장바구니를 열지 않습니다."
    )
    print("두 번째 복귀에서 조건이 바뀝니다. 조회 횟수는 등록 이후부터 셉니다.")
    for label, event, choices in (
        ("혼합 허용 · 상품 추가만 확인", "targets", MIX),
        ("혼합 허용 · 두 종류 하나씩 처음 20만 원 이내", "first", MIX),
        ("할인 수량 제한 해제 · 3개가 처음 30만 원 이내", "first", THREE),
        (
            "할인 수량 제한 해제 · 같은 종류 3개보다 선호하는 조합이 30만 원 이내",
            "better",
            PREFER,
        ),
    ):
        print(f"\n{label}")
        for mode in ("html", "json"):
            item, reads, carts = exercise(mode, event, choices)
            text = "후보 없음"
            if item:
                text = f"{item['sku']} · {item['without']:,}원 → {item['krw']:,}원"
            print(f"{mode.upper()} | {text} | 공지 조회 {reads}회 · 장바구니 {carts}회")
    print("\n재시작 후 중복 후보 0건. 외부 조회, 실제 발송과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

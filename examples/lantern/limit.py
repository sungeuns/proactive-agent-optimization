"""Offline comparison of one changed coupon and two kinds of stale notices."""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern import blend as shop
from examples.lantern.board import NOW, PAGE, snapshot
from tools import lantern_blend as agent
from tools import lantern_limit as notice
from tools.lantern_cart import need

COPY = {
    2: "이 쿠폰으로는 한 주문당 최대 두 개를 할인합니다.",
    0: "주문당 대상 상품 전체를 할인해 드립니다.",
}
FLAVORS = (51, 52)
BUDGET = 297700


def bulletin(cap, mode):
    """The approval flag is a fixture. This returns a string and never posts it."""
    need(mode in ("rules", "marker", "fixed"))
    return notice.publish(
        shop.terms("html", cap, ids=FLAVORS),
        text=None if mode == "fixed" else COPY[cap],
        marked=mode == "marker",
        approved=True,
    )


def exercise(mode, rollback=None):
    """Compare the reader's candidate and the actual synthetic price after a quote."""
    need(rollback is None or (mode == "marker" and rollback in ("text", "stale")))
    grant = shop.grant("html", "first", order=FLAVORS, ceiling=BUDGET, wakes=1)
    now = NOW
    html = bulletin(2, mode)
    reads = carts = 0
    # Independent reference for the chosen two TEA-51 and one TEA-52.
    base = 2 * shop.price(51) + shop.price(52)
    final_price = base - 3 * 5000

    def fetch(path):
        nonlocal reads
        need(path == PAGE.path())
        reads += 1
        return snapshot(html)

    def guest(lines, code):
        nonlocal carts, html, final_price
        need(carts == 0)
        carts += 1
        response = shop.quote(lines, code, 0)
        if rollback:
            # The merchant has just restored the two-item cap. In the stale
            # case both the text and attribute still describe the old offer.
            final_price = base - 2 * 5000
            if rollback == "text":
                html = html.replace(COPY[0], COPY[2])
        return response

    def settings():
        return {
            "clock": lambda: now,
            "permitted": lambda g: g == grant,
            "fetch": notice.adapt(PAGE, mode, fetch),
        }

    with TemporaryDirectory() as folder:
        file = Path(folder) / "limit.db"
        with closing(sqlite3.connect(file)) as db:
            agent.enroll(db, grant, **settings())

        def wake():
            with closing(sqlite3.connect(file)) as db:
                return agent.wake(db, grant, read_cart=guest, **settings())

        now += 1000
        html = bulletin(0, mode)
        status, item = wake()
        calls = reads, carts
        now += 1000
        again, duplicate = wake()
        need(duplicate is None and calls == (reads, carts))
    return status, item, final_price, reads, carts, again


def main():
    print("가상 매장 · 두 맛을 섞어 세 개 · 배송 포함 예산 297,700원")
    print("등록 때 두 개까지 할인되던 쿠폰이 복귀 시 전부 할인으로 바뀝니다.")
    for mode, label in (
        ("rules", "일반 문구"),
        ("marker", "같은 문구에 속성 추가"),
        ("fixed", "고정 문구"),
    ):
        _, item, final, reads, carts, _ = exercise(mode)
        need(item is not None and item["krw"] == final)
        print(
            f"{label} | {item['sku']} · {final:,}원 | 등록 포함 공지 {reads}회 · 카트 {carts}회"
        )
    print("\n카트 확인 직후 판매자가 할인 한도를 다시 두 개로 바꾸면")
    _, held, _, _, _, _ = exercise("marker", "text")
    need(held is None)
    print("문구만 갱신 | 속성이 그대로여도 본문 변경을 감지해 보류합니다.")
    _, stale, actual, _, _, _ = exercise("marker", "stale")
    print(
        f"문구와 속성 모두 과거 값 | 잘못된 후보 {stale['krw']:,}원 · 실제 {actual:,}원"
    )
    print(
        "같은 공지를 다시 읽어도 이 변경은 알 수 없습니다. 매장 원본과 대조해야 합니다."
    )
    print("재호출 시 추가 조회와 카트 0회 · 실제 게시, 발송, 주문 없음")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

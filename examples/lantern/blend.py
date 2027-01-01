"""Two units of one approved flavor plus one of another, entirely offline."""

import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from tests.test_lantern_duet_cart import cart
from tools import lantern_blend as blend
from tools import lantern_duet as duet
from tools.lantern_flock import Plan

IDS = tuple(range(51, 71))
ORDER = IDS[::-1]
END = NOW // 1000 + 30
BUDGETS = {"first": 297700, "better": 302700}


def price(i):
    return 104200 + (i - 51) * 100


def grant(mode, event, *, order=ORDER, ceiling=None, wakes=2):
    ceiling = BUDGETS[event] if ceiling is None else ceiling
    watches = tuple(
        replace(RULE, item=i, sku=f"TEA-{i}", ceiling=ceiling) for i in order
    )
    return blend.Grant(Plan(PAGE, watches, mode == "json", 1), mode, event, wakes)


def terms(mode, limit, *, ids=IDS, members=None, scope="pool"):
    audit = {
        "items": [[i, f"TEA-{i}", price(i)] for i in ids],
        "members": list(ids if members is None else members),
        "code": SALE.code,
        "discount": 5000,
        "scope": scope,
        "limit": limit,
        "end": END,
    }
    return duet.terms(audit, mode)


def page(mode, offer):
    return snapshot(duet.render(offer, mode, public=True))


def quote(lines, code, limit, *, shift=0):
    """Synthetic Store API responses with the same varying prices in both snapshots."""
    assert code == SALE.code.lower()
    first = replace(RULE, item=lines[0][0], sku=lines[0][1])
    w = first.watch(code, END)

    def response(discounts):
        body = cart(w, lines, discounts)
        base = 0
        for row, cut in zip(body["items"], discounts, strict=True):
            unit = price(row["id"]) + shift
            subtotal = unit * row["quantity"]
            row["prices"].update(price=str(unit), regular_price=str(unit))
            row["totals"].update(
                line_subtotal=str(subtotal), line_total=str(subtotal - cut)
            )
            base += subtotal
        body["totals"].update(
            total_items=str(base), total_price=str(base - sum(discounts))
        )
        return body

    # Assign any capped discounts to the dearer units first in this fixture.
    left = limit or 3
    discounts = {}
    for pid, _, n in reversed(lines):
        eligible = min(n, left)
        discounts[pid] = 5000 * eligible
        left -= eligible
    before = response((0, 0))
    after = response(tuple(discounts[i] for i, _, _ in lines))
    return PAGE.merchant, True, before, after


def exercise(mode, event):
    """Reopen a private grant for each wake, including one terminal replay."""
    approved = grant(mode, event)
    now, cap = NOW, 2
    reads, guests = [], []

    def fetch(path):
        assert path == PAGE.path()
        reads.append(path)
        return page(mode, terms(mode, cap))

    def guest(lines, code):
        assert not guests
        guests.append(lines)
        return quote(lines, code, cap)

    config = {
        "clock": lambda: now,
        "permitted": lambda g: g == approved,
        "fetch": fetch,
    }
    with TemporaryDirectory() as folder:
        file = Path(folder) / "blend.db"

        def wake():
            with closing(sqlite3.connect(file)) as db:
                return blend.wake(db, approved, read_cart=guest, **config)

        with closing(sqlite3.connect(file)) as db:
            blend.enroll(db, approved, **config)
        now += 1000
        quiet = wake()
        assert quiet == ("unchanged", None) and not guests
        now += 1000
        cap = 0
        state, item = wake()
        if mode == "scope":
            assert (state, item) == ("unchanged", None) and not guests
        else:
            assert state == "ready" and len(guests) == 1
            assert item == {
                "sku": "TEA-51×2 + TEA-52×1"
                if event == "first"
                else "TEA-64×1 + TEA-70×2",
                "coupon": SALE.code,
                "krw": BUDGETS[event],
                "without": BUDGETS[event] + 15000,
                "until": END * 1000,
            }
        calls = len(reads), len(guests)
        now += 1000
        repeat = wake()
        assert repeat == ("spent" if item else "closed", None)
        assert calls == (len(reads), len(guests))
    return item, len(reads) - 1, len(guests)


def main():
    print("가상 매장 · TEA-51부터 TEA-70까지 20종 · 단가 104,200원부터 100원씩 상승")
    print("한 맛 2개와 다른 맛 1개를 담는 380가지 조합을 모두 승인했습니다.")
    print(
        "두 개 담을 맛을 먼저 고르고 한 개 담을 맛을 고릅니다. 둘 다 70번부터 51번 순입니다."
    )
    print(
        "무료배송 · 개당 5,000원 할인. 첫 복귀 때는 최대 2개, 두 번째 복귀 때는 모두 할인됩니다."
    )
    for event, label in (("first", "처음 예산 충족"), ("better", "더 선호하는 조합")):
        print(f"\n{label} · 예산 {BUDGETS[event]:,}원")
        if event == "better":
            print(
                "등록 때는 TEA-51×2 + TEA-52×1만 가능했습니다. 총액이 같아도 선호 순위가 오르면 확인합니다."
            )
        for mode, name in (
            ("scope", "할인 개수 생략"),
            ("html", "상세 HTML"),
            ("json", "상세 JSON"),
        ):
            item, reads, carts = exercise(mode, event)
            text = "변경 확인 불가"
            if item:
                text = f"{item['sku']} · {item['without']:,}원 → {item['krw']:,}원"
            print(f"{name} | {text} | 등록 후 공지 {reads}회 · 카트 {carts}회")
    print("\n재시작 후 중복 후보 0건. 실제 매장 조회, 발송과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

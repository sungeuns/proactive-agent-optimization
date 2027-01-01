"""Offline demo. Run python3 -I -B examples/lantern/duet.py."""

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
from tools import lantern_duet as duet
from tools.lantern_flock import Plan

END = NOW // 1000 + 24
OPTIONS = tuple(replace(RULE, item=i, sku=f"TEA-{i}", ceiling=303000) for i in (51, 52))
CHOICES = (
    duet.Basket((2, 1), 300000),
    duet.Basket((3, 0), 303000),
    duet.Basket((0, 3), 303000),
)


def request(mode, choices=CHOICES):
    return duet.Request(Plan(PAGE, OPTIONS, mode == "json", 1), mode, choices)


def audit(scope, limit, expanded):
    return {
        "items": [[i, f"TEA-{i}", 104200] for i in (1, 51, 52)],
        "members": [1, 51, 52] if expanded else [1],
        "scope": scope,
        "limit": limit,
        "discount": 5000,
        "code": SALE.code,
        "end": END,
    }


def page(mode, scope, limit, expanded):
    obj = duet.terms(audit(scope, limit, expanded), mode)
    return snapshot(duet.render(obj, mode, public=True))


def quote(lines, code, scope, limit):
    """Synthetic guest, allocating the discount to eligible units in line order."""
    assert code == SALE.code.lower()
    first = next(w for w in OPTIONS if w.item == lines[0][0])
    w = first.watch(code, END)
    before = cart(w, lines, (0,) * len(lines))
    count = sum(n for _, _, n in lines)
    after = None
    if count >= 2 and (scope == "pool" or len(lines) == 1):
        left = limit or count
        cuts = []
        for _, _, n in lines:
            units = min(n, left)
            cuts.append(5000 * units)
            left -= units
        after = cart(w, lines, tuple(cuts))
    return PAGE.merchant, True, before, after


def exercise(mode, scope):
    """Compare one return and one replay after closing each SQLite connection."""
    grant = request(mode)
    now = NOW
    reads, guests = [], []
    response = page(mode, scope, 2, False)

    def fetch(path):
        assert path == PAGE.path()
        reads.append(path)
        return response

    def read_cart(lines, code):
        assert not guests
        guests.append(duet.caption(lines))
        return quote(lines, code, scope, 2)

    config = {"permitted": lambda r: r == grant, "clock": lambda: now, "fetch": fetch}
    with TemporaryDirectory() as folder:
        file = Path(folder) / "request.db"
        with closing(sqlite3.connect(file)) as db:
            duet.enroll(db, grant, **config)
        response = page(mode, scope, 2, True)
        now += 1000
        with closing(sqlite3.connect(file)) as db:
            state, candidate = duet.wake(db, grant, read_cart=read_cart, **config)
        expected = "ready"
        if scope == "pool" and mode in ("brief", "scope"):
            expected = "over_budget"
        elif scope == "same" and mode == "brief":
            expected = "unverified"
        assert state == expected and len(guests) == 1
        if state == "ready":
            assert candidate == {
                "sku": "TEA-51×3",
                "coupon": SALE.code,
                "krw": 302600,
                "without": 312600,
                "until": END * 1000,
            }
        else:
            assert candidate is None
        used = (len(reads), len(guests))
        now += 1000
        with closing(sqlite3.connect(file)) as db:
            repeat = duet.wake(db, grant, read_cart=read_cart, **config)
        assert repeat == ("spent" if candidate else "closed", None)
        assert used == (len(reads), len(guests))
    return guests[0], state, candidate, len(reads) - 1


def main():
    print("가상 매장 · 무료배송 · 개당 104,200원 · 2개부터 개당 5,000원 할인, 최대 2개")
    print("선호 순서는 AAB(300,000원 이하), AAA, BBB(각 303,000원 이하)입니다.")
    print("A는 TEA-51, B는 TEA-52입니다. 한 번만 장바구니를 확인합니다.")
    labels = {
        "brief": "기본 조건",
        "scope": "혼합 여부 추가",
        "html": "상세 HTML",
        "json": "상세 JSON",
    }
    for scope in ("same", "pool"):
        print("\n혼합 금지" if scope == "same" else "\n혼합 허용")
        for mode in duet.MODES:
            checked, state, result, reads = exercise(mode, scope)
            if result:
                text = f"후보 {result['without']:,}원 → {result['krw']:,}원"
            elif state == "over_budget":
                text = "보류 · 302,600원으로 상한 초과"
            else:
                text = "보류 · 혼합 주문에 쿠폰 적용 불가"
            print(f"{labels[mode]} | 복귀 후 공지 {reads}회 | {checked} | {text}")
    print("\n재시작 후 추가 조회와 중복 후보 0건. 실제 발송과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

"""One public observation for 100 independent synthetic approvals. No network."""

import sqlite3
import sys
from contextlib import closing
from email.utils import formatdate
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern import blend as shop
from examples.lantern.board import NOW, PAGE, snapshot
from tools import lantern_wave as wave
from tools.lantern_cart import need


def reply(now, limit):
    offer = shop.terms("json", limit)
    html = shop.duet.render(offer, "json", public=True)
    headers = (
        ("date", formatdate(now // 1000, usegmt=True)),
        ("cache-control", wave.POLICY),
        ("x-offerwatch-public", "wave-v1"),
        ("vary", "Accept-Encoding"),
        ("vary", "Origin"),
    )
    return wave.Reply(
        PAGE.merchant, PAGE.path(), snapshot(html + "\n")[3], headers, True
    )


def exercise(k):
    """The first k people can afford their distinct top pair after the edit."""
    need(type(k) is int and k in (1, 6))
    now, limit = NOW, 2
    lock = Lock()
    reads = []
    carts = set()

    def load(path):
        need(path == PAGE.path())
        with lock:
            reads.append(limit)
        return reply(now, limit)

    def task(i, enroll, get):
        second = 52 + i % 19
        order = (51, second, *(n for n in shop.IDS if n not in (51, second)))
        budget = 297700 + i * 100 if i < k else 297699 - i
        grant = shop.grant("json", "first", order=order, ceiling=budget, wakes=1)
        config = {"clock": lambda: now, "permitted": lambda g: g == grant, "fetch": get}
        path = Path(folder) / f"{i}.db"

        def guest(lines, code):
            with lock:
                need(i not in carts)
                carts.add(i)
            return shop.quote(lines, code, limit)

        def wake():
            with closing(sqlite3.connect(path)) as db:
                return shop.blend.wake(db, grant, read_cart=guest, **config)

        if enroll:
            with closing(sqlite3.connect(path)) as db:
                return shop.blend.enroll(db, grant, **config)
        status, item = wake()
        need(status == ("ready" if i < k else "unchanged"))
        need(wake() == ("spent" if i < k else "closed", None))
        return item

    def group(enroll):
        return wave.collect(
            PAGE,
            tuple(partial(task, i, enroll) for i in range(100)),
            clock=lambda: now,
            permitted=lambda page: page == PAGE,
            load=load,
            wait_ms=5000,
        )

    with TemporaryDirectory() as folder:
        group(True)
        need(reads == [2] and not carts)
        # A second wave arrives within one second but the public cap has changed.
        now, limit = NOW + 500, 0
        items = group(False)
        need(reads == [2] + [0] * (1 + k) and carts == set(range(k)))
    return items, len(reads), len(carts)


def main():
    print("가상 매장 · 독립 위임 100건 · 등록 0.5초 뒤 두 개 한도를 해제합니다.")
    print("한 묶음의 첫 조회만 공유합니다. 개인 카트 확인 후에는 각각 다시 읽습니다.")
    for k in (1, 6):
        items, reads, carts = exercise(k)
        print(
            f"후보 {sum(bool(item) for item in items)}건 · 공지 {reads}회 · 개인 카트 {carts}개"
        )
        print(
            f"카트당 요청 두 번으로 환산한 매장 요청 수  {200 + 3 * carts}회 → {reads + 2 * carts}회"
        )
    print("재호출 시 추가 후보 0건 · 실제 매장 접속, 발송 및 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

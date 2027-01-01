"""한 매장의 다른 쿠폰에 문제가 생겨도 등록한 상품의 할인을 확인하는 예제."""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, guest, snapshot
from tools.lantern_board_digest import Digest
from tools.lantern_islands import WARNING, enroll, wake


def exercise():
    """가상 매장과 임시 DB만 사용한다. 외부 조회나 알림 발송은 없다."""
    other = replace(SALE, code="TEAS0001", items=((11, "TEA-2"),))
    original = replace(SALE, items=SALE.items[:1])
    complete = Digest((other, original)).render(public=True)
    held = WARNING + Digest((original,)).render(public=True)
    changed = WARNING + Digest((SALE,)).render(public=True)
    repaired = Digest((other, SALE)).render(public=True)
    body = complete
    now = NOW
    reads = []
    carts = []

    def fetch(path):
        reads.append(path)
        return snapshot(body)

    def read_cart(code):
        carts.append(code)
        return guest(code)

    def permitted(marked, *, digest, partial):
        return marked is True and digest is True and partial is True

    args = {
        "marked": True,
        "clock": lambda: now,
        "permitted": permitted,
        "fetch": fetch,
    }
    results = []
    with TemporaryDirectory() as folder:
        file = Path(folder) / "watch.db"
        with closing(sqlite3.connect(file)) as db:
            enroll(db, RULE, PAGE, **args)
        for body in (held, changed, repaired):
            now += 500
            with closing(sqlite3.connect(file)) as db:
                results.append(wake(db, RULE, PAGE, read_cart=read_cart, **args))
    return {
        "synthetic": True,
        "afterReopen": results,
        "publicReadsIncludingEnrollment": reads,
        "guestChecks": len(carts),
        "externalDeliveries": 0,
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit("외부 입력을 받지 않습니다.")
    example = {
        "설명": "가상 매장의 전체 목록으로 등록한 뒤 매번 DB를 다시 엽니다.",
        "확인 순서": [
            "다른 쿠폰 보류",
            "관심 상품 할인 확인",
            "전체 목록 복구 후 중복 방지",
        ],
        **exercise(),
    }
    print(json.dumps(example, indent=2, ensure_ascii=False))

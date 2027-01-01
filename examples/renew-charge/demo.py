"""Run in an extracted ChargeWatch kit. No order, messages or external access."""

import json
import runpy
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent


def load(name):
    return SimpleNamespace(**runpy.run_path(str(ROOT / name)))


def main():
    watch, notice, final = map(load, ("watch.py", "notice.py", "settle.py"))
    posted = (ROOT / "fee.json").read_bytes()

    def trial(start, revision, actual, allow):
        rows = watch.read(ROOT / "catalog.json")
        fee = notice.decode(posted, "json", revision)
        if fee is not None:
            notice.apply_fee(rows[0], fee)
        first = watch.read(ROOT / "catalog.json")
        first[0]["at"] = 1000
        for item in first[0]["items"]:
            item["price"] = start
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "private.sqlite"
            prefs = [{"sku": "OW-F", "cap": 100000, "minimum": 1000, "goal": "save"}]
            watch.update(db, "enroll", rows=first, prefs=prefs, consent=True, now=1100)
            watch.update(db, "scan", rows=rows, now=2100)
            pending = watch.update(db, "pending", now=2200)["items"]
            if not pending:
                return "확인 기회 보존"
            quote = pending[0]
            del quote["price"]
            quote.update(available=True, total=99000 + actual, observed_ms=2300)
            result = final.settle(
                db, quote, 4000, allow=allow, now=2400, margin_ms=1000
            )
            if final.settle(db, quote, 4000, allow=allow, now=2401)["confirmed"]:
                raise ValueError("중복 처리")
            return f"{result['price']:,}원 확인" if result["confirmed"] else "보류"

    print(
        json.dumps(
            {
                "등록가 10만 원, 포장료 1원": trial(100000, 2, 1, False),
                "판번호 변경, 포장료 폐지": trial(100000, 3, 0, False),
                "등록가 10만 1천 원, 수정 불허": trial(101000, 3, 1, False),
                "같은 조건, 수정 허용": trial(101000, 3, 1, True),
                "수정 허용, 예산 1원 초과": trial(101000, 3, 1001, True),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

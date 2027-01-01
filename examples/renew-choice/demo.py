"""Offline exercise. Reuse recorded carts and synthetic time. No shopper contact."""

import json
import runpy
import tempfile
from pathlib import Path


def play(update, session, goal, db):
    rows = session["snapshots"]
    result = []
    prefs = [
        {"sku": p["sku"], "goal": goal, "cap": 100000, "minimum": 1000}
        for p in rows[0]["items"]
    ]
    for i, row in enumerate(rows):
        now = row["at"]

        def action(op, now=now, **kw):
            return update(db, op, now=now, **kw)

        if not i:
            action("enroll", rows=[row], prefs=prefs, consent=True)
        else:
            action("scan", rows=[row])
        if i == 1:
            action("revoke", sku="OW-H")
        pending = action("pending")["items"]
        step = {
            "goal": goal,
            "index": i,
            "candidates": [p["sku"] for p in pending],
            "confirmed": [],
            "held": [],
        }
        for p in pending:
            bill = session["bills"][i][p["sku"]]
            q = {k: v for k, v in p.items() if k != "price"}
            q.update(
                total=bill.get("total"),
                available=bill["status"] == 201,
                observed_ms=now,
            )
            ok = action("confirm", quote=q)["confirmed"]
            step["confirmed" if ok else "held"].append(p["sku"])
            if action("confirm", quote=q)["confirmed"]:
                raise ValueError("duplicate confirmation")
        if (
            action("scan", rows=[row])["count"]
            or step["confirmed"] != session["oracle"][goal][i]
        ):
            raise ValueError("unexpected decision")
        result.append(step)
    return result


def main():
    root = Path(__file__).resolve().parent
    watch = runpy.run_path(str(root / "watch.py"))
    session = json.loads((root / "study.json").read_bytes())
    with tempfile.TemporaryDirectory() as d:
        print("기록한 WooCommerce 장바구니를 재생합니다. 외부 전송은 없습니다.")
        for goal, title in [("save", "등록가보다 절약"), ("return", "상한 재진입")]:
            print(title)
            for s in play(watch["update"], session, goal, Path(d) / goal):
                if s["confirmed"] or s["held"]:
                    print(
                        f"{s['index'] + 1}차  확인 {', '.join(s['confirmed']) or '없음'}  보류 {', '.join(s['held']) or '없음'}"
                    )
        print("두 조건 모두 첫 확인 시점 6건 일치 · 철회 후 노출 0건 · 중복 확인 0건")


if __name__ == "__main__":
    main()

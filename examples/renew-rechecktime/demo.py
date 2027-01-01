"""Follow one synthetic watch from the merchant to a local agent."""

import runpy
from pathlib import Path
from types import SimpleNamespace


def main():
    folder = Path(__file__).resolve().parent
    agent = SimpleNamespace(**runpy.run_path(str(folder / "agent.py")))
    review = agent.review
    rows = review.parse((folder / "example.csv").read_bytes())
    opts = (8, 5, 1000, 5000, 600)
    base = 1800000000000
    plan = review.evaluate(rows, *opts)
    hint = review.hint(rows, *opts, at=base)
    row = {
        "sku": "OW-A",
        "state": "active",
        "receivedAt": base,
        "until": base + 5000,
        "cost": 600,
        "hint": hint,
    }
    doc = {"format": agent.FORMAT, "watches": [row]}
    print(
        f"판매자 | 첫 만료 {plan['first']}ms, 5개 충족 예상 {plan['ready']}ms, "
        f"재확인 {plan['review']}ms, 확인 완료 예상 {plan['finish']}ms"
    )
    for delay in (1200, 2600, 3000, 4400):
        items = agent.due(doc, base + delay)
        print(f"기기 | {delay}ms", "OW-A 재확인" if items else "대기 또는 보류")
        if items:
            free = 8 - sum(n for t, n in rows if t > delay)
            for change, remaining in (
                ("변경 없음", free),
                ("다시 1개 선점", free - 1),
                ("3개 연장", free - 3),
            ):
                print(
                    "  가상 매장 |",
                    change,
                    f"{remaining}개 가능",
                    "→ 금액과 동의 검산 필요"
                    if remaining >= 5
                    else "→ 수량 부족, 알림 보류",
                )
    row["state"] = "revoked"
    print(
        "기기 | 같은 시각에 철회한 경우 확인 대상",
        len(agent.due(doc, base + 3000)),
        "개",
    )
    print("모든 시각과 수량은 예시입니다. 알림과 주문을 실행하지 않았습니다.")


if __name__ == "__main__":
    main()

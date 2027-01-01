"""A disposable 2+1 watch and a simulated cart policy. No live I/O."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern import blend as shop
from tools import lantern_pledge as guard
from tools.lantern_cart import need
from tools.lantern_duet_cart import inspect_cart

ISSUED = shop.NOW + 2000
CAP = 297700
RESTORE = 400
LINES = ((51, "TEA-51", 2), (52, "TEA-52", 1))
CASES = {
    "stable": "할인 유지",
    "restore": "한도 복원",
    "denied": "매장 미승인",
    "expired": "한도 복원 · 발급 5초 뒤",
    "changed": "수량 변경",
    "withdrawn": "동의 철회",
}


def inputs(candidate, request, *, delay=800):
    """One synthetic request. The host has bound the response to this guest."""
    receipt = {
        "policy": "cart-cap-v1",
        "request": request,
        "code": shop.SALE.code,
        "issued": ISSUED,
        "until": min(ISSUED + 5000, candidate["until"]),
        "basket": [[sku, n] for _, sku, n in LINES],
        "country": "KR",
        "currency": "KRW",
        "price": CAP,
    }
    evidence = {
        "request": request,
        "candidate": candidate,
        "cap": CAP,
        "start": ISSUED - 100,
        "finish": ISSUED + 40,
        "now": ISSUED + delay,
        "elapsed": 100 + delay,
        "permitted": True,
        "unchanged": True,
    }
    return receipt, evidence


def amount(limit):
    """Independently price the original basket in the mock store."""
    policy = shop.grant("json", "first").plan.watches
    watch = next(w for w in policy if w.item == 51)
    code = shop.SALE.code.lower()
    _, _, _, after = shop.quote(LINES, code, limit)
    result = inspect_cart(watch.watch(code, shop.END), LINES, after, applied=True)
    return result["totals"][-1]


def exercise(mode, case, hold):
    need(mode in ("html", "json") and case in CASES and type(hold) is bool)
    # The underlying example reopens SQLite and consumes a single private quote.
    candidate, _, carts = shop.exercise(mode, "first")
    need(carts == 1 and candidate["krw"] == CAP)
    delay = 5000 if case == "expired" else 800
    ref = f"P{2 * list(CASES).index(case) + int(mode == 'json'):05d}"
    receipt, params = inputs(candidate, ref, delay=delay)
    permitted = params["permitted"] = case != "withdrawn"
    same = params["unchanged"] = case != "changed"
    issued = hold and case != "denied"
    if hold:
        decision = guard.decide(receipt if issued else None, **params)
    elif not permitted:
        decision = "withdrawn"
    elif not same:
        decision = "recheck"
    else:
        # All ordinary reads here are comfortably inside the 30-second coupon.
        need(params["now"] + guard.MARGIN <= candidate["until"])
        decision = "show"

    # Neither the decision nor the receipt can change the store's actual cap.
    # These simulated amounts are for evaluation only, after the decision.
    if not permitted or not same:
        return decision, None, None

    def actual_at(age):
        restored = case in ("restore", "expired") and age >= RESTORE
        active = issued and age < 5000
        return amount(2 if restored and not active else 0)

    actual = actual_at(delay)
    # On a separately authorized return at expiry, verify a fresh amount.
    reopened = guard.reopen(
        permitted=permitted,
        same_cart=same,
        amount=actual_at(5000),
        cap=CAP,
    )
    return decision, actual, reopened


def main():
    print("가상 매장 · 차 3개 · 예산 297,700원 · 발급 후 5초 미만 할인 개수 유지")
    print(
        f"복원 예시에서는 {RESTORE}ms 뒤 최대 두 개로 되돌립니다. 기본 알림 시점은 800ms입니다."
    )
    labels = {
        "unverified": "응답 확인 불가",
        "expired": "유지 종료",
        "recheck": "재확인 필요",
        "withdrawn": "동의 철회",
    }
    for mode in ("html", "json"):
        print(f"\n{mode.upper()} · 일반 / 유지 요청")
        for key, label in CASES.items():
            outputs = []
            for hold in (False, True):
                decision, cost, later = exercise(mode, key, hold)
                if decision == "show":
                    verdict = "정확한 알림" if cost == CAP else "잘못된 알림"
                    outputs.append(f"{verdict} (카트 {cost:,}원)")
                else:
                    outputs.append("보류 · " + labels[decision])
                if key == "restore":
                    need(later == "over")
            print(f"{label}  {' / '.join(outputs)}")
    print(
        "\n한도가 복원된 경우 발급 5초 뒤 다시 열면 두 카트 모두 302,700원으로 예산을 넘습니다."
    )
    print("실제 매장 접속, 알림 발송과 주문은 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("외부 입력은 받지 않습니다.")
    main()

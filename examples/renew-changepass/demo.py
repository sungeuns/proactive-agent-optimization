"""No-store demo of a four-product public block and three local decisions."""

import runpy
from pathlib import Path
from types import SimpleNamespace

patch = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("patch.py"))))


def demo():
    now = 1800000002000
    skus = ["OW-A", "OW-B", "OW-C", "OW-D"]
    base = {
        "scope": "local-preview",
        "seq": 1,
        "at": now - 2000,
        "until": now + 30000,
        "skus": skus,
    }
    head = {"scope": "local-preview", "seq": 3, "at": now}
    signal = {
        "scope": "local-preview",
        "from": 1,
        "to": 3,
        "through": now,
        "bits": "e",
        "complete": True,
    }
    changes = [
        [1, [95000, 4000, 0, 1, 0]],
        [2, [96000, 4000, 0, 1, 1]],
        [3, [96000, 4000, 0, 1, 0]],
    ]
    request = {"base": base, "head": head, "signal": signal, "watch": skus}
    saved = dict.fromkeys(skus, 100000)
    response = {"signal": signal, "changes": changes}
    plan = patch.cp.plan(request, now=now)
    patch.need(plan["reuse"] == ["OW-A"] and plan["verify"] == skus[1:])
    print("기존 승인 유지", plan["reuse"], "변경 확인", plan["verify"])
    displayed = patch.amounts(base, head, skus, saved, response, now=now)
    patch.need(list(displayed.values()) == [100000, 99000, None, 100000])
    for sku, n in displayed.items():
        print(sku, "구매 불가" if n is None else f"{n:,}원")
    for label, msg, t in [
        ("빠진 판", {**signal, "complete": False}, now),
        ("오래된 판", signal, now + 3000),
    ]:
        outcome = patch.cp.plan({**request, "signal": msg}, now=t)
        patch.need(outcome["why"] == "fallback" and outcome["verify"] == skus)
        print(label, "· 전부 재확인", len(outcome["verify"]), "개")
    print("로컬 모의 판정 · 주문 및 알림 0건")


if __name__ == "__main__":
    demo()

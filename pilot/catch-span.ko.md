# 같은 상품 기록을 두 비서가 다르게 읽는 이유

[브라우저 실습](../docs/catch-span.ko.html) · [실험 결과와 한계](../research/catch-span.ko.md) · [Python 판독기](../tools/offerwatch_catch_span.py)

배송비 4,000원을 포함한 총액이 **102,000원 → 100,000원 → 99,000원**으로 내려간다. 10만 원을 등록한 비서는 첫 인하 때 이미 조건을 충족했다. 99,000원을 등록한 비서는 두 번째 인하부터 조건을 충족한다. 두 비서에 같은 기록을 주고 가격 한도는 기기에서만 적용한다.

## 저장소 루트에서 실행하기

Python 3.10 이상과 표준 라이브러리만 사용한다. 외부 통신, 실제 장바구니 조회, 알림과 주문은 없다. 시각은 가상의 기준 시각에서 지난 밀리초로 출력한다.

```sh
python3 -B -S - <<'PY'
from tools import offerwatch_catch_span as span

base = 1767225600000
prices = [[base, 102000], [base + 1000, 100000], [base + 2000, 99000]]
end = base + 8200

# 판매자. 등록과 재조회에 쓸 두 응답을 만들고 양쪽 비서에 그대로 준다.
def publish(mode, kind):
    first = span.publish(prices[:1], 98000, 4000, end, base + 50, mode)
    last = span.publish(prices, 95000, 4000, end, base + 2100, mode)
    return span.render(first, kind), span.render(last, kind)

# 비서. 한도와 판단 결과는 전송하지 않는다.
def local(wire, mode, kind, cap):
    first = span.decode(wire[0], kind, mode, base + 80)
    last = span.decode(wire[1], kind, mode, base + 2200)
    before = span.review(first, last, cap, base + 2200)
    after = span.review(first, last, cap, base + 2400)
    return (before["from_ms"] - base, before["until_ms"] - base,
            before["action"], after["action"])

for mode in ("full", "peak", "bands"):
    html = publish(mode, "html")
    api = publish(mode, "api")
    for cap in (99000, 100000):
        result = local(html, mode, "html", cap)
        assert result == local(api, mode, "api", cap)
        print(mode, cap, *result)
PY
```

## 장바구니 확인에 200ms가 걸린다면

| 판매자 기록 | 기기 한도 | 진입 판단에 쓴 시각 | 표시 종료 기한 | 조회 직후 2,200ms | 확인 후 2,400ms |
| --- | ---: | ---: | ---: | --- | --- |
| 전체 변경분 `full` | 99,000원 | 2,000 | 7,000 | check | check |
| 전체 변경분 `full` | 100,000원 | 1,000 | 6,000 | check | quiet |
| 최고가 한 쌍 `peak` | 99,000원 | 1,000 | 6,000 | check | quiet |
| 최고가 한 쌍 `peak` | 100,000원 | 1,000 | 6,000 | check | quiet |
| 금액대별 기록 `bands` | 99,000원 | 2,000 | 7,000 | check | check |
| 금액대별 기록 `bands` | 100,000원 | 1,000 | 6,000 | check | quiet |

`check`는 추가 검토가 가능하다는 뜻이며 `quiet`면 표시를 보류한다. 진입 후 5초와 행사 종료 중 이른 시각까지 **3,630ms를 초과하는 여유**가 있어야 한다. 6,000ms에 끝나면 2,370ms부터 보류한다. 장바구니를 확인하는 사이에도 이 시간은 흐른다.

`peak`는 102,000원에서 내려온 시각 한 개만 남긴다. 99,000원 한도에서도 1,000ms를 보수적인 하한으로 사용해 기회를 일찍 닫는다. `bands`는 100,000원에서 내려온 시각도 남겨 이 사례에서는 전체 이력과 같은 판단을 한다. 두 요약은 게시 시점에 이미 시간이 부족한 구간을 생략할 수 있다.

## 실제 연동 전 확인할 것

- 판매자는 같은 상품·옵션·수량 1개·배송 지역·통화와 판매 조건에서 확인한 총액의 변경 이력을 사용한다. 재고 중단이나 누락이 있으면 구간을 이어 붙이지 않는다. 파일 수정일로 가격 적용 시각을 대체하지 않는다.
- 비서는 등록과 표시 직전에 동의와 철회를 확인한다. 최신 장바구니의 상품, 재고, 배송비 포함 금액과 행사 기한을 다시 확인한 뒤 지연 시간을 반영한다. 시계 오차까지 포함해 제때 표시하고 지울 수 없다면 보류한다.
- 이 예제는 신뢰할 수 있는 판매자 기록과 일치하는 시계를 가정한다. 형식 검사는 발행자 인증이나 이력의 완전성을 보장하지 않는다. 실제 상품 조회는 관심 품목을 드러낼 수 있다. 기기는 재시작 후에도 같은 등록과 같은 진입을 중복 표시하지 않도록 처리 상태를 따로 보존해야 한다.

# 장바구니 조회를 줄일 때 변경 통지 하나를 놓치면 어떻게 될까

2026년 12월 30일 UTC · [하한을 만들 수 있는 매장 조건](floor-seller.ko.md) · [기존 피드 조사](floor-adoption.ko.md)

**판매자가 기한 안에 더 싸게 팔 수 없다고 보장하는 금액만 조회 생략에 쓰세요.** 10만 원 이하를 기다리는 비서가 직전 장바구니의 101,500원을 기억한 상태에서 배송료 인하 통지를 놓치면, 0.5초 뒤에 그 기억을 버려도 기회를 놓칠 수 있습니다.

## 변경 한 번을 지워 본 결과

[격리 WooCommerce 실험](bell-hooks.ko.md)의 [34단계 기록](../results/bell-hooks.json)을 다시 계산했습니다. 단품 한 개, 한국 비회원, 쿠폰 없음 조건에서 두 독립 시험 장바구니가 매 단계 같은 합계를 반환했습니다. 단계마다 다른 비서가 한 번 요청한다고 가정했습니다. 두 응답이 모두 돌아온 시점에 Pulse의 변경 표시가 있으면 첫 장바구니 합계를 공통으로 갱신합니다. 기한 내 공통 금액이 10만 원을 초과할 때만 개인 조회를 생략하고, 두 번째 장바구니로 그 판단을 대조했습니다. 실제 Pulse는 변경 표시만 남기며 합계를 발행하지 않습니다.

초기값 이후 변경 표시 10개를 하나씩 지워 열 번 재생했습니다. 한도에 든 단계는 매번 19개입니다. **아래 누락은 살 수 있는 금액인데도 조회를 건너뛴 단계 수**입니다. 한 행의 열 번은 같은 기록을 재사용했습니다.

| 직전 금액을 쓰는 시간 | 통지 손실 없을 때 생략 / 34 | 누락이 생긴 재생 / 10 | 한 번의 재생에서 최대 누락 / 19 |
| --- | ---: | ---: | ---: |
| 5초 | 4 | 2 | 5 |
| 2초 | 4 | 2 | 4 |
| 1초 | 4 | 2 | 2 |
| 0.5초 | 4 | 2 | 1 |
| 매번 조회 | 0 | 0 | 0 |

통지를 모두 받았을 때는 다섯 방식 모두 누락이 없었습니다. `cheaper` 단계를 지우면 이전 게시 후 약 364ms 만에 실제 합계가 10만 원이 됐는데도 조회를 생략합니다. `again`을 지우면 5초 이내에 이런 판단이 다섯 번 발생합니다. 이 표는 손실을 가정한 사후 재생입니다. 서로 다른 행사 다섯 건이나 실사용자 화면 누락률로 해석할 수 없습니다.

## 기존 매장에 붙이는 순서

1. **발행 후보를 좁힙니다.** [WooCommerce 상품 목록의 최솟값](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/product-collection-data/)은 카탈로그 집계값입니다. [Google의 자동 가격 조정 하한](https://support.google.com/merchants/answer/10071801?hl=en)은 배송비를 제외합니다. [할인 기간](https://support.google.com/merchants/answer/6324460?hl=en)은 다음 확인 시각을 정할 때 활용합니다. 첫 실험은 단일 옵션·한 개·한 통화·한 구역의 비회원 주문으로 제한합니다. [쿠폰 중복](https://woocommerce.com/document/coupon-management/), [할인 전후 무료 배송 기준](https://woocommerce.com/document/free-shipping/), [먼저 일치하는 배송 구역](https://woocommerce.com/document/setting-up-shipping-zones/)과 자동 감액을 확인합니다. 배송비가 음수가 될 수 없다는 것만 확실하면 최소 배송비를 0원으로 잡습니다.
2. **유효기간을 매장이 지킬 수 있는지 먼저 봅니다.** 판매자는 적용 조건, 규칙 버전, 보장 금액, 시작·종료를 묶어 게시합니다. 더 싸지는 변경 전에는 새 보장 발행을 중지하고 철회를 알린 뒤, 이미 발행한 보장이 모두 끝나야 새 가격을 적용합니다. [WooCommerce 웹훅](https://woocommerce.com/document/webhooks/)은 연속 실패하면 비활성화될 수 있어 철회 발송만으로 모든 기기의 폐기를 보장할 수 없습니다. 가격 변경을 기다릴 수 없는 매장은 조회를 그대로 유지합니다.
3. **첫 행사에서는 조회를 실제로 생략하지 않습니다.** 비서는 예산과 자격을 기기에 둡니다. 유효한 하한이 예산보다 클 때만 생략 후보로 표시합니다. 동액·기한 불확실·범위 불일치·철회 시 기존 확인 경로를 따릅니다. 동의가 없으면 중단합니다. [개별 세션의 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)로 생략 후보까지 검산합니다. 장바구니와 토큰은 공유하지 않습니다. 표시 직전에는 동의·합계·재고·행사 마감을 다시 확인합니다.
4. **다음 행사에서 비용과 누락을 함께 봅니다.** 잘못 생략할 뻔한 건이 하나라도 있으면 그 범위를 중단합니다. 기존 개인 조회가 2,000회였다면 10배 절감에는 200회, 100배에는 20회 이하여야 합니다. 필수 확인·예외 처리·감사용 조회를 포함한 횟수입니다. 공통 발행·배포 비용, 담당자 작업 시간, 마감 전 정확히 표시된 비율과 미확인 건을 따로 보고합니다. 판매자가 다음 행사에도 직접 반복할 수 있는지 확인합니다.

<details>
<summary>프로젝트 루트에서 저장된 기록으로 표 재현</summary>

```sh
python3 -B - <<'PY'
import json
from pathlib import Path

rows = list(json.loads(Path("results/bell-hooks.json").read_text())["phases"].items())
signals = [name for name, row in rows if row["pulse"]]
assert len(rows) == 34 and len(signals) == 11 and signals[0] == "init"
assert sum(row["quotes"][1]["values"][-1] <= 100000 for _, row in rows) == 19

def replay(seconds, lost):
    skipped = missed = 0
    for name, row in rows:
        first, second = row["quotes"][:2]
        assert first["values"] == second["values"]
        now = max(first["returned"], second["returned"])
        if row["pulse"] and name != lost:
            amount, start = first["values"][-1], now
        if now - start < seconds * 1_000_000 and amount > 100000:
            skipped += 1
            missed += second["values"][-1] <= 100000
    return skipped, missed

for seconds in [5, 2, 1, 0.5, 0]:
    skipped, missed = replay(seconds, None)
    assert not missed
    losses = [replay(seconds, name)[1] for name in signals[1:]]
    print(seconds, skipped, sum(n > 0 for n in losses), max(losses))
PY
```

</details>

# FirstCover · 무료배송이 끝나도 알림의 금액으로 살 수 있을까

[오프라인 실습](../docs/renew-firstcover.ko.html)에서 **무료 기준 1원 인상**을 고르고 배송비 면제와 지원 없음을 번갈아 보세요. 장바구니 합계가 11만 원에서 11만 5천 원으로 달라집니다. 10초가 지나면 면제가 끝납니다. 수량과 주소가 달라졌을 때도 확인해 보세요. 화면은 외부에 접속하지 않습니다.

## 1. 바로 실행하기

Linux에서 Python 3.12 또는 3.14로 ZIP을 실행합니다. 기본 명령과 아래의 계산기는 별도 패키지 없이 동작합니다. 매장 정보를 보내거나 쿠폰을 발행하지 않습니다.

```sh
cover() { python3 -I -B -S ./OfferWatch-FirstCover.zip "$@"; }
cover
cover compare --a 59999 --threshold 110000
cover compare --elapsed 10000
cover compare --fault session
cover coupon
cover coupon --before
cover reserve
```

- 기본 예의 배송료는 5천 원입니다. `before`는 일반 합계, `shippingSupport`는 매장의 전액 배송 지원, `after`는 지원을 적용한 합계입니다. 견적 당시 6만 원과 5만 원짜리 각 한 개이며, 10초 이내에도 가격이 하나라도 오르거나 배송료가 5천 원을 넘으면 보류합니다.
- `coupon`은 같은 장바구니의 고정 상품 쿠폰을 별도로 계산합니다. 기본 예는 상품 합계와 무료배송 기준 모두 110,001원, 배송비 3천 원, 목표 총액 11만 원, 최대 액면 5천 원입니다. 1원 쿠폰을 쓰면 배송료가 붙어 합계가 113,000원이 됩니다. `least`는 3,001원을 적용해 정확히 11만 원이 됩니다. 무료 여부를 쿠폰 적용 전에 판정하는 매장은 `--before`를 쓰면 1원으로 충분합니다.
- 조건을 바꿀 때는 `coupon --subtotal 110001 --threshold 110001 --fee 5000 --quote 110000 --cap 5000`처럼 씁니다. `all`은 전원 정액, `selected`는 최초 초과 때만 정액, `gap`은 최초 초과분, `least`는 배송료를 다시 계산해 목표를 만족하는 가장 작은 쿠폰입니다. 불가능하면 `least.within`이 거짓이며 쿠폰은 0입니다. 한 장의 고정 장바구니 쿠폰과 정액 배송만 가정합니다.

## 2. 매장 자료로 지원 예산 계산하기

압축을 풀면 `groups.csv`와 예시 결과 `reserve.json`이 있습니다. 원화 정수, UTF-8, 아래 열 순서로 집계한 파일을 `cover reserve --file groups.csv --stress 1000`에 넣습니다. 개인별 이름·주소·카트 번호·비서의 한도는 필요하지 않습니다.

```csv
quoteKRW,thresholdMaxKRW,deliveryMaxKRW,count
110000,110000,5000,1
114999,110000,5000,2
115000,110000,5000,3
```

각 행은 무료배송 견적 금액, 약속 동안 예상하는 가장 높은 무료 기준, 가장 큰 정액 배송료, 해당 견적 건수입니다. 상품 합계가 원 견적 이하이고 1원 이상인 동안에만 배송으로 인한 초과분을 지원합니다.

| 결과 | 의미 |
|---|---|
| `allFeesKRW` | 전 건에 배송료 전액을 잡아 둘 때의 합계 |
| `fullFeeOnExposedKRW` | 초과 위험이 있는 묶음에 한해 배송료 전액을 잡아 둘 때의 합계 |
| `partialExcessKRW` | 견적을 초과한 만큼만 지원할 수 있을 때의 최대 합계 |
| `stressedExcessKRW` | 무료 기준이 모든 행에서 `--stress`원씩 더 높을 때의 최대 합계 |
| `additionalKRW` | 그때 더 확보해야 할 차액 |

이는 모든 약속이 동시에 최대 부담을 일으킨다고 가정한 값입니다. 전액 면제를 약속했다면 차액 지원 계산으로 예산을 잡으면 안 됩니다. 실제 지출, 고객 도달률이나 매출은 따로 측정해야 합니다.

## 3. 개인 비서에 연결하기

[장바구니 등록과 복귀 방법](renew-firstbasket.ko.md)을 그대로 쓸 수 있습니다. 이 ZIP을 사용할 때는 명령어 앞에 위의 `cover`를 씁니다. 등록·복귀·취소는 로컬에서 확인할 수 있습니다. 다음 예는 새 폴더에 ZIP을 두고 위 함수를 정의한 뒤 실행합니다.

```sh
set -eu
umask 077
mkdir seller device
expires=$(( $(date +%s) + 600 ))
for edition in 1 2 3 4
do
  cover sample --edition "$edition" > seller/products.json
  cover publish --board seller/store.json --file seller/products.json \
    --shop trial --series winter --until "$expires" --fee 5000 --free-at 110000
  if test "$edition" = 1
  then
    cover start --db device/buyer.db --file seller/store.json \
      --skus ITEM-0 ITEM-1 --limit 110000
  fi
done
cover pack --board seller/store.json --after 1 > seller/delta.gz
cover sync --db device/buyer.db --file seller/delta.gz
cover terms --board seller/store.json > seller/terms.json
cover terms --board seller/store.json --html > seller/terms.html
cover status --db device/buyer.db
```

두 조건 문서에는 동일한 공개 기록의 지문이 들어갑니다. 새 판이 나오면 다시 발행합니다. 지문은 판의 일치를 검사합니다. 판매자 신원은 호스트가 인증한 경로로 확인해야 합니다. `terms`를 생성하는 것만으로 매장에 혜택이 생기지 않습니다. 여기서 중단하려면 `cover cancel --db device/buyer.db`로 철회합니다.

### 실제 호스트에서만 사용할 절차

`cover protect --db device/buyer.db --terms seller/terms.json`을 표준 입출력으로 연결합니다. 고정된 문서 형식의 HTML도 받습니다. 호스트가 확인한 원점과 그 사용자의 기존 카트에 한해, 배송 지원 요청과 로컬 표시를 허용한 사람이 있을 때만 사용합니다. ZIP에는 실매장 로그인, 배송 조건 변경 권한, 푸시 발송기가 없습니다.

1. `products`와 `cart`에는 최신 공개 상품 배열과 기존 사용자의 카트 응답을 각각 한 줄로 보냅니다. 기준 경로는 공통 목록의 첫 100개입니다.
2. `cover`는 매장·행사·공개 이력 지문, `maxKRW=5000`, `ttl_ms=10000`을 제시합니다. 호스트는 승인된 매장에서 본인 세션에 묶인 약속을 한 번 발급하고 `ok, issued_ms, until_ms, cart`를 담은 JSON을 회신합니다. 기한은 행사 종료를 넘길 수 없습니다. 실험 매장 구현은 04524 배송지, 원화 단순 상품 두 종 각 한 개의 최초 무료배송 카트에 한정했습니다.
3. `covered`는 같은 카트를 다시 확인합니다. 같은 필드에 `at_ms, saved`를 더합니다. 카트는 JSON 객체이며 견적 응답은 개행 포함 256 KiB 이내입니다. 시계 오차 250ms를 감안하며, 최초 상품 확인 시작 후 2.5초 이내 표시와 2초의 추가 여유를 요구합니다. 표시 전 관측한 가격이 최초 견적과 달라지면 새로 검증해야 합니다.
4. `show` 직전에도 권한을 확인하고 `before_ms` 전에만 표시합니다. `shipping_until_ms`까지 해당 카트의 조건부 지원이 가능하다는 의미입니다. `ticket, seq, skus, total, reason, shown_ms`를 내구성 있게 보관해 회신합니다. `lookup` 요청에는 기존 표시 기록을 반환합니다. 표시가 없었음이 확실할 때만 `null`을 씁니다. 발급 후 응답이 끊겼다면 매장의 기존 기록과 먼저 대조합니다. 임의로 혜택을 연장하지 않습니다.

`protect`는 실제 배송료 지원과 카트 재확인이 모두 필요합니다. `coupon`과 `reserve`는 독립적인 판매자 계산 도구입니다. 이 세 경로를 합산해 할인하지 않습니다. 재고 확보와 결제는 별도이며, 만료·재고·세금·쿠폰·카트 변경과 오류를 결제 직전에 다시 확인해야 합니다.

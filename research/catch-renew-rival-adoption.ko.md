# 두 매장이 같은 상품을 할인할 때 무엇을 한 번만 알릴까

2026년 12월 30일 UTC · 매장 연동을 위한 제안

**처음에는 사용자가 고른 두 매장의 정확한 옵션을 한 관심 목록에 넣는다.** 판매자마다 다른 상품 번호와 행사 이력은 계속 분리한다. 예를 들어 사용자가 검정 M 한 벌을 요청했다면 검정 L이나 두 벌 묶음은 더 저렴해도 대신 알리지 않는다.

## 피드에서 상품을 잘못 합칠 수 있는 경우

[격리 매장 5곳의 Google for WooCommerce 변환 기록](../results/feed-export.json) 95행을 다시 분석했다. 같은 설치의 같은 상품이 여러 번 등장한 기록을 하나로 세면 매장별 판매 항목은 총 65개다. 이 중 한 항목을 덮어쓸 수 있는 서로 다른 두 항목의 조합을 셌다.

| 중복 판단에 쓴 값 | 구분되는 항목 | 같은 값으로 겹친 쌍 |
|---|---:|---:|
| 피드 상품 ID, 라벨, 언어 | 13 | 130 |
| 위 세 필드와 전체 상품 주소 | 17 | 120 |
| 위 세 필드와 원본 설치 구분 | 65 | 0 |

다섯 설치가 같은 시험 주소와 번호를 일부러 재사용했다. 원본 설치 구분은 실험에서 알고 있던 정답이다. 이 수치는 판매 항목의 충돌 가능성을 보여 준다. 실제 매장의 충돌률이나 같은 물건을 알아맞힌 비율은 모른다. [기존 변환 시험](feed-export.ko.md)의 요청 본문은 판매자 내부 자료다.

## 기존 자료로 시작하는 순서

1. **판매자가 옵션을 확인한다.** [WooCommerce CSV 내보내기](https://woocommerce.com/document/product-csv-importer-exporter/)에서 비교할 상품만 고른다. 매장별 출처와 상품·옵션 ID, 선택한 색상과 크기, 제조사 식별자, 포장 구성, 실제 옵션 주소를 확인한다. [WooCommerce 옵션 설정](https://woocommerce.com/document/variable-product/)에서 빈 SKU는 부모 값을 물려받지만 빈 GTIN은 그대로 남는다. [기존 매장 실험](launch-woo.ko.md)에서도 부모와 두 옵션의 공개 SKU가 같았다. 다른 매장의 SKU나 부모 번호가 같다는 이유로 연결하지 않는다.
2. **비서가 같은 구성을 확인한다.** [옵션별 상품과 그룹](https://developers.google.com/search/docs/appearance/structured-data/product-variants)을 구별한다. 제조사가 발급한 동일 옵션 GTIN은 비교 후보를 좁히는 데 쓴다. [판매자가 구성한 세트](https://support.google.com/merchants/answer/160161?hl=en)는 본품의 GTIN을 쓸 수 있고 [판매자 묶음 수](https://support.google.com/merchants/answer/6324488?hl=en)는 제조사 포장 내 낱개 수와 다르다. 포장당 수량, 판매 묶음 수, 주문 수량과 상품 상태를 따로 대조한다. 식별자가 없으면 추측하지 않고 사용자가 직접 고른 항목만 유지한다. 승인한 연결이 바뀌면 재확인한다.
3. **매장별로 결제 가능한 조건을 확인한다.** [할인 기간](https://support.google.com/merchants/answer/6324460?hl=en)은 시간대를 포함해 받고 실제 적용과 마감을 확인한다. 각 매장의 별도 시험용 [장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 [선택 옵션과 수량](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart-items/), 배송지와 배송 방법, 재고, 쿠폰·회원 자격을 확인한다. 통화와 금액 자릿수를 맞춘 뒤 배송·세금·수수료가 반영된 총액을 비교한다. 첫 시험은 같은 통화, 비회원, 한 개로 한정한다. 쿠폰과 카트 토큰을 다른 매장에 넘기지 않는다.
4. **표시 규칙을 등록 때 정한다.** 첫 적격 할인 한 번을 원하면 그때 확인한 매장 이름과 합계를 알린다. 최저가를 원하면 비교를 마친 매장과 확인 시각을 함께 밝힌다. 다른 매장이 응답하지 않은 상태에서 전체 최저가라고 쓰지 않는다. 만료·동의 철회·가격 변경을 다시 확인하고, 화면에 보인 결과와 요청 성공을 구분한다. 예산은 기기에서만 비교한다. [조회 시각에 따른 노출 위험](catch-renew-floor.ko.md)도 점검한다.

## 어떤 효과를 검증할까

[Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트의 방문과 작업, 동의에 따른 상품·가격 제안을 다룬다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에는 에이전트 트래픽과 프로토콜 요청 집계도 나온다. 두 자료에서 여러 판매자가 경쟁하는 한 관심 등록에 대해 동일한 조회 예산으로 마감 전 정확한 단일 표시율을 비교한 결과는 확인하지 못했다.

첫 도입에서는 발송 없이 기존 피드 두 개와 예시 등록을 대조한다. 판매자에게는 연결이 모호한 옵션과 수정할 필드만 돌려준다. 다음으로 매장별로 공개 필드만 바꾸고 다른 매장 조건과 조회 기회를 고정한다. **정확한 표시가 새로 생긴 경우와 원래 표시되던 판매자만 바뀐 경우를 분리해 센다.** 잘못된 옵션, 중복 표시, 가격 초과, 확인 불가, 매장별 설정 시간도 함께 기록한다.

<details>
<summary>프로젝트 루트에서 첫 표 재현</summary>

```sh
python3 -B -S - <<'PY'
import json
from collections import Counter
from pathlib import Path

stores = json.loads(Path("results/feed-export.json").read_text())["stores"]
rows = set()
for run, shop in stores.items():
    for item in shop["cases"].values():
        p = item["projection"]
        rows.add((run, p["offerId"], p["feedLabel"], p["contentLanguage"],
                  p["productAttributes"]["link"]))
assert len(rows) == 65
for key in (lambda r: r[1:4], lambda r: r[1:], lambda r: r[:4]):
    counts = Counter(map(key, rows))
    print(len(counts), sum(n * (n - 1) // 2 for n in counts.values()))
PY
```

</details>

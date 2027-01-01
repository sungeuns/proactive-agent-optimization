# 할인 목록이 100건을 넘을 때 매장이 먼저 확인할 것

2026년 12월 28일 한국 시각 · [단일 페이지 실험](lantern-rollcall.ko.md) · [지점별 수집 기준](lantern-rollcall-adoption.ko.md)

**페이지 사이에 할인 상품이 한 건씩 바뀌면, 총수·정렬·중복 검사를 모두 통과해도 계속 할인 중인 상품이 빠질 수 있다.** 매장의 기본 목록으로 시작하고, 여러 번 읽은 결과는 재확인 후보로 합쳐 본다. 추가 비용과 종료된 후보가 늘어나는 만큼 실제 상품·옵션의 현재 조건을 검증할 예산부터 남긴다. 기한이 짧은 할인에 한해 매장이 판 번호를 고정한 목록을 제공할 가치가 있는지 측정한다.

## WooCommerce의 기본 경로와 주의점

[Store API 원칙](https://developer.woocommerce.com/docs/apis/store-api/guiding-principles/)에서 한 번에 읽는 상한은 100개다. [Products API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)와 [WordPress 필드 선택](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)을 조합한 첫 요청 예시다. 개인의 관심 항목과 지점은 요청에 넣지 않는다.

```http
GET /wp-json/wc/store/v1/products?on_sale=true&orderby=id&order=asc&per_page=100&page=1&_fields=id,parent,type,sku,on_sale
```

- **순서와 범위**. 같은 필터·정렬로 page만 증가시킨다. [WordPress 페이지 안내](https://developer.wordpress.org/rest-api/using-the-rest-api/pagination/)의 `X-WP-Total`, `X-WP-TotalPages`는 그 응답에서 계산한 수다. [11.4.1 라우트](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Products.php)의 기본값은 날짜 내림차순과 10개다. ID 오름차순은 가격 편집에 따른 재정렬을 줄여도 할인 대상 진입·이탈에 따른 위치 변화는 막지 못한다. 날짜 필터 `after`는 ID 뒤부터 조회하는 기능으로 쓸 수 없다.
- **묶음 조회**. [11.4.1의 상품 쿼리](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)는 `include`와 `on_sale=true`를 함께 주면 지정 ID와 할인 ID의 교집합을 구한다. 전체 공개 카탈로그의 ID를 확보했을 때 개인과 무관하게 고정한 100개 이하 묶음을 모두 같은 주기로 조회해 볼 수 있다. 공개 상품 1만 개와 할인 200개라면 이론상 한 회차에 100회와 2회로 차이가 크다. 전자는 원본 ID 목록 갱신 비용까지 추가된다. 묶음 밖의 신규 상품을 발견할 별도 경로도 필요하다. `include`나 `sku`에 개인의 목록을 그대로 넣으면 요청을 받는 쪽에 관심 상품이 드러난다.
- **상품 옵션**. [기본 목록은 변형을 제외](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/#product-variations)한다. 별도 변형 목록에는 `type=variation`을 추가한다. 11.4.1에서는 SKU·슬러그 검색이 변형도 찾을 수 있고, 기본 유형의 `include`만으로는 변형을 모두 가져올 수 없다. [할인 ID 계산](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/wc-product-functions.php)에 할인 변형의 부모도 들어간다. 부모의 할인만 보고 특정 색상과 크기를 알리지 않는다. 매장과 지점, 부모 ID, 변형 ID, 선택 속성을 함께 대조한다. 빈 SKU와 중복 SKU, 같은 코드의 재사용은 따로 분류한다.

### 캐시가 가리는 변화

11.4.1의 [상품 목록 수정 시각 계산](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)은 필터와 무관하게 상품·변형 전체의 `post_modified_gmt` 최댓값을 초 단위로 표시한다. 같은 초의 교체가 같은 `Last-Modified`로 보일 수 있고, 대상 밖의 상품 한 건으로 값이 바뀔 수도 있다. [HTTP 수정 시각 검증 규칙](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.2.2)도 초 단위 수정 시각의 한계를 명시한다. 응답마다 판이 같음을 보장하려면 매장이 변경 동안에도 내용이 고정되는 판을 직접 제공해야 한다.

내부의 할인 ID 캐시 `wc_products_onsale`은 [최대 30일로 설정되고 예약 할인 일괄 처리에서 지워진다](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/wc-product-functions.php). 상품 캐시 삭제 경로에도 해당 키가 있다. 30일은 실제 지연 측정값으로 쓸 수 없다. 매장 원장의 할인 개시 시각, 원본 API에서 처음 확인한 시각, 배포망과 에이전트에서 확인한 시각을 분리해 기록한다. [HTTP 캐시의 Age](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.1)가 없을 때도 원본을 직접 읽었다고 단정하지 않는다.

로컬 [실험 환경](../optional/woo/runtime.py)이 고정한 WooCommerce ZIP의 SHA-256과 설치 트리의 관련 파일 8개를 대조했다. 플러그인 진입점, Products 라우트, ProductQuery, Pagination, ProductSchema, ProductUtil, wc-product-functions 및 상품 CPT 저장소 코드가 모두 원본과 일치했다. 이 점검으로 각 매장의 별도 캐시 설정이나 확장 기능의 동작까지 확인할 수는 없다.

## 한 번 더 읽는다면 어느 쪽을 볼까

다음은 **코드로 모든 조합을 열거한 반례**다. 공개 상품 400개 중 짝수 ID 200개가 처음 할인 중이다. 처음과 끝 ID는 그대로 둔다. 중간의 짝수 198개 중 하나가 할인에서 빠지고 홀수 199개 중 하나가 새로 할인되는 39,402가지를 만들었다. 교체는 한 번이며 첫 조회 직후 또는 두 번째 조회 직후에 일어난다. 마지막 판에서 보았을 때의 후보를 센다. 실제 교체 발생률과 알림 전달률은 여기서 추정할 수 없다.

상품 4의 할인이 끝나고 상품 397의 할인이 시작된다면 첫 100개를 읽고 다음 판의 앞 100개를 건너뛸 때 202가 빠진다. 수집한 200개는 중복 없이 오름차순이고 양 끝은 2와 400이다. 첫 조회 직후 교체한 전체 조합에서 **9,801가지**가 이와 같은 누락이다. 나머지 중 9,801가지에서는 중복이 생긴다.

| 후보를 모으는 방법 | 총 조회 행 수 | 유지 할인 누락 | 신규 할인 누락 | 종료된 후보 잔류 |
|---|---:|---:|---:|---:|
| 1쪽과 2쪽을 한 번씩 읽기 | 200 | 9,801 / 0 | 19,701 / 39,402 | 19,701 / 39,402 |
| 한 칸씩 겹쳐 읽기 | 202 | 0 / 0 | 19,502 / 39,203 | 19,701 / 39,402 |
| 1쪽을 다시 읽고 기존 1쪽 교체 | 300 | 0 / 9,801 | 0 / 19,701 | 0 / 19,701 |
| 1쪽을 다시 읽고 세 응답의 합집합 | 300 | 0 / 0 | 0 / 19,701 | 19,701 / 39,402 |

오른쪽 세 열의 각 칸은 첫 조회 직후 교체한 경우와 두 번째 조회 직후 교체한 경우의 순서다. 두 번만 읽는 방식에서 후자는 마지막 조회가 끝난 뒤의 변화다. 이때 신규 할인을 모두 놓치는 것이 자연스럽다. 한 칸씩 겹치기는 `page` 대신 `offset`을 0, 99, 198로 바꾸는 방식이다. ID 4와 6이 한꺼번에 빠지고 395와 397이 추가되면 한 칸 겹치기로도 202가 빠진다. 합집합은 새 후보를 더 찾는 대신 종료된 후보를 재확인하는 비용까지 든다. 이 표는 목록 비용까지만 비교한다.

<details>
<summary>표를 재현하는 Python 코드</summary>

```python
from collections import Counter

old = list(range(2, 401, 2))
prior = set(old)


def score(seq, new_only, gone):
    seen = set(seq)
    retained = prior - {gone}
    return (len(retained - seen), int(new_only not in seen), int(gone in seen))


def trial():
    tallies = Counter()
    for gone in old[1:-1]:
        for added in range(3, 400, 2):
            new = sorted(prior - {gone} | {added})
            mixed = old[:100] + new[100:]
            assert len(mixed) == len(new) == 200 and (mixed[0], mixed[-1]) == (2, 400)
            if score(mixed, added, gone)[0]:
                assert (prior & set(new)) - set(mixed) == {202}
                assert sorted(set(mixed)) == mixed
            tallies["duplicates"] += len(set(mixed)) != 200
            for cut in (1, 2):
                middle = new if cut == 1 else old
                for policy, seq in (
                    ("normal", old[:100] + middle[100:]),
                    ("overlap", old[:100] + middle[99:199] + new[198:]),
                    ("reread", new[:100] + middle[100:]),
                    ("union", old[:100] + middle[100:] + new[:100]),
                ):
                    for key, n in enumerate(score(seq, added, gone)):
                        tallies[policy, cut, key] += n
    return tallies


results = trial()
for k in ("normal", "overlap", "reread", "union"):
    for i in (1, 2):
        print(k, i, [results[k, i, j] for j in range(3)])
assert results["duplicates"] == results["normal", 1, 0] == 9801
pair = sorted(prior - {4, 6} | {395, 397})
overlap = old[:100] + pair[99:199] + pair[198:]
assert (prior & set(pair)) - set(overlap) == {202}
```

</details>

## 다른 플랫폼에서의 도입 경로

- **Shopify**의 [Storefront 상품 조회](https://shopify.dev/docs/api/storefront/latest/queries/products)는 [ID 정렬](https://shopify.dev/docs/api/storefront/latest/enums/ProductSortKeys)과 [커서 페이지 이동](https://shopify.dev/docs/api/usage/pagination-graphql)을 지원한다. 같은 질의·정렬에 대해 `hasNextPage`가 참일 때 `endCursor`를 다음 `after`에 전달한다. 각 상품 내부의 변형 목록도 끝까지 확인한다. [옵션별 판매 가능 여부와 비교 가격](https://shopify.dev/docs/api/storefront/latest/objects/ProductVariant)을 읽되 가격 비교만으로 개인 할인과 최종 청구액은 확정할 수 없다. 권한을 가진 판매자 앱에서는 [비동기 대량 조회](https://shopify.dev/docs/apps/build/apis/graphql-admin/bulk-operations/queries)를 초기 목록 대조에 쓰고, 이후 [웹훅과 정기 대조](https://shopify.dev/docs/apps/build/webhooks)로 누락을 찾는 방식을 비교한다. 커서를 받았다는 사실만으로 전 페이지가 같은 시점에 고정됐다고 가정하지 않는다.
- **commercetools**는 [전체 순회 권장 방식](https://docs.commercetools.com/api/general-concepts#iterate-over-all-elements)에서 ID 오름차순과 직전 마지막 ID보다 큰 항목을 요청하는 방법을 안내한다. [게시된 상품을 읽는 예시](https://docs.commercetools.com/guides/search-integration)도 이를 사용한다. 이 방식은 앞선 상품 삭제에 따른 위치 이동을 피하지만 이미 지나간 낮은 ID의 신규 할인은 다음 대조가 필요하다. 해당 기능을 WooCommerce의 단순 ID 정렬과 동일하게 취급하지 않는다.

## 판매자와 에이전트 운영자가 함께 할 시험

1. **공개 대상부터 고정한다.** 상품과 변형을 구분하고 공용 조회 주기, 할인·지점·통화 범위, 페이지당 개수, 요청·바이트·카트 예산을 기록한다. 공개 범위에 속한 모든 페이지를 같은 주기로 조회하고 관심 상품과의 대조는 에이전트 안에서만 한다. 사용자별 조회 순서, 쿠키, 식별자를 공용 요청에 붙이지 않는다. 개인 상세·카트 재확인으로 관심사가 추론될 수 있다. 사용자가 이 노출을 허용하지 않으면 개인별 요청을 보내지 않고, 공개 자료만으로 조건을 확인할 수 없는 후보는 보류한다.
2. **먼저 발송 없이 비교한다.** 같은 원장과 시간표에서 기존 순차 조회, 한 칸 겹치기, 첫 페이지 재조회 후 합집합, 전체 공개 ID 묶음을 대조한다. 유지·신규·종료를 따로 세고 재시도·변형 목록·개별 재확인까지 같은 총예산에 넣는다. 다른 판매자와 이후 기간을 검증용으로 남긴다. 조회가 늦거나 끊긴 감시도 분모에 포함한다.
3. **판 고정은 비용이 정당화될 때 추가한다.** 판매자는 매장과 범위, 판 번호, 기준 시각, 최종 사용 시각, 페이지 수와 행 수를 공개한다. 모든 페이지를 먼저 준비하고 완료한 판의 주소만 공개한다. 같은 판의 경로에서 내용을 덮어쓰지 않고, 예전 판도 허용 기한까지 유지한다. 에이전트는 매장과 범위, 판 번호, 누락된 쪽, 중복, 총수와 유효 기한을 확인한다. 판이 섞이거나 기한이 지나면 완전한 목록으로 저장하지 않는다. 미확인을 품절이나 종료로 바꾸지 않는다. 판을 고정해도 그 이후 개시한 할인을 놓칠 수 있으므로 다음 판 전달 지연까지 측정한다.
4. **전환 여부를 정한다.** 같은 동의·매장·지점·옵션·행사·총액 한도를 기준으로 양쪽 성공, 추가 성공, 기존 성공 손실, 양쪽 누락을 집계한다. 합집합의 중복 후보는 한 번만 평가하고 표시 직전 철회, 현재 재고·자격, 수량, 배송비 포함 총액, 남은 기한을 재검사한다. 예산 초과, 다른 옵션, 승인 없는 개인 조회, 철회 후 표시, 종료 후 표시가 한 건이라도 생기면 확대를 멈춘다. 검증 기간에 같은 예산으로 제때 확인한 유효 후보가 늘어날 때만 동의한 이용자의 실제 기기 표시 시험으로 넘어간다. 기존 수신 경로를 유지하고 기회별로 한 방식만 발송한다.

이 문서의 플랫폼 비교는 공식 문서와 WooCommerce 보관 코드에 근거한다. 위 조합 실험은 로컬 계산이며 다른 상점의 카탈로그, 라이브 캐시나 사용자 기기를 조회하지 않았다.

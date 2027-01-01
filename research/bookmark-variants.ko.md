# 기본 WooCommerce로 사용자가 고른 옵션을 다시 찾기

2026년 12월 27일 · [측정 전 계획](bookmark-variants-plan.ko.md) · [합성 응답 기록](../results/measured/bookmark-variants.json)

**부모 최저가는 일곱 조건 모두 8만 원이었다. 사용자가 고른 queen의 첫 카트는 12만 원이었다.** 10만 원 한도에서 배송 포함 금액과 원래 옵션이 동시에 맞는 조건은 8만 5천 원으로 내린 시점과 같은 조건을 다른 주소 형식으로 확인한 대조였다. 두 조건은 주소 형식을 달리한 같은 가격이다. 이를 독립적인 할인 두 건으로 세면 안 된다.

## 어떤 정보를 보관해야 하나

WooCommerce 11.4.1만 활성화한 WordPress 7.2에서 합성 침대 하나와 세 옵션을 만들었다. 현재 방문에서 명시적으로 고른 옵션을 저장한다고 가정했다. 부모 10·BED, 자식 12·BED-QUEEN, size=queen, 해당 매장의 옵션 주소를 함께 대조했다. 매장 지원 여부와 각 상품의 선택값은 별개다.

- 일반 상품 목록에 자식 ID 11, 12, 13만 요청하면 일곱 조건에서 모두 빈 배열이었다. 같은 요청에 `type=variation`을 넣으면 세 행 모두 돌아왔다. `GET /wc/store/v1/products?type=variation&include=11,12,13&orderby=include&per_page=3`에 해당하는 요청으로, PHP에서 include를 정수 배열로 넘겼다. 자식 12 단건 결과와 목록의 해당 행은 기록한 필드에서 일치했다.
- 자식의 `attributes`와 `variations`는 비어 있다. 자식의 `variation`은 표시 문구다. `GET /wc/store/v1/products/10`에서 부모의 `variations[]`가 제공하는 ID별 이름·값 쌍과 자식의 `parent`, ID, SKU, 옵션 주소를 확인한다. 동명이거나 대응이 모호하면 보류한다. 이 방식을 쓰면 부모 정보 확인에 별도 읽기 비용이 든다.
- 기본 주소는 `/?product=example-options&attribute_size=queen`, 고유주소 설정 시 `/product/example-options/?attribute_size=queen`이었다. 기본 옵션 폼에 요청값을 넣고 PHP가 렌더링한 선택 항목과 폼 내부의 옵션 ID를 읽었다. 두 주소 형식을 별도 방문으로 취급했다. 주소 변경 뒤 자동으로 관심 항목을 이전하는 기능은 검증하지 않았다.

## 가격만 맞아도 잘못 고르는 경우

각 행은 자식 ID 12를 새로 조회했다. 위험을 확인하기 위해 속성이나 SKU가 변한 경우에도 대조용 카트는 별도로 만들었다.

| 조건 | ID 12의 실제 크기와 SKU | 단가 | 배송 포함 | 판정 |
|---|---|---:|---:|---|
| 처음 저장 | queen · BED-QUEEN | 120,000 | 120,000 | 한도 초과 |
| 첫 인하 | queen · BED-QUEEN | 90,000 | 105,000 | 배송비로 초과 |
| 추가 인하 | queen · BED-QUEEN | 85,000 | 100,000 | 일치 |
| 품절 | queen · BED-QUEEN | 85,000 | 산출 중단 | 재고 없음 |
| 속성 교환 | single · BED-QUEEN | 85,000 | 100,000 | 크기 변경 |
| SKU 교환 | queen · BED-SINGLE | 85,000 | 100,000 | SKU 변경 |
| 복원 후 고유주소 | queen · BED-QUEEN | 85,000 | 100,000 | 일치 |

속성 교환 때 ID 12의 새 카트는 추가 인하 때와 모든 저장 필드가 같았다. 원래 주소에서 queen을 찾아가면 이제 11번이 선택되어 95,000원이 나온다. SKU 교환 때 BED-QUEEN만 조회해도 11번의 95,000원이 나온다. **새 카트가 예산에 맞아도 이전에 선택한 상품인지는 따로 확인해야 한다.** 품절 queen과 king은 모두 구매 가능 표시가 참이어서 재고를 따로 봐야 했다.

## 검증 범위와 재현

[PHP 측정기](../optional/bookmark_variants.php)가 격리된 CLI 안에서 Store API를 직접 호출했다. [비회원 카트](../optional/woo/rest.php)는 각 확인을 새 프로세스에서 시작한다. 자식 단건 확인 후 빈 카트 조회, 합성 국내 배송지 설정, 수량 하나 추가 순으로 실행했다. 품절과 잘못된 부모 입력은 단건 응답을 읽은 코드에서 차단했다. 장바구니 추가 API의 거부 응답으로 해석할 수 없다. 세금·쿠폰 없이 10만 원 이상 무료 배송을 적용했다. 주문은 0건이다.

한 매장, 한 상품의 커스텀 속성 하나로 한정했다. 복수 속성, 공통 분류, 아무 옵션이나 허용하는 설정, 대형 옵션 목록, 변경 도중 읽기, 외부 HTTP와 브라우저 실행, 실제 알림률은 이 측정의 범위 밖이다. 합성 배송지와 세션, 헤더, 원본 HTML은 결과에 담지 않았다. 가상 매장 상품 링크는 남겼다.

```sh
python3 -B -m optional.bookmark_variants
python3 -B -m unittest discover -s tests -p 'test_bookmark_variants.py'
python3 -B -m optional.bookmark_variants --measure
```

처음 두 명령은 저장본만 읽는다. 마지막 명령은 로컬 Woo 실험 환경과 사설 DB 소켓이 필요하다. [측정 코드](../optional/bookmark_variants.py)가 일회용 매장을 새로 만들고 결과를 저장본과 대조한다.

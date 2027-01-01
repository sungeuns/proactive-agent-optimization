# Google 상품 데이터를 Woo 할인 감시 대상에 연결하기

**기본 변환을 쓰는 매장은 상품별 대응표를 다시 작성하지 않고 첫 후보 목록을 만들 수 있다.** 판매자가 승인한 매장·라벨·언어에서 `gla_숫자`의 숫자를 Woo 상품 ID 후보로 꺼내고, 각 ID의 현재 상품 주소와 Google `link`가 정확히 같은지 확인한다. 이번 시험에서 이렇게 찾은 13개 중 SKU가 명확한 단순 상품은 5개였다. 이 5개의 관리자용 정가·할인가·예약 시작·종료는 Google 요청과 전부 일치했다.

단, 매장이 상품 ID와 주소를 함께 덮어쓰면 다른 상품의 **요청 본문 전체가 동일**해질 수 있었다. 출처를 모르는 파일이나 사용자 지정 매핑은 변환 시점의 원본 상품을 별도로 확인해야 한다. 기존 관찰에서 [피드 식별자가 매장 사이에서 겹친 사례](feed-export.ko.md)도 있었다.

[사전 계획](launch-woo-plan.ko.md) · [매장 관측](../results/launch-woo.json) · [변환 원본 관찰](../results/launch-woo-observed.json) · [관리자 대조 자료](../results/launch-woo-pair.json)

## 매장에 요청할 최소 정보

1. 매장별로 신뢰하는 판매자 원본과 HTTPS 주소, 피드 라벨과 언어를 지정한다. 실험 매장은 `offerwatch.invalid`, `KR`, `en`이다. 기본 매핑을 유지하는지 확인한다.
2. 기본 매핑에서는 ID 후보들을 `GET /wc/store/v1/products?include=10,11,15,16,17&per_page=100` 같은 형태로 조회한다. 반환 순서와 무관하게 ID, 주소, 일반 상품 여부, 상위 ID, SKU, GTIN을 확인한다. 단순 상품에 한정할 때는 `type=simple`, `parent=0`, Google의 `itemGroupId` 없음, SKU가 비어 있거나 `0`이 아님을 요구한다. 중복, 누락, 주소 불일치는 보류한다. GTIN이 있으면 `productAttributes.gtins`와 `global_unique_id`를 대조한다. 관측한 상품 밖의 유일성은 별도 확인이 필요하다.
3. 판매자 내부에서 [Woo 관리자용 대조 자료](../results/launch-woo-pair.json)를 확인한다. 가격과 예약 양쪽 경계, 공개·재고 상태를 검사한다. 임시 매장에서 일반 방문자는 [같은 경로로 401](../results/launch-woo-admin.json)을 받았다. 이 권한을 소비자에게 넘길 필요는 없다.
4. 사용자 지정 식별자가 있다면 변환 시점에 Woo 상품 ID와 SKU를 읽어 검산한다. 저장 후에는 원래 매장·ID·SKU·주소를 함께 유지하고 변경 시 자동 승계하지 않는다. 상품을 찾은 사실만으로 알림 권한이나 현재 할인 성립을 판단할 수 없다.

## 어떤 조합에서 다른 상품을 찾았나

동일한 이름·금액·시간을 가진 상품들로 차이를 줄였다. 표의 숫자는 **원본 ID 적중 / 다른 ID 오인 / 보류** 순이다. 왼쪽은 단순 상품 8개와 변형 5개, 오른쪽은 실제 변환 필터를 바꿔 한 건씩 실행한 대조다. 필터 대조는 동시에 게시한 목록이 아니다. 기본 쿼리 주소와 일반 고유주소에서 같은 수치가 나왔다.

| 연결 방법 | 기본 13건 | 필터 대조 11건 |
|---|---:|---:|
| offerId를 SKU로 조회 | 0 / 1 / 12 | 1 / 1 / 9 |
| gla_ 다음 숫자를 Woo ID로 사용 | 13 / 0 / 0 | 4 / 4 / 3 |
| 전체 주소가 정확히 한 건 | 10 / 0 / 3 | 4 / 4 / 3 |
| gla_ ID와 주소 일치 | 13 / 0 / 0 | 1 / 2 / 8 |
| 위 조건과 단순 상품·SKU 기준 | 5 / 0 / 8 | 0 / 2 / 9 |
| 여기에 GTIN도 대조 | 5 / 0 / 8 | 0 / 1 / 10 |
| 변환 원본 관찰 후 단순 상품·주소·SKU·GTIN 대조 | 5 / 0 / 8 | 3 / 0 / 8 |

정답은 변환기에 넘긴 Woo 객체의 ID다. 변형 상품의 링크를 열면 그 옵션이 실제로 고정 선택된다는 뜻은 아니다. 이 표는 설치된 매장의 오인 확률을 추정하지 않는다.

- **상품 번호와 SKU가 엇갈렸다.** 상품 10의 Google ID `gla_10`은 상품 11의 실제 SKU였다. `sku=gla_10`은 상품 11만 돌려줬다. 11번의 SKU를 기존 10번과 같은 `LAMP-A` 또는 `lamp-a`로 설정하려는 일반 호출은 `product_invalid_sku`로 거절됐다. 반면 이 매장의 Woo 객체 저장으로 단순 상품 13과 14에 문자열 `0`을 모두 저장할 수 있었다. `sku=0` 조회는 기본 상품 목록 9개를 반환했고 내부 SKU 검색은 13만 골랐다.
- **옵션이 부모 SKU를 물려받았다.** 부모 18과 변형 19·20의 공개 SKU는 모두 `KIT-77`이었다. 두 변형의 저장 SKU는 빈 문자열이었다. `sku=KIT-77`로 찾으면 부모 18만 나왔다. 자체 SKU가 있는 `KIT-L`은 변형 21을 반환했다.
- **옵션 URL의 조건도 겹쳤다.** 변형 19·23은 서로 다른 SKU인데 주소가 모두 `/product/kit/?attribute_size=small`이다. 같은 속성을 Woo 객체 저장으로 두 번 만든 대조다. Woo 내부 옵션 선택 함수는 small에 19를 골랐다. 모든 크기를 허용한 22의 주소는 부모 18과 같았다. `itemGroupId=18`이나 옵션 쿼리를 지운 URL로는 구별할 수 없다.
- **SKU 변경은 변환 파일에 나타나지 않았다.** 10번을 `LAMP-A`에서 `LAMP-R`로 바꾸면 Store API와 판매자 훅에는 새 SKU가 보였지만 기본 ProductInput 본문의 해시는 그대로였다. 저장된 이전 승인을 재사용하려면 기존 SKU와 다시 대조해야 한다.

### 등록 전 원본을 자동으로 확인하는 방법

Google for WooCommerce 3.14.0의 [WCProductInputAdapter](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php)는 상품 ID 필터와 속성 필터를 별도로 호출한다. 시험에서는 `woocommerce_gla_get_google_product_offer_id`와 `woocommerce_gla_product_attribute_values`로 형식을 바꿨다. 10번을 11번의 Google ID와 주소로 동시에 바꾸자 정상 11번의 요청과 동일했다. 같은 방식으로 GTIN이 있는 15번을 16번으로 바꾼 대조는 GTIN 불일치로 걸러졌다.

추가 격리 매장에서는 `woocommerce_gla_product_attribute_values`의 마지막 우선순위에 읽기 전용 콜백을 붙였다. 실제 상품 객체에서 ID와 저장 SKU를, 어댑터에서 Google ID·라벨·언어를 꺼내고 필터 입력을 그대로 반환했다. 변환 완료 후 실제 링크와 최종 ID를 따로 대조했다. 별도 매장의 동일 72건은 원본 요청과 모두 같은 해시였다. 별칭 `shop-alpha`, `11`, `LAMP-A`는 세 가지 독립 설정에서 모두 10번과 연결됐다. 기본처럼 보이는 `gla_11`은 원본 10번과 달라 보류했다. 실제 배치에서는 같은 키에 여러 원본이 묶이는지와 필터 이후 최종 변환값도 확인해야 한다.

## 공개 조회와 판매자 조회의 차이

일반 고유주소 단계에서 상품 10~23을 모두 요청한 `include` 응답은 단순 상품과 부모만 9건, JSON 5,089바이트였다. 변형 19~21만 같은 방법으로 요청하면 빈 배열이었다. `type=variation`을 추가하면 14개 중 변형 5건만 2,788바이트로 반환했다. `type=variation&parent=18`도 같은 5건이었고 `/products/19`로 직접 조회해도 19번이 나왔다. 이 수치는 내부 REST 응답 직렬화 바이트이며 헤더와 전송 압축은 제외했다. [주소 단독 조회 실험](url-woo.ko.md)에서 발견한 한글·숫자 슬러그 문제를 피하도록 ID 기반으로 조회했다.

별도 임시 매장에서 관리자 권한을 설정한 뒤 `GET /wc/v3/products`를 내부 호출해 상품 10·11·15·16·17의 지정 필드 13개를 받았다. 5건이 요청 순서와 반대로 왔다. Google 원본과 비교하면 정가 120,000원, 할인가 97,500원, UTC 시작 2032-01-02 01:02:17, 종료 03:04:59가 모두 일치했다. 슬러그가 한글인 17번의 퍼센트 인코딩까지 같았다. `at`은 실제 수집 시각과 별개로 첫 할인 하루 전을 가정한 재검산 기준이다. 관리자 응답의 `*_gmt` 필드는 시간대 표시가 없는 UTC 문자열이다. 비회원 Store API에는 같은 시점에 활성 할인이 없고 단가는 120,000원으로 표시됐다.

## 검산과 재현

WordPress 7.2, WooCommerce 11.4.1과 고정된 Google for WooCommerce 3.14.0 아카이브를 사용했다. [수집기](../optional/woo/launch.py)와 [매장 코드](../optional/woo/launch.php)가 세 단계에서 원본 13개와 필터 대조 11개씩을 변환했다. 같은 매장의 기본 주소, 일반 고유주소, SKU 교체 뒤 일반 고유주소 세 상태다. 추가 매장에서 [읽기 전용 관찰 기록](../results/launch-woo-observed.json)을 만들고 [세 번째 매장](../optional/woo/launch_pair.php)에서 단순 상품 5쌍을 얻었다. 모두 임시 DB, PHP 내부 REST, 로컬 변환기 실행이었다. 외부 발행·승인·고객 계정·주문·실제 페이지 선택·알림은 시험하지 않았다.

[검산기](../optional/launch_woo.py)는 생략한 공통 속성을 복원해 72개 요청의 해시를 대조한다. [테스트](../tests/test_launch_woo.py)에는 상품 번호, GTIN, 변형, 시각, 권한, 원본 관찰 기록이 바뀐 조건이 포함된다.

```sh
python3 -B -m optional.launch_woo
python3 -B -m unittest tests.test_launch_woo
```

[기존 변환 실험 런타임](feed-export.ko.md)이 있으면 아래 명령이 각 자료를 새로 측정해 교체한다. 고정된 2032년 행사가 미래인 조건이 필요하다.

```sh
python3 -B -m optional.woo.launch --measure
python3 -B -m optional.woo.launch --measure --observe
python3 -B -m optional.woo.launch_pair --measure
```

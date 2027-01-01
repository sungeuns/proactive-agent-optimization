# 상품 URL 하나로 관심 상품을 등록할 수 있나

**이미 받은 URL과 정확히 같은 상품 링크를 찾아 ID로 연결한다.** WooCommerce 매장 한 곳에서 주소 형식을 세 번 바꿔 확인했다. WordPress 상품 목록에서 URL과 ID를 연결하고 WooCommerce로 재조회하면 30건 모두 원래 상품을 찾았다. 그중 두 주소는 실제 페이지가 404였고 세 건은 SKU가 비어 있었다. 이 실험에서 페이지와 SKU를 모두 확인한 등록 후보는 **25건**이었다. 틀린 경로나 상품이 아닌 페이지 20건은 전부 보류했다.

[관측 기록](../results/url-woo.json) · [실험과 재판정](../optional/url_woo.py) · [WordPress 내부 실행](../optional/url_woo.php) · [회귀 검사](../tests/test_url_woo.py)

**URL 한 개만 주는 경우도 별도로 확인했다.** [두 번째 설치의 개별 조회 기록](../results/url-woo-single.json)에서 각 조회에는 일반 고유주소 하나만 넘겼다. 상품 페이지가 알려 주는 REST 루트, WordPress의 단일 슬러그 조회, WooCommerce의 ID 조회를 차례로 사용했다. 10개 모두 ID와 실제 SKU 값을 확인했고 빈 SKU 1개를 보류했다. 잘못된 주소 6개 중 WooCommerce 조회까지 진행한 건은 없었다. 일반 페이지 `/lamp-42/`도 상품 목록에서 한 행이 나왔지만 링크가 `/product/lamp-42/`였기 때문에 중단했다.

## 에이전트가 확인할 순서

1. 판매자가 공개한 상품 페이지에서 [WordPress의 REST 루트 표시](https://developer.wordpress.org/rest-api/using-the-rest-api/discovery/)를 찾는다. 이 설치의 기본 주소에서는 `rel="https://api.w.org/"` 링크가 `/index.php?rest_route=/`를, 고유주소에서는 `/wp-json/`를 가리켰다. 기본 주소의 상품 URL은 `/?product=lamp-42`였다.
2. 이 테마에서 단일 상품의 `canonical`, `shortlink`의 `?p=10`, `alternate`의 `application/json` 링크 끝 `wp/v2/product/10`, 본문의 `postid-10`, 주 구매 버튼의 `name="add-to-cart" value="10"`이 일치했다. 이 값은 모두 읽기만 했다. 구매 버튼을 누르거나 상품을 장바구니에 넣지 않았다.
3. 같은 매장의 여러 주소는 WordPress 상품 목록에서 `slug`로 후보를 찾고, 반환된 `link`를 원래 URL과 대조해 ID를 모은다. 그런 다음 [WooCommerce Store API 상품 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에서 해당 ID들을 `include`로 조회하고 `id`, `sku`, `permalink`를 확인한다. 아래는 실험에 쓴 상품 중 두 개를 조회하는 예다. [필드 선택](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)에 `slug`를 별도로 넣으면 이 설치에서는 두 API 모두 저장된 슬러그를 제공했다.

```text
/wp-json/wp/v2/product?per_page=100&_fields=id,link&slug=lamp-42,lamp-%ED%95%9C%EA%B8%8042
/wp-json/wc/store/v1/products?_fields=id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder&per_page=100&include=10,11
```

4. 링크가 같은 행이 하나인지, 해당 ID가 한 상품만 가리키는지 확인한다. 원래 주소·페이지·응답의 ID나 링크가 어긋나면 보류한다. 이 실험은 문자열을 그대로 대조했다. 실제 입력에 있을 수 있는 추적 파라미터, 도메인 이전, 인코딩 대소문자 차이는 정규화하지 않았다. 일치하더라도 가격 알림 동의는 별도로 필요하다.
5. 최초 확인 후에는 매장·ID·SKU를 보존한다. 기존 10번 상품을 다른 슬러그로 옮기고 18번 상품에 `lamp-42`를 할당하자 같은 URL의 실제 본문, JSON-LD와 Store API가 모두 18번으로 바뀌었다. 기존 관심 등록을 자동 승계하면 다른 상품을 추적한다.

## 같은 10개 상품을 세 주소로 관측

| 확인한 속성 | 기본 쿼리 주소 | /product/ 아래 | /shop/카테고리/ 아래 |
|---|---:|---:|---:|
| WooCommerce 여러 slug 조회에서 올바른 ID·SKU·링크를 찾음 | 8 | 8 | 8 |
| WooCommerce 단건 경로 `products/{slug}`로 올바른 상품을 찾음 | 8 | 8 | 8 |
| WordPress 여러 slug → 링크 확인 → WooCommerce ID 조회 일치 | 10 | 10 | 10 |
| 실제 요청이 해당 주 상품 페이지로 열림 | 10 | 10 | 8 |
| 열린 페이지에서 JSON-LD의 SKU가 실제 SKU와 일치 | 8 | 8 | 6 |
| 열린 페이지에서 SKU가 비어 있지 않고 ID 근거까지 일치 | 9 | 9 | 7 |
| 잘못된 주소 대조군에서 등록 후보로 판정 | 0/6 | 0/6 | 0/8 |

상단 세 행의 비교 대상은 저장된 원래 상품이다. 빈 SKU를 그대로 돌려줬다면 그 값 자체는 정확하다고 셌다. 등록 후보 단계에서는 SKU가 필요한 관찰 도구를 가정해 빈 값은 보류했다. 별도 판매자 플러그인이나 전용 마크업은 추가하지 않았다.

### 검색 결과가 한 개여도 틀린 사례

- **한글.** `lamp-한글42`는 11번, `lamp-42`는 10번이다. Store API 목록의 `slug`에 한글을 한 번 인코딩해 보내면 0건이었다. URL의 퍼센트 표기를 다시 인코딩한 `lamp-%25ed%2595%259c%25ea%25b8%258042`는 서버에서 `lamp-42`가 되어 10번만 반환했다. `전등`을 같은 방식으로 이중 인코딩하면 조건이 빈 문자열이 되어 전체 111개 중 첫 10개가 나왔다. 실험 버전 `src/StoreApi/Routes/V1/Products.php`가 목록의 슬러그에 [퍼센트 인코딩 문자를 제거하는 sanitize_text_field](https://developer.wordpress.org/reference/functions/sanitize_text_field/)를 적용하는 동작과 맞는다. 한글 단건 경로와 WordPress 목록은 원래 상품을 찾았다.
- **숫자.** 슬러그 `10`은 17번 상품이다. WooCommerce의 단건 경로 `products/10`은 10번을 반환했고 `products/2026`은 404였다. 추가로 카테고리 포함 고유주소 `/shop/home/lighting/2026/`는 WordPress가 내부적으로 `product_cat=home&product=lighting&page=2026`으로 해석해 상품 페이지가 열리지 않았다. `10`도 같았다. API 두 곳은 해당 URL을 여전히 정상 링크로 반환했다. 숫자와 하이픈이 섞인 `12-34`는 열렸다.
- **0, 충돌, 빈 SKU.** 요청한 슬러그 `0`은 저장 시 `lab-lamp-zero`로 바뀌었다. 목록에 직접 `slug=0`을 요청하면 WooCommerce는 전체 111개 중 10개를, WordPress는 0개를 반환했다. 다른 카테고리에서 같은 슬러그 `lamp-42`를 요청한 두 번째 상품은 `lamp-42-2`로 저장됐다. 상품의 SKU가 빈 문자열 또는 문자열 `"0"`일 때 JSON-LD의 `Product.sku`는 각각 숫자 ID 16, 19였다. Store API의 실제 문자열 값과 달랐다. 로컬 `includes/class-wc-structured-data.php`의 대체값 처리와 일치한다.
- **관련 상품과 잘못된 경로.** 열린 28개 페이지 중 25개에서 첫 `data-product_id`는 다른 상품의 ID였다. 나머지 세 페이지에는 해당 속성이 없었다. 주소 대조군에는 같은 슬러그의 일반 페이지, 잘못된 접두어·카테고리, 잘린 주소 등을 넣었다. 6건은 301 응답이었다. `/product/lamp-4/`가 `/product/lamp-42/`로 이동하는 사례처럼 원래 입력과 대상이 달라질 수 있어 이동은 따라가지 않았다.

## 100개와 페이지 경계

카테고리가 포함된 주소로 추가 상품 101개를 만들었다. 그중 100개를 섞어 조회했다. 공개 HTML을 100번 읽는 비용은 이 비교에 들어있지 않다.

| 100개 조회 | 반환 개수 | 순서만 맞춰 연결했을 때 잘못된 개수 | 경로와 쿼리 바이트 | 응답 JSON 바이트 |
|---|---:|---:|---:|---:|
| WooCommerce slug | 100 | 100 | 1,127 | 46,522 |
| WordPress slug | 100 | 97 | 1,056 | 8,222 |
| 위 WordPress 응답의 링크에서 얻은 ID로 WooCommerce include | 100 | 100 | 451 | 46,522 |
| WooCommerce slug 오름차순 요청 | 100 | 98 | 1,150 | 46,522 |

모두 실제 100개 ID 집합은 같았다. 순서가 틀린 개수는 이 실행의 값이다. 같은 시각에 저장된 상품의 정렬 순서는 반복 실행에서 달라질 수 있다. 기본 페이지 크기는 10이었고 [WordPress 페이지 수 제한](https://developer.wordpress.org/rest-api/using-the-rest-api/pagination/)을 넘겨 `per_page=101`로 요청하면 두 API 모두 400이었다. WooCommerce에 101개 슬러그를 넣고 `per_page=100`으로 두 페이지를 요청하면 100개와 1개를 빠짐없이 돌려줬다. 긴 한글 URL이나 프록시의 길이 상한까지 검증한 결과는 아니다.

## 재현과 한계

```sh
python3 -B -m optional.url_woo
python3 -B -m optional.url_woo --single
python3 -B -m unittest discover -s tests -p 'test_url_woo.py'
```

로컬 실측을 다시 하려면 [격리 환경](../optional/woo/runtime.py)에 맞는 설치 파일을 준비한 뒤 `python3 -B -m optional.url_woo --measure`를 실행한다. 개별 조회 실측은 여기에 `--single`을 추가한다. 각 명령은 해당 원자료를 덮어쓴다. 원자료의 `pages`에는 주 상품 식별에 쓰는 속성만 남겼다. API의 `rows`는 상품별 값, `common`은 한 응답 안의 모든 행에 동일했던 나머지 값이다. `uri`는 전송 경로와 쿼리, `slug`는 서버에서 해석한 조건이다.

WordPress 7.2와 WooCommerce 11.4.1, 기본 테마 ipsum, 공개 단순 상품, 원화, 비로그인 조건에서 측정했다. 첫 설치에서는 주소 설정을 순서대로 바꿨고 개별 조회는 별도 설치에서 실행했다. 독립 매장 30곳의 결과로 해석할 수 없다. 요청마다 새 PHP 프로세스가 WordPress의 주소 해석과 실제 테마 또는 REST 서버를 실행했다. 기본 REST 실행 직후 종료되는 부분만 실험용으로 분리해 `serve_request` 출력을 수집했다. 외부 네트워크·CDN·플러그인 추가·인증 제한·실제 광고 클릭·실제 알림은 시험하지 않았다.

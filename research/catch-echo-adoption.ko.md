# 새로 요청한 상품 목록에 이전 배송비가 남는 이유

2026년 12월 29일 · [실험 계획](catch-echo-plan.ko.md) · [이전 배송료 실험](catch-fare.ko.md) · [공동 조회 시점](catch-pool-adoption.ko.md)

**기본값은 마지막 견적이 끝난 뒤 판매자가 지정한 원본에서 다시 확인하는 것이다.** 현재 정책을 읽는 경로가 이미 있다면 바로 쓴다. 요청별 확인값은 같은 주소에서 예전 응답 전체가 돌아올 수 있고, 판매자와 비서가 그 실수를 함께 감지하려는 경우에 시험할 만하다. 확인값이 맞아도 서버가 읽은 가격과 배송 정책의 최신성은 따로 점검해야 한다.

## 한 초 안에 바뀐 세 건

[무료배송 기준 인하 기록](../results/measured/catch-fare.json)과 [인상 기록](../results/measured/catch-fare-repeat.json)에서 `groups[0].view`와 `last`를 SKU로 대조했다. 각 실행에서 여섯 상품의 두 목록은 배송료 확장을 빼면 같았다. 달라진 값은 WX-1·2·3의 배송료였다.

| 무료 기준 | 첫 목록 요청과 수신 | 최초 견적 6건 완료 | 정책 변경 시작 | 마지막 목록 요청과 수신 | 첫 본문을 잘못 재사용했을 때 |
|---|---:|---:|---:|---:|---|
| 96,000원 → 93,000원 | 5~120ms | 241ms | 260ms | 492~555ms | 3건이 각각 4,000원 비쌈 |
| 93,000원 → 96,000원 | 5~103ms | 214ms | 234ms | 482~544ms | 3건이 각각 4,000원 저렴함 |

각 행의 기준은 그 실행의 방문 예정 시각 `t`다. 첫 조회와 마지막 조회가 같은 UTC 초 안에 끝났다. [저장 자료 재생 검사](../tests/test_catch_fare.py)에서 첫 본문에 마지막 요청·수신 시각을 붙이고 호스트가 잘못 `fresh=true`를 선언하면 양방향 모두 여섯 건이 일치 판정을 받는다. 첫 요청 시각을 그대로 쓰면 여섯 건 모두 견적보다 앞선 응답으로 걸러진다. `fresh=false`이면 비교를 거절한다.

이 표는 실제 저장된 두 시점 사이에 **본문 교체를 가정한 재생**이다. [당시 목록 수집기](../optional/catch_gap_shop.php)는 [WordPress 내부 요청](https://developer.wordpress.org/reference/functions/rest_do_request/)에 필드 선택을 적용했다. CDN 적중률, 실제 HTTP 헤더 또는 고객의 수신 기록은 이 두 파일에서 알 수 없다.

## 먼저 기존 재검증을 쓸 수 있는지 본다

재사용이 허용된 목록이라면 제품 가격·재고·할인 시작과 종료·배송 정책·공개 범위가 달라질 때마다 원본의 검증값도 달라지는지 확인한다. 조건이 맞으면 견적 후 같은 매장·조건·상품 집합의 저장본을 원본에 재검증한다. [HTTP 304 처리](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.3.4)는 어떤 저장본이 검증됐는지 연결할 수 있어야 한다. [If-None-Match](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)는 약한 비교를 사용한다. 단가만 같은 두 응답을 매장이 동등하게 취급하면 배송 포함 총액을 검증할 수 없다. 매번 새 확인값을 요구하는 실험 경로에서는 본문 없는 304를 받으면 보류한다.

**WooCommerce 11.4.1의 기본 상품 목록 수정 시각에는 배송비 설정이 빠진다.** 설치본의 [Products.php](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Products.php#L74-L99)가 넣는 `Last-Modified`는 [ProductQuery.php](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php#L400-L435)에서 전체 상품과 변형의 `MAX(post_modified_gmt)`로 계산한다. [삭제 조건](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-post-data.php#L197-L201)도 상품과 변형의 포스트 캐시에 연결된다. [실험의 무료 기준 변경](../optional/catch_fare.php)은 옵션과 배송 캐시 버전을 바꾼다. 이 시각만 비교하면 배송비 변경을 놓칠 수 있다. 반대로 감시 대상 밖 상품의 수정으로도 전체 시각이 바뀔 수 있다. 기본 경로가 이 조건으로 자동으로 304를 반환한다는 의미는 없다.

## 각 경로에서 실제로 확인되는 것

| 관찰 또는 설정 | 해석과 조치 |
|---|---|
| 요청의 `Cache-Control` | [RFC 9111 §5.2.1](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.1)에서 요청 지시는 권고다. `no-cache`는 저장본을 쓰기 전 원본 검증을 요청한다. `no-store`는 [이미 저장된 응답의 사용을 막지 않는다](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.1.5). |
| 응답의 `Cache-Control` | 인자를 붙이지 않은 [no-cache](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.4)는 저장이 가능하되 재사용 전 검증이 필요하다. [no-store](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.5)는 준수하는 캐시에 해당 요청·응답의 저장과 다른 요청에 대한 재사용을 금지한다. 경로 전환 시 남아 있는 이전 저장본도 별도 무효화한다. |
| 상태 200, `Age`, `Date` | [Age](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.1)는 생성·검증 이후의 추정 경과 초다. 0이라도 헤더가 있다면 해당 요청을 위해 원본에서 새로 생성·검증했다고 볼 수 없다. 없어도 원본 접촉은 증명되지 않는다. [Date](https://www.rfc-editor.org/rfc/rfc9110.html#section-6.6.1)는 메시지 생성 시각의 근사치다. 위 두 실행처럼 같은 초에 바뀐 값을 구별하거나 내부 조회 시점을 정하는 데 부족하다. |
| 브라우저와 서비스 워커 | [Fetch의 cache 모드](https://developer.mozilla.org/en-US/docs/Web/API/Request/cache)에서 `no-store`는 브라우저 HTTP 캐시를 건너뛰고 갱신하지 않는다. [서비스 워커](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/fetch_event)는 직접 응답할 수 있고 [Cache API](https://developer.mozilla.org/en-US/docs/Web/API/Cache)는 HTTP 캐시 지시를 자동으로 따르지 않는다. 최종 확인 경로는 오프라인 저장본이나 백그라운드 갱신 중인 구판으로 대신하지 않는다. |
| 역방향 프록시와 CDN | NGINX의 [proxy_cache_bypass](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_bypass)는 캐시에서 꺼내지 않는 조건, [proxy_no_cache](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_no_cache)는 새 응답을 저장하지 않는 조건이다. [기본 캐시 키](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_key)에는 임의 요청 헤더가 없다. CloudFront에서는 [방문자의 요청 지시](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/Expiration.html)만으로 원본 조회를 강제할 수 없고 [최소 TTL](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cache-key-understand-cache-policy.html)이 양수면 응답에 `no-store`가 있어도 저장될 수 있다. |

## WordPress 원본 안에 남는 두 가지 위험

1. **기본 헤더의 적용 대상.** WordPress 7.2에서 [REST 캐시 방지 여부](https://developer.wordpress.org/reference/hooks/rest_send_nocache_headers/)는 기본적으로 로그인 여부에 달려 있다. [헤더 생성 함수](https://developer.wordpress.org/reference/functions/wp_get_nocache_headers/)에 `no-store`가 들어 있어도 익명 상품 목록에 자동 적용된다고 가정할 수 없다. Woo의 [카트 경로](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/AbstractCartRoute.php#L178-L186)에는 명시적 지시가 있다. [공개 상품 경로](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)의 최종 헤더를 별도로 검사한다.
2. **낡은 데이터로 새 응답 만들기.** [상품 조회](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php#L379-L391)는 포스트 캐시를 준비한 뒤 상품을 가져온다. [배송료 확장](../tools/offerwatch_catch_fare.php)은 [get_option](https://developer.wordpress.org/reference/functions/get_option/)에서 설정을 읽는다. 여기에는 일괄 로드된 옵션과 개별 옵션 캐시가 개입한다. [기본 객체 캐시](https://developer.wordpress.org/reference/classes/wp_object_cache/)는 요청 안에서 유지되며 플러그인에 따라 요청 사이에도 지속된다. [wp_cache_get의 강제 갱신](https://developer.wordpress.org/reference/functions/wp_cache_get/)도 영속 캐시에서 로컬 값을 갱신할 수 있다. 새 프로세스나 새 확인값만으로 DB의 현재 상태가 보장되지는 않는다.

예를 들어 [rest_pre_dispatch](https://developer.wordpress.org/reference/hooks/rest_pre_dispatch/)가 이전 목록을 반환하고 [rest_post_dispatch](https://developer.wordpress.org/reference/hooks/rest_post_dispatch/)에서 새 값을 덧붙이면 모든 상품의 확인값이 맞을 수 있다. 이 경우 응답 매칭에 성공해도 합계가 틀린다. 원본에서는 실제 요금 변경을 기준으로 상품 목록과 독립 카트가 언제 같은 값으로 바뀌는지 확인한다. 요금이 오를 때와 내릴 때, 변경 직후와 캐시 만료 뒤를 나눠 기록한다.

## 판매자가 시험할 최소 범위

- 일반 탐색은 기존 캐시를 유지한다. 최종 확인만 판매자가 허용한 원본 경로로 분리한다. [공개 Store API](https://developer.woocommerce.com/docs/apis/store-api/)에는 승인한 공개 상품만 사용한다. 주소, 카트·계정 토큰, 사용자 예산과 관심 목록은 넣지 않는다.
- 같은 공개 그룹을 확인할 견적이 모두 끝나면 이번 요청에만 쓸 임의 값을 만들고 요청 헤더로 전달한다. 재시도에는 새 값을 쓴다. 한 그룹은 한 값으로 충분하다. [WordPress nonce](https://developer.wordpress.org/apis/security/nonces/)는 유효 기간에 재사용될 수 있다. 요청 대응 확인값으로 쓰지 않는다.
- 판매자는 검토한 상품 조회 경로에서 해당 요청에 속한 값을 상품별 본문에 함께 넣고 응답에 `no-store`를 지정한다. [Woo의 상품 확장 콜백](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에는 상품 객체가 전달된다. 요청 문맥이 섞이지 않는지 점검하고 중간 프록시가 저장된 본문에 새 값을 붙이게 하지 않는다.
- 비서는 매장·그룹·상품 ID·SKU와 모든 대상의 확인값을 검증한다. 누락·혼합·불일치면 해당 응답을 보류한다. 남은 시간이 충분할 때만 판매자가 지정한 별도 경로로 한 번 복구한다. 금액 변경분의 새 견적과 그 뒤의 공개 조회, 직전 동의, 마감과 철회 조건을 다시 점검한다. 이 값은 판매자 인증이나 사용자 동의를 대신할 수 없다.

이번 [비서 코드](../tools/offerwatch_catch_echo.py)는 `X-OfferWatch-Check`에 16바이트 임의 값을 소문자 16진수로 보내고, [판매자 코드](../tools/offerwatch_catch_echo.php)는 상품을 처리할 때 `extensions.offerwatch_echo.check`에 그 값을 넣는다. 응답 후처리에서는 기존 수정 시각과 ETag를 제거하고 `Cache-Control: private, no-store`를 설정한다. 비서는 상태 200, 해당 두 지시만 존재, `Age` 부재, 모든 상품의 값 일치를 요구한다. 두 지시의 순서는 무관하다. 이는 이 시험의 보수적인 합의이며 모든 HTTP 응답에 적용할 의무는 없다. 호스트가 원본의 업무 데이터까지 확인했다는 `origin_current`를 별도로 요구한다.

**브라우저에서는 없는 헤더와 읽을 수 없는 헤더가 같아 보일 수 있다.** 다른 출처에 요청 헤더를 보내려면 [CORS 사전 요청](https://developer.mozilla.org/en-US/docs/Glossary/Preflight_request)과 [서버가 허용한 요청 헤더](https://developer.wordpress.org/reference/hooks/rest_allowed_cors_headers/)를 점검한다. 응답의 `Age`와 `Date`는 [기본 공개 목록](https://developer.mozilla.org/en-US/docs/Glossary/CORS-safelisted_response_header)에 없다. [응답 헤더 공개 설정](https://developer.wordpress.org/reference/hooks/rest_exposed_cors_headers/)을 확인하지 못했다면 자바스크립트에서 `Age`가 보이지 않아도 없다고 판정하지 않는다. 원본 헤더를 읽을 수 있는 비서 호스트에서 먼저 시험한다.

## 확인값이 더 잡아내는 오류

[로컬 HTTP 시험의 첫 기록](../results/measured/catch-echo.json)에서 NGINX가 `HIT`로 답한 요청은 원본 호출이 0회였고 `Age`도 없었다. 최초 응답과 무료 기준 변경 뒤 두 원본 조회에서 Woo가 산출한 수정 시각은 모두 같은 날 13시 48분 26초 GMT였다. [시험용 어댑터](../optional/catch_echo_shop.py)는 이전 응답의 캐시 정책을 `public, max-age=30`으로 지정했다. 이 경우에는 약속한 응답 헤더만 확인해도 이전 응답을 걸러낼 수 있다.

추가 효과를 구분하기 위해 [단위 시험](../tests/test_catch_echo.py)에서 여섯 상품을 고정하고 상태 200과 `Age` 부재를 공통으로 둔 뒤 헤더와 본문을 따로 바꿨다.

| 응답 정책 | 상품 데이터와 확인값 | 헤더만 검사 | 확인값만 검사 |
|---|---|---|---|
| 기존 공개 캐시 | 이전 자료, 확인값 없음 | 거절 | 거절 |
| 새 저장 금지 정책 | 이전 자료, 이전 요청값 | 통과 | 거절 |
| 기존 공개 캐시 | 현재 자료, 이번 요청값 | 거절 | 통과 |
| 새 저장 금지 정책 | 현재 자료, 이번 요청값 | 통과 | 통과 |
| 새 저장 금지 정책 | 이전 자료에 이번 요청값을 부착 | 통과 | 통과 |

두 번째 행이 도입 근거다. 마지막 행에서 비서가 원본 데이터까지 현재라고 오인하면 다시 세 건의 오판이 생긴다. 표는 조건을 의도적으로 만든 검사로 각 상황의 실제 빈도는 알 수 없다.

**도입 판단은 같은 시간 예산에서 원본 직접 조회와 비교한다.** 직접 조회와 오류·누락이 같고 추가 왕복만 든다면 직접 조회를 유지한다. 원본을 확인할 수 없거나 내부 설정 자체가 늦게 갱신되면 매장 측 갱신 경로부터 점검한다. 매번 확인값을 바꾸면 요청 간 재사용이 줄고, 중간 저장본을 거친 뒤 재시도하면 표시할 시간이 줄어든다. 잘못된 표시, 정확한 표시, 보류·마감 누락, 최초 조회부터의 총 요청 수와 소요 시간을 함께 비교한다.

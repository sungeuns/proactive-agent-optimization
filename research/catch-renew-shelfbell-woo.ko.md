# ShelfBell 판매자용 WooCommerce 읽기 실험

두 개를 함께 사려는 비서에는 ‘한 개 남음’과 ‘두 개 이상 남음’이 다르다. 새 비회원이 공개 상품을 볼 때 현재 단가와 이 구분만 꺼낼 수 있는지 확인했다. 보관 중인 주문 번호, 고객, 보유량과 선점량 원본은 출력하지 않는다.

## 한 번 확인하기

신뢰하는 로컬 복제 매장의 WordPress 디렉터리에서 WP-CLI로 다음을 실행한다. 파일은 [판매자 추출기](../tools/offerwatch_renew_shelfbell_woo.php)를 웹 공개 경로 밖에 둔다. 플러그인 설치나 외부 전송이 필요 없다.

```sh
wp eval-file /absolute/path/offerwatch_renew_shelfbell_woo.php read OW-Q
```

```json
{"sku":"OW-Q","unit":96000,"left":2,"kind":"pair"}
```

`left`는 직접 관리하는 재고에서 `wc_get_held_stock_quantity($product)`가 집계한 전체 선점을 뺀 뒤 2에서 자른 값이다. 0은 `none`, 1은 `one`, 2 이상은 `pair`이다. 0이어도 현재 단가는 유지한다. 선점이 재고보다 많거나 설정을 판정할 수 없으면 `kind=unknown`과 두 수치의 `null`을 반환한다. 알 수 없는 SKU 형식은 `sku`도 `null`이다. 성공 종료에도 미상이 가능하다. 출력 없음, 잘못된 JSON, SKU 불일치나 미상이면 안내를 보류하고 품절이나 재입고 근거로 사용하지 않는다.

이미 초기화된 CLI에서는 `shelfbell_lookup('OW-Q')` 또는 새로 읽은 상품에 `shelfbell_read($product)`를 쓴다. SKU는 영숫자로 시작하는 ASCII 영숫자·점·밑줄·하이픈 1~64자이고 대소문자까지 일치해야 한다.

## 범위와 보류 조건

- 비로그인, 재고 관리 및 선점 시간 활성, 계산 세금 꺼짐, 원화 소수점 0자리만 지원한다. 활성 할인가 또는 정상가와 조회·편집 단가가 일치하는 1~30,000,000원 정수만 허용한다. 배송비, 지역, 장바구니, 쿠폰은 포함하지 않는다.
- 공개된 기본 단순 상품 또는 공개 부모 아래의 명시적 옵션을 지원한다. 부모 공유 재고, 예약 판매, 개별 판매, 최소 수량·단위가 1이 아닌 경우, 최대 수량과 재고 불일치, 재고 원본·상태 불일치는 보류한다. 검사 대상 수량·선점 필터가 등록됐으면 결과를 바꾸지 않는 필터도 보류한다.
- 모든 플러그인의 비회원별 제약을 판별할 수 없다. 상품과 선점을 서로 다른 시점에 읽으며 캐시 지연이나 직후 다른 주문이 가능하다. 결과는 후보 신호다. 실제 안내 직전에 옵션, 수량과 배송을 포함한 최신 조건을 별도로 확인해야 한다. 신호가 오래됐거나 최신 확인이 실패하면 안내를 중단한다.

## 재현과 결과

[검증 코드](../tests/test_catch_renew_shelfbell_woo.py)는 기본으로 PHP 모의 검사 5개를 실행한다. 두 번째 명령은 저장소에 준비된 `artifacts/woo` 런타임과 패키지를 사용해 임시 MariaDB 소켓과 폐기용 매장을 만든다. 외부 HTTP와 WP-Cron을 막고 로컬 환경을 확인한 뒤에만 테스트 상품을 만든다. 주문 생성은 없다.

```sh
python3 -B -S -m unittest tests.test_catch_renew_shelfbell_woo.LocalMock
SHELFBELL_WOO_LIVE=1 python3 -B -S -m unittest tests.test_catch_renew_shelfbell_woo.LocalShop
```

격리한 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5에서 정상가 12만 원, 할인가 9만 6천 원짜리 단순 상품 네 개를 별도 WP-CLI 프로세스로 각각 조회했다. 재고 0·1·2·3개가 차례로 `none/0`, `one/1`, `pair/2`, `pair/2`였고 단가는 모두 96,000원이었다. 수량 입력·Store API·선점 필터 9개를 하나씩 우선순위 0에 붙였을 때 모두 미상으로 보류했다. 상품 준비 후 조회 함수와 필터 검사 중 WordPress 쿼리 훅에서 SELECT·SHOW·DESCRIBE 외 SQL은 0건이었다. 부팅 중 테마·플러그인의 부작용이나 다른 버전에서의 동작은 보장하지 않는다.

# WooCommerce에서 확인 가능한 시간만 내보내기

매장을 관리하는 개발자가 비서에 **확인을 시도할 시각**만 미리 알려 주고자 할 때 쓴다. 결과는 상품 코드와 시각만 담아도 판촉 계획 자체를 드러낸다. 상점이 미리 공개해도 된다고 승인한 가상 상품만 사용한다. 이 도구는 실제 가격을 공개하거나 수신자에게 전송하지 않는다.

## 격리 복제본에서 실행

1. 인터넷, 주문, 결제와 외부 메일을 차단한 폐기용 WordPress 복제본에서 WooCommerce를 켠다. 시험한 버전은 WooCommerce 11.4.1과 PHP 8.5의 64비트 환경이다. 관리자는 선택한 상품을 편집하고 WooCommerce를 관리할 권한이 있어야 한다.
2. 일반 상품 두 개에 서로 다른 SKU를 붙이고 공개·전체 표시·재고 있음으로 설정한다. 비밀번호를 사용하지 않는다. 정상가보다 낮은 양수 할인가와 아직 시작하지 않은 시작일·종료일을 각각 저장한다. 예약 작업에 두 시점이 모두 등록되었는지 확인한다.
3. 웹에서 접근할 수 없는 로컬 폴더에 `offerwatch_catch_window_woo.php` 파일을 둔다. 같은 컴퓨터에서 다음 내용을 `read-windows.php`로 저장한다. 예시 경로와 두 상품의 숫자 ID·SKU를 복제본의 실제 값으로 교체한다. 공개 가능한 시각인지 매번 확인하고 실행한다. 이 파일을 플러그인으로 활성화하거나 웹 요청에 연결하지 않는다.

```php
<?php
require '/absolute/private/offerwatch_catch_window_woo.php';
echo OfferWatch_Check_Windows::export([
    ['id'=>102, 'sku'=>'WX-2', 'approved'=>true],
    ['id'=>101, 'sku'=>'WX-1', 'approved'=>true],
]), PHP_EOL;
```

복제본의 WordPress 루트에서 [WP-CLI의 eval-file](https://developer.wordpress.org/cli/commands/eval-file/)을 호출한다. `example-manager`도 복제본의 테스트 관리자 이름으로 바꾼다. 먼저 터미널에서 결과를 확인한다.

```sh
wp --user=example-manager --skip-packages --no-color eval-file /absolute/private/read-windows.php
```

**이 명령은 임시 복제본에서만 실행한다.** 내보내기 함수에는 상품·주문을 저장하는 코드가 없지만, 위와 같이 관리자 계정으로 WP-CLI를 시작한 별도 시험에서는 WooCommerce 세션이 한 건 늘었다. 주문 수는 0건으로 유지됐다. 데이터베이스에 쓰기가 전혀 허용되지 않는 환경에서는 이 명령을 실행하지 않는다. 시험을 마치면 복제본 전체를 폐기한다.

4. 표준 출력에 UTF-8 JSON 배열 하나가 있는지 확인한다. 각 항목의 키는 `sku`, `start_ms`, `end_ms` 세 개뿐이다. UTC Unix 밀리초를 사용하며 시작은 포함하고 종료는 제외한다. 행 순서는 SKU 문자열의 ASCII 순서다. 이 자료 외에 가격, 고객 데이터, 쿠폰, 매장 내부 ID나 오류 메시지를 배포하지 않는다.
5. 시험 상품 한 개를 숨기거나 예약을 취소한 상태로 다시 실행한다. 이때 두 행 모두 보류되어야 한다. 한 건이라도 문제가 있으면 이전 사본도 폐기한다. 정상 상품만 다시 확인하고 새로 선택한다. 이미 외부로 보낸 사본은 되돌릴 수 없다.

## 적용 한계

1회에 1~100개를 명시적으로 선택한다. 상품 코드는 영문, 숫자, 마침표, 밑줄, 하이픈으로 1~64자만 허용한다. 대소문자만 다른 중복, 예약 작업 누락, 이미 시작한 행사도 보류한다. 내보낸 뒤 예약을 바꾸면 새 사본을 제공해야 한다. 이 동작으로 이전 사본이 자동 갱신되지는 않는다.

사용자별 가격·회원 전용 표시 규칙·지역 제한·추가 플러그인은 자동 판정하지 않는다. 일정을 읽는 동안 다른 관리자가 변경할 수도 있다. 관리자는 출력 내용과 공개 여부를 마지막으로 검토한다. 이 도구는 비서의 실행과 할인 적용을 보장하지 않는다. 실제 표시 전에는 비서가 별도로 허가받은 [상품 조회](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)와 [비회원 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 현재 판매 가능 여부와 최종 금액을 다시 확인한다.
